<script lang="ts">
  // Must be rendered inside <SvelteFlowProvider> (see App.svelte),
  // because useSvelteFlow() needs it to turn screen coordinates into canvas coordinates.
  import {
    Background,
    Controls,
    MiniMap,
    SvelteFlow,
    useSvelteFlow,
    type Connection,
    type Edge,
    type Node,
    type NodeTypes,
  } from '@xyflow/svelte';
  import { connectionProblem, DRAG_MIME, isNodeKind } from '../design/convert';
  import { editor } from '../design/editor.svelte';
  import ServerNode from './nodes/ServerNode.svelte';
  import UsersNode from './nodes/UsersNode.svelte';

  const nodeTypes: NodeTypes = { users: UsersNode, server: ServerNode };
  const { screenToFlowPosition } = useSvelteFlow();

  // --- dropping components from the palette ---------------------------------------

  function ondragover(event: DragEvent) {
    event.preventDefault();
    if (event.dataTransfer) event.dataTransfer.dropEffect = 'move';
  }

  function ondrop(event: DragEvent) {
    event.preventDefault();
    const kind = event.dataTransfer?.getData(DRAG_MIME);
    if (!isNodeKind(kind)) return;
    const position = screenToFlowPosition({ x: event.clientX, y: event.clientY });
    // Centre the node on the cursor rather than putting its corner there.
    editor.addNode(kind, { x: position.x - 80, y: position.y - 40 });
  }

  // --- connecting -------------------------------------------------------------------

  // Called while dragging a connection: decides whether the target handle lights up.
  function isValidConnection(connection: Connection | Edge) {
    return (
      connectionProblem(editor.nodes, editor.edges, connection.source, connection.target) === null
    );
  }

  // Called when a connection is dropped: give the edge our own id (or refuse it).
  function onbeforeconnect(connection: Connection) {
    if (connectionProblem(editor.nodes, editor.edges, connection.source, connection.target)) {
      return false;
    }
    return { ...connection, id: crypto.randomUUID() };
  }

  // MiniMap isn't generic over our node type: it passes a plain Node, whose `data` is
  // untyped. Use `type` instead, which always equals `data.kind` (see FlowNode).
  function minimapColor(node: Node) {
    return node.type === 'users' ? '#58c4dd' : '#83c167';
  }
</script>

<div class="canvas" {ondragover} {ondrop} role="application" aria-label="Design canvas">
  <SvelteFlow
    bind:nodes={() => editor.nodes, (nodes) => editor.setNodes(nodes)}
    bind:edges={() => editor.edges, (edges) => editor.setEdges(edges)}
    {nodeTypes}
    {isValidConnection}
    {onbeforeconnect}
    defaultEdgeOptions={{ animated: true }}
    deleteKey={['Backspace', 'Delete']}
    fitView
    fitViewOptions={{ maxZoom: 1.2 }}
  >
    <Background gap={24} />
    <Controls />
    <MiniMap nodeColor={minimapColor} pannable zoomable />
  </SvelteFlow>

  {#if editor.nodes.length === 0}
    <div class="empty-hint">
      Drag <strong>Users</strong> and a <strong>Server</strong> from the left onto the canvas,
      then connect them.
    </div>
  {/if}
</div>
