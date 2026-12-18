import { describe, expect, it } from 'vitest';
import type { Design } from '../api/types';
import {
  connectionProblem,
  contentSignature,
  designToFlow,
  flowToContent,
  formatPercent,
  formatRps,
  loadBand,
  newNode,
  withConfig,
  type FlowEdge,
  type FlowNode,
  type LoadBand,
} from './convert';

const usersConfig = { label: 'Users', requests_per_second: 40 };
const serverConfig = { label: 'Server', workers: 4, service_time_ms: 50, queue_limit: 100 };

function sampleDesign(): Design {
  return {
    id: 'd1',
    name: 'demo',
    version: 3,
    topology: {
      nodes: [
        { id: 'u1', kind: 'users', config: usersConfig },
        { id: 's1', kind: 'server', config: serverConfig },
      ],
      edges: [{ id: 'e1', source: 'u1', target: 's1' }],
    },
    layout: { u1: { x: 0, y: 10 }, s1: { x: 200, y: 10 } },
  };
}

function flow(): { nodes: FlowNode[]; edges: FlowEdge[] } {
  return designToFlow(sampleDesign());
}

describe('designToFlow', () => {
  it('uses the kind as the node type', () => {
    expect(flow().nodes.map((n) => n.type)).toEqual(['users', 'server']);
  });

  it('takes positions from the layout', () => {
    expect(flow().nodes[1].position).toEqual({ x: 200, y: 10 });
  });

  it('gives nodes without a saved position a fallback position', () => {
    const design = sampleDesign();
    design.layout = {};
    const positions = designToFlow(design).nodes.map((n) => n.position);
    expect(positions[0]).not.toEqual(positions[1]);
  });

  it('copies edges', () => {
    expect(flow().edges).toEqual([{ id: 'e1', source: 'u1', target: 's1' }]);
  });
});

describe('flowToContent', () => {
  it('round-trips a design', () => {
    const { nodes, edges } = flow();
    const { topology, layout } = flowToContent(nodes, edges);
    expect(topology).toEqual(sampleDesign().topology);
    expect(layout).toEqual(sampleDesign().layout);
  });

  it('drops Svelte Flow-only fields', () => {
    const { nodes, edges } = flow();
    const decorated = nodes.map((n) => ({ ...n, selected: true, measured: { width: 1, height: 2 } }));
    const decoratedEdges = edges.map((e) => ({ ...e, animated: true, sourceHandle: null }));
    expect(flowToContent(decorated, decoratedEdges)).toEqual(flowToContent(nodes, edges));
  });

  it('rounds positions so tiny drags do not create noise', () => {
    const { nodes, edges } = flow();
    nodes[0] = { ...nodes[0], position: { x: 10.4, y: 20.6 } };
    expect(flowToContent(nodes, edges).layout.u1).toEqual({ x: 10, y: 21 });
  });
});

describe('contentSignature', () => {
  it('ignores selection changes', () => {
    const { nodes, edges } = flow();
    const selected = nodes.map((n) => ({ ...n, selected: true }));
    expect(contentSignature('x', flowToContent(selected, edges))).toBe(
      contentSignature('x', flowToContent(nodes, edges)),
    );
  });

  it('changes when a config changes', () => {
    const { nodes, edges } = flow();
    const changed = withConfig(nodes, 's1', { workers: 8 });
    expect(contentSignature('x', flowToContent(changed, edges))).not.toBe(
      contentSignature('x', flowToContent(nodes, edges)),
    );
  });

  it('changes when the name changes', () => {
    const { nodes, edges } = flow();
    const content = flowToContent(nodes, edges);
    expect(contentSignature('a', content)).not.toBe(contentSignature('b', content));
  });
});

describe('newNode and withConfig', () => {
  it('creates a node with a fresh id when none is given', () => {
    const a = newNode('server', { x: 0, y: 0 }, serverConfig);
    const b = newNode('server', { x: 0, y: 0 }, serverConfig);
    expect(a.id).not.toBe(b.id);
    expect(a.type).toBe('server');
  });

  it('changes only the targeted node, and only the patched setting', () => {
    const { nodes } = flow();
    const updated = withConfig(nodes, 's1', { workers: 16 });
    expect(updated[1].data.config).toEqual({ ...serverConfig, workers: 16 });
    expect(updated[0]).toBe(nodes[0]);
  });
});

describe('connectionProblem', () => {
  const nodes: FlowNode[] = [
    newNode('users', { x: 0, y: 0 }, usersConfig, 'u1'),
    newNode('users', { x: 0, y: 0 }, usersConfig, 'u2'),
    newNode('server', { x: 0, y: 0 }, serverConfig, 's1'),
    newNode('server', { x: 0, y: 0 }, serverConfig, 's2'),
  ];
  const edges: FlowEdge[] = [{ id: 'e1', source: 'u1', target: 's1' }];

  it('allows users to server', () => {
    expect(connectionProblem(nodes, edges, 'u2', 's1')).toBeNull();
  });

  const refused: [string | null, string, string][] = [
    ['u1', 'u1', 'itself'],
    ['u1', 'u2', 'receive'],
    ['s1', 's2', 'onwards'],
    ['u1', 's1', 'already'],
    ['u1', 'ghost', 'no longer exists'],
    [null, 's1', 'Connect'],
  ];
  it.each(refused)('refuses %s -> %s', (source, target, reason) => {
    expect(connectionProblem(nodes, edges, source, target)).toContain(reason);
  });
});

describe('display helpers', () => {
  const bands: [number | undefined, LoadBand][] = [
    [undefined, 'idle'],
    [0, 'idle'],
    [0.5, 'ok'],
    [0.7, 'busy'],
    [1, 'busy'],
    [1.01, 'overloaded'],
  ];
  it.each(bands)('loadBand(%s) is %s', (value, band) => {
    expect(loadBand(value)).toBe(band);
  });

  const rates: [number, string][] = [
    [80, '80'],
    [12.5, '12.5'],
    [1500, '1.5k'],
    [25_000, '25k'],
  ];
  it.each(rates)('formatRps(%s) is %s', (value, text) => {
    expect(formatRps(value)).toBe(text);
  });

  it('formats utilization as a percentage', () => {
    expect(formatPercent(1.25)).toBe('125%');
  });
});
