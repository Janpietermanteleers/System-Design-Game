<script lang="ts">
  import { SvelteFlowProvider } from '@xyflow/svelte';
  import { onMount } from 'svelte';
  import { editor } from './lib/design/editor.svelte';
  import Canvas from './lib/editor/Canvas.svelte';
  import Inspector from './lib/editor/Inspector.svelte';
  import Palette from './lib/editor/Palette.svelte';
  import Toolbar from './lib/editor/Toolbar.svelte';

  onMount(() => {
    void editor.init();

    // Save immediately when the tab is hidden or closed, instead of waiting for the timer.
    const onHide = () => {
      if (document.visibilityState === 'hidden') void editor.flush();
    };
    document.addEventListener('visibilitychange', onHide);
    return () => document.removeEventListener('visibilitychange', onHide);
  });
</script>

{#if editor.startupError}
  <main class="startup-error">
    <h1>Can't start the editor</h1>
    <p>{editor.startupError}</p>
    <p>Start the backend in the <code>backend</code> folder with <code>uv run dev</code>, then reload this page.</p>
  </main>
{:else if !editor.designId}
  <main class="loading">Loading…</main>
{:else}
  <div class="app">
    <Toolbar />
    <div class="workspace">
      <Palette />
      <SvelteFlowProvider>
        <Canvas />
      </SvelteFlowProvider>
      <Inspector />
    </div>
  </div>
{/if}
