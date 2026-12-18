// Pure functions between the API's shapes and Svelte Flow's shapes.
// No Svelte, no fetch: everything here is easy to unit-test.

import type { Edge, Node } from '@xyflow/svelte';
import type {
  Design,
  Layout,
  NodeKind,
  ServerConfig,
  Topology,
  UsersConfig,
} from '../api/types';

export type UsersData = { kind: 'users'; config: UsersConfig };
export type ServerData = { kind: 'server'; config: ServerConfig };
export type ComponentData = UsersData | ServerData;

/** A node on the canvas. Svelte Flow's `type` picks the component; it equals `data.kind`. */
export type FlowNode = Node<ComponentData, NodeKind>;
export type FlowEdge = Edge;

/** The dataTransfer type used when dragging from the palette onto the canvas. */
export const DRAG_MIME = 'application/x-system-design-component';

export function isNodeKind(value: unknown): value is NodeKind {
  return value === 'users' || value === 'server';
}

// --- API -> canvas -----------------------------------------------------------

export function designToFlow(design: Design): { nodes: FlowNode[]; edges: FlowEdge[] } {
  const nodes = design.topology.nodes.map(
    (node, index): FlowNode => ({
      id: node.id,
      type: node.kind,
      // Nodes saved without a position get a simple staircase so they don't overlap.
      position: design.layout[node.id] ?? { x: 80 + index * 40, y: 80 + index * 40 },
      data: { kind: node.kind, config: node.config } as ComponentData,
    }),
  );
  const edges = design.topology.edges.map(
    (edge): FlowEdge => ({ id: edge.id, source: edge.source, target: edge.target }),
  );
  return { nodes, edges };
}

// --- canvas -> API -----------------------------------------------------------

export type DesignContent = { topology: Topology; layout: Layout };

export function flowToContent(nodes: FlowNode[], edges: FlowEdge[]): DesignContent {
  return {
    topology: {
      nodes: nodes.map((n) =>
        n.data.kind === 'users'
          ? { id: n.id, kind: 'users', config: n.data.config }
          : { id: n.id, kind: 'server', config: n.data.config },
      ),
      edges: edges.map((e) => ({ id: e.id, source: e.source, target: e.target })),
    },
    layout: Object.fromEntries(
      nodes.map((n) => [n.id, { x: Math.round(n.position.x), y: Math.round(n.position.y) }]),
    ),
  };
}

/**
 * A string that changes only when something worth saving changes.
 * Svelte Flow also updates nodes for selection and measuring; those don't alter this.
 */
export function contentSignature(name: string, content: DesignContent): string {
  return JSON.stringify({ name, ...content });
}

// --- editing helpers ---------------------------------------------------------

export function newNode(
  kind: NodeKind,
  position: { x: number; y: number },
  config: UsersConfig | ServerConfig,
  id: string = crypto.randomUUID(),
): FlowNode {
  return {
    id,
    type: kind,
    position: { x: Math.round(position.x), y: Math.round(position.y) },
    data: { kind, config } as ComponentData,
  };
}

export function withConfig(
  nodes: FlowNode[],
  nodeId: string,
  patch: Partial<UsersConfig> | Partial<ServerConfig>,
): FlowNode[] {
  return nodes.map((n) =>
    n.id === nodeId
      ? ({ ...n, data: { ...n.data, config: { ...n.data.config, ...patch } } } as FlowNode)
      : n,
  );
}

/**
 * Why a connection isn't allowed, or null when it is.
 * Mirrors the backend's rules so the canvas can refuse a bad edge before it's drawn.
 * The backend still checks everything; this is only for a better experience.
 */
export function connectionProblem(
  nodes: FlowNode[],
  edges: FlowEdge[],
  source: string | null | undefined,
  target: string | null | undefined,
): string | null {
  if (!source || !target) return 'Connect two components.';
  if (source === target) return "A component can't connect to itself.";
  const from = nodes.find((n) => n.id === source);
  const to = nodes.find((n) => n.id === target);
  if (!from || !to) return 'That component no longer exists.';
  if (to.data.kind === 'users') return "Users send requests; they can't receive them.";
  if (from.data.kind === 'server') return "Servers can't send requests onwards yet.";
  if (edges.some((e) => e.source === source && e.target === target)) {
    return 'These are already connected.';
  }
  return null;
}

// --- display helpers ---------------------------------------------------------

export type LoadBand = 'idle' | 'ok' | 'busy' | 'overloaded';

/** Green below 70%, orange up to 100%, red above. */
export function loadBand(utilization: number | undefined): LoadBand {
  if (utilization === undefined || utilization === 0) return 'idle';
  if (utilization < 0.7) return 'ok';
  if (utilization <= 1) return 'busy';
  return 'overloaded';
}

export function formatRps(value: number): string {
  if (value >= 10_000) return `${(value / 1000).toFixed(0)}k`;
  if (value >= 1000) return `${(value / 1000).toFixed(1)}k`;
  if (Number.isInteger(value)) return String(value);
  return value.toFixed(1);
}

export function formatPercent(value: number): string {
  return `${Math.round(value * 100)}%`;
}
