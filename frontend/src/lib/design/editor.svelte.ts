// The editor's state and actions. Components read from `editor` and call its methods;
// they never call the API themselves. One instance for the whole app.
//
// Saving works like this:
//   any change -> after 250 ms: POST /validate  (fast feedback on the canvas)
//              -> after 800 ms: PUT the whole design with the version it was based on
// Only one save runs at a time. If you keep editing during a save, another one follows.
// A 409 means the design changed elsewhere: autosave stops until you reload.

import { ApiError, api } from '../api/client';
import type {
  Analysis,
  ComponentType,
  DesignResponse,
  DesignSummary,
  ErrorBody,
  Issue,
  NodeKind,
  ServerConfig,
  UsersConfig,
} from '../api/types';
import {
  contentSignature,
  designToFlow,
  flowToContent,
  newNode,
  withConfig,
  type FlowEdge,
  type FlowNode,
} from './convert';

export type SaveState =
  | 'idle' // nothing loaded yet
  | 'saved' // what you see is stored
  | 'pending' // changed, save scheduled
  | 'saving'
  | 'invalid' // the backend rejected it (see lastError)
  | 'conflict' // saved elsewhere in the meantime; reload needed
  | 'offline'; // backend unreachable

const VALIDATE_DELAY_MS = 250;
const SAVE_DELAY_MS = 800;
const EMPTY_ANALYSIS: Analysis = { issues: [], servers: {} };

class Editor {
  // --- state the UI reads -----------------------------------------------------
  catalog = $state.raw<ComponentType[]>([]);
  designs = $state.raw<DesignSummary[]>([]);

  designId = $state<string | null>(null);
  name = $state('');
  version = $state(0);
  nodes = $state.raw<FlowNode[]>([]);
  edges = $state.raw<FlowEdge[]>([]);
  analysis = $state.raw<Analysis>(EMPTY_ANALYSIS);

  saveState = $state<SaveState>('idle');
  lastError = $state.raw<ErrorBody | null>(null);
  startupError = $state<string | null>(null);

  /** The single selected node, if exactly one is selected. */
  selected = $derived.by(() => {
    const picked = this.nodes.filter((n) => n.selected);
    return picked.length === 1 ? picked[0] : null;
  });

  // --- internals ----------------------------------------------------------------
  #seenSignature = '';
  #savedSignature = '';
  #validateTimer: ReturnType<typeof setTimeout> | undefined;
  #saveTimer: ReturnType<typeof setTimeout> | undefined;
  #saving = false;
  #saveAgain = false;
  #validateRequest = 0;

  // --- loading ----------------------------------------------------------------

  async init(): Promise<void> {
    try {
      this.catalog = await api.componentTypes();
      this.designs = await api.listDesigns();
      if (this.designs.length > 0) await this.open(this.designs[0].id);
      else await this.create('My first design');
    } catch (error) {
      this.startupError =
        error instanceof ApiError ? error.message : 'Something went wrong while starting.';
    }
  }

  async open(id: string): Promise<void> {
    await this.flush();
    this.#apply(await api.getDesign(id));
  }

  async create(name: string): Promise<void> {
    await this.flush();
    const response = await api.createDesign(name);
    this.designs = await api.listDesigns();
    this.#apply(response);
  }

  /** Throw away local changes and load what's stored. Used after a conflict. */
  async reload(): Promise<void> {
    if (!this.designId) return;
    this.#cancelTimers();
    this.#apply(await api.getDesign(this.designId));
  }

  #apply(response: DesignResponse): void {
    this.#cancelTimers();
    const { design, analysis } = response;
    const { nodes, edges } = designToFlow(design);
    this.designId = design.id;
    this.name = design.name;
    this.version = design.version;
    this.nodes = nodes;
    this.edges = edges;
    this.analysis = analysis;
    this.lastError = null;
    this.saveState = 'saved';
    this.#savedSignature = this.#signature();
    this.#seenSignature = this.#savedSignature;
  }

  // --- editing (called by the canvas through bind:nodes / bind:edges) ----------

  setNodes(nodes: FlowNode[]): void {
    this.nodes = nodes;
    this.#changed();
  }

  setEdges(edges: FlowEdge[]): void {
    this.edges = edges;
    this.#changed();
  }

  // --- editing (called by the palette and inspector) ---------------------------

  addNode(kind: NodeKind, position: { x: number; y: number }): void {
    const type = this.catalog.find((t) => t.kind === kind);
    if (!type) return;
    const config = structuredClone(type.default_config) as UsersConfig | ServerConfig;
    const node = { ...newNode(kind, position, config), selected: true };
    // Deselect everything else so the inspector shows the new node.
    this.setNodes([...this.nodes.map((n) => (n.selected ? { ...n, selected: false } : n)), node]);
  }

  updateConfig(nodeId: string, patch: Partial<UsersConfig> | Partial<ServerConfig>): void {
    this.setNodes(withConfig(this.nodes, nodeId, patch));
  }

  removeNode(nodeId: string): void {
    this.edges = this.edges.filter((e) => e.source !== nodeId && e.target !== nodeId);
    this.setNodes(this.nodes.filter((n) => n.id !== nodeId));
  }

  rename(name: string): void {
    const trimmed = name.trim();
    if (!trimmed || trimmed === this.name) return;
    this.name = trimmed;
    this.#changed();
  }

  // --- reading helpers for components -------------------------------------------

  issuesFor(nodeId: string): Issue[] {
    const warnings = this.analysis.issues.filter((i) => i.node_id === nodeId);
    const errors = (this.lastError?.issues ?? []).filter((i) => i.node_id === nodeId);
    return [...errors, ...warnings];
  }

  configSchemaFor(kind: NodeKind) {
    return this.catalog.find((t) => t.kind === kind)?.config_schema ?? null;
  }

  // --- validation and saving -------------------------------------------------------

  #signature(): string {
    return contentSignature(this.name, flowToContent(this.nodes, this.edges));
  }

  #changed(): void {
    if (!this.designId) return;
    const signature = this.#signature();
    if (signature === this.#seenSignature) return; // only selection or sizes changed
    this.#seenSignature = signature;

    clearTimeout(this.#validateTimer);
    this.#validateTimer = setTimeout(() => void this.#validate(), VALIDATE_DELAY_MS);

    if (this.saveState === 'conflict') return; // don't overwrite someone else's save
    this.saveState = 'pending';
    clearTimeout(this.#saveTimer);
    this.#saveTimer = setTimeout(() => void this.save(), SAVE_DELAY_MS);
  }

  async #validate(): Promise<void> {
    const request = ++this.#validateRequest;
    const { topology, layout } = flowToContent(this.nodes, this.edges);
    try {
      const analysis = await api.validate(topology, layout);
      if (request !== this.#validateRequest) return; // a newer check is on its way
      this.analysis = analysis;
      if (this.saveState !== 'invalid') this.lastError = null;
    } catch (error) {
      if (request !== this.#validateRequest) return;
      if (error instanceof ApiError && error.status === 422) this.lastError = error.body;
    }
  }

  async save(): Promise<void> {
    if (!this.designId || this.saveState === 'conflict') return;
    if (this.#saving) {
      this.#saveAgain = true;
      return;
    }

    const signature = this.#signature();
    if (signature === this.#savedSignature) {
      this.saveState = 'saved';
      return;
    }

    this.#saving = true;
    this.saveState = 'saving';
    const { topology, layout } = flowToContent(this.nodes, this.edges);
    try {
      const response = await api.saveDesign(this.designId, {
        version: this.version,
        name: this.name,
        topology,
        layout,
      });
      this.version = response.design.version;
      this.#savedSignature = signature;
      this.lastError = null;
      this.#updateSummary(response);
      if (this.#signature() === signature) {
        this.analysis = response.analysis;
        this.saveState = 'saved';
      } else {
        this.saveState = 'pending'; // edited during the save; the next save is scheduled
      }
    } catch (error) {
      if (!(error instanceof ApiError)) throw error;
      this.lastError = error.body;
      if (error.status === 409) this.saveState = 'conflict';
      else if (error.status === 422) this.saveState = 'invalid';
      else this.saveState = 'offline';
    } finally {
      this.#saving = false;
      if (this.#saveAgain) {
        this.#saveAgain = false;
        void this.save();
      }
    }
  }

  /** Save right away if anything is waiting. Used before switching designs. */
  async flush(): Promise<void> {
    if (this.saveState === 'pending') {
      clearTimeout(this.#saveTimer);
      await this.save();
    }
  }

  #updateSummary({ design }: DesignResponse): void {
    this.designs = this.designs.map((d) =>
      d.id === design.id
        ? { ...d, name: design.name, version: design.version, node_count: design.topology.nodes.length }
        : d,
    );
  }

  #cancelTimers(): void {
    clearTimeout(this.#validateTimer);
    clearTimeout(this.#saveTimer);
    this.#validateRequest++;
  }
}

export const editor = new Editor();
