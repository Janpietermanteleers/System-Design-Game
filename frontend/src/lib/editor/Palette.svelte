<script lang="ts">
  import type { NodeKind } from '../api/types';
  import { DRAG_MIME } from '../design/convert';
  import { editor } from '../design/editor.svelte';

  function ondragstart(event: DragEvent, kind: NodeKind) {
    event.dataTransfer?.setData(DRAG_MIME, kind);
    if (event.dataTransfer) event.dataTransfer.effectAllowed = 'move';
  }

  // Clicking adds the component too, slightly offset each time so they don't stack exactly.
  function add(kind: NodeKind) {
    const offset = (editor.nodes.length % 8) * 30;
    editor.addNode(kind, { x: 120 + offset, y: 120 + offset });
  }
</script>

<aside class="palette">
  <h2>Components</h2>
  {#each editor.catalog as type (type.kind)}
    <button
      class="palette-item {type.kind}"
      draggable="true"
      ondragstart={(e) => ondragstart(e, type.kind)}
      onclick={() => add(type.kind)}
      title="Drag onto the canvas, or click to add"
    >
      <span class="name">{type.label}</span>
      <span class="description">{type.description}</span>
    </button>
  {/each}
  <p class="hint">Drag from a node's right edge to another node to connect them.</p>
  <p class="hint">Select a node and press Delete to remove it.</p>
</aside>
