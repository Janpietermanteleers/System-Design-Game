<script lang="ts">
  import { editor, type SaveState } from '../design/editor.svelte';

  const STATUS: Record<SaveState, string> = {
    idle: '',
    saved: 'All changes saved',
    pending: 'Unsaved changes…',
    saving: 'Saving…',
    invalid: "Couldn't save",
    conflict: 'Changed elsewhere',
    offline: 'Backend unreachable',
  };

  function newDesign() {
    const name = `Untitled design ${editor.designs.length + 1}`;
    void editor.create(name);
  }
</script>

<header class="toolbar">
  <span class="brand">System Design Emulator</span>

  <select
    value={editor.designId}
    onchange={(e) => void editor.open(e.currentTarget.value)}
    aria-label="Open a design"
  >
    {#each editor.designs as design (design.id)}
      <option value={design.id}>{design.name}</option>
    {/each}
  </select>

  <button type="button" onclick={newDesign}>New</button>

  <input
    class="name"
    value={editor.name}
    onchange={(e) => editor.rename(e.currentTarget.value)}
    aria-label="Design name"
  />

  <span class="status status-{editor.saveState}">
    {STATUS[editor.saveState]}
    {#if editor.saveState === 'saved' || editor.saveState === 'pending'}
      <span class="version">v{editor.version}</span>
    {/if}
  </span>

  {#if editor.saveState === 'conflict'}
    <button type="button" class="warn" onclick={() => void editor.reload()}>
      Reload latest
    </button>
  {:else if editor.saveState === 'invalid' || editor.saveState === 'offline'}
    <button type="button" onclick={() => void editor.save()}>Retry</button>
  {/if}
</header>

{#if editor.lastError && editor.saveState !== 'saved'}
  <div class="error-banner" role="alert">
    {editor.lastError.message}
    {#each editor.lastError.fields ?? [] as field (field.field)}
      <div class="field-problem"><code>{field.field}</code>: {field.message}</div>
    {/each}
  </div>
{/if}
