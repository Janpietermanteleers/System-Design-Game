<script lang="ts">
  // Settings for the selected node. The fields come from the backend's JSON schema,
  // so a new setting in Python shows up here without touching this file.
  import { untrack } from 'svelte';
  import { formatPercent, formatRps, loadBand } from '../design/convert';
  import { editor } from '../design/editor.svelte';
  import { fieldsFromSchema, parseField, scaleField, type FieldSpec } from '../design/fields';

  const node = $derived(editor.selected);
  const fields = $derived.by(() => {
    const schema = node ? editor.configSchemaFor(node.data.kind) : null;
    return schema ? fieldsFromSchema(schema) : [];
  });
  const metrics = $derived(node ? editor.analysis.servers[node.id] : undefined);
  const issues = $derived(node ? editor.issuesFor(node.id) : []);

  // What's typed in each box. Kept apart from the config so a half-typed or invalid
  // value ("", "0") stays visible with an error, instead of being thrown away.
  let drafts = $state<Record<string, string>>({});
  let errors = $state<Record<string, string>>({});
  let shownNodeId: string | null = null;

  $effect(() => {
    const current = node;
    untrack(() => {
      if ((current?.id ?? null) === shownNodeId) return;
      shownNodeId = current?.id ?? null;
      drafts = current ? configAsDrafts(current.data.config) : {};
      errors = {};
    });
  });

  function configAsDrafts(config: object): Record<string, string> {
    return Object.fromEntries(Object.entries(config).map(([k, v]) => [k, String(v)]));
  }

  function commit(spec: FieldSpec, raw: string) {
    drafts[spec.key] = raw;
    const result = parseField(spec, raw);
    if (!result.ok) {
      errors[spec.key] = result.error;
      return;
    }
    delete errors[spec.key];
    if (node) editor.updateConfig(node.id, { [spec.key]: result.value });
  }

  function scale(spec: FieldSpec, factor: number) {
    const current = Number(drafts[spec.key]);
    if (!Number.isFinite(current)) return;
    commit(spec, String(scaleField(spec, current, factor)));
  }
</script>

<aside class="inspector">
  {#if !node}
    <h2>Inspector</h2>
    <p class="hint">Select a component to change its settings.</p>
  {:else}
    <h2>{node.data.kind === 'users' ? 'Users' : 'Server'}</h2>

    <form onsubmit={(e) => e.preventDefault()}>
      {#each fields as spec (spec.key)}
        <label class="field" class:invalid={errors[spec.key]}>
          <span class="field-label">
            {spec.label}
            {#if spec.unit}<span class="unit">({spec.unit})</span>{/if}
          </span>
          <span class="field-row">
            <input
              type={spec.type === 'text' ? 'text' : 'number'}
              inputmode={spec.type === 'integer' ? 'numeric' : spec.type === 'number' ? 'decimal' : undefined}
              step={spec.type === 'integer' ? 1 : 'any'}
              value={drafts[spec.key] ?? ''}
              oninput={(e) => commit(spec, e.currentTarget.value)}
            />
            {#if spec.type !== 'text'}
              <button type="button" class="small" onclick={() => scale(spec, 0.5)} title="Halve">÷2</button>
              <button type="button" class="small" onclick={() => scale(spec, 2)} title="Double">×2</button>
            {/if}
          </span>
          {#if errors[spec.key]}<span class="field-error">{errors[spec.key]}</span>{/if}
        </label>
      {/each}
    </form>

    {#if node.data.kind === 'server' && metrics}
      <section class="metrics band-{loadBand(metrics.utilization)}">
        <h3>Load</h3>
        <dl>
          <dt>Capacity</dt>
          <dd>{formatRps(metrics.capacity_rps)} req/s</dd>
          <dt>Incoming</dt>
          <dd>{formatRps(metrics.incoming_rps)} req/s</dd>
          <dt>Utilization</dt>
          <dd class="big">{formatPercent(metrics.utilization)}</dd>
        </dl>
        <p class="explain">
          Capacity = workers × 1000 ÷ time per request. Above about 70%, requests start waiting
          in line; above 100%, the server can't keep up.
        </p>
      </section>
    {/if}

    {#if issues.length > 0}
      <section class="issues">
        <h3>Problems</h3>
        <ul>
          {#each issues as issue (issue.code + (issue.edge_id ?? ''))}
            <li class={issue.severity}>{issue.message}</li>
          {/each}
        </ul>
      </section>
    {/if}

    <button type="button" class="danger" onclick={() => editor.removeNode(node.id)}>
      Remove component
    </button>
  {/if}
</aside>
