<script lang="ts">
  import { Handle, Position, type NodeProps } from '@xyflow/svelte';
  import type { FlowNode } from '../../design/convert';
  import { formatPercent, formatRps, loadBand } from '../../design/convert';
  import { editor } from '../../design/editor.svelte';

  let { id, data, selected }: NodeProps<FlowNode> = $props();

  const config = $derived(data.kind === 'server' ? data.config : null);
  const metrics = $derived(editor.analysis.servers[id]);
  const band = $derived(loadBand(metrics?.utilization));
  const issues = $derived(editor.issuesFor(id));
  const hasError = $derived(issues.some((i) => i.severity === 'error'));
  // The bar is capped at 100% wide; the number shows how far over it is.
  const barWidth = $derived(Math.min(1, metrics?.utilization ?? 0) * 100);
</script>

<div
  class="node server band-{band}"
  class:selected
  class:error={hasError}
  title={issues.map((i) => i.message).join('\n')}
>
  <!-- Servers only receive requests (for now), so they only have an incoming handle. -->
  <Handle type="target" position={Position.Left} />

  <div class="header">
    <span class="icon" aria-hidden="true">
      <svg viewBox="0 0 24 24" width="16" height="16">
        <rect x="3" y="4" width="18" height="6" rx="1.5" fill="currentColor" />
        <rect x="3" y="14" width="18" height="6" rx="1.5" fill="currentColor" opacity="0.7" />
        <circle cx="7" cy="7" r="1" fill="var(--node-bg)" />
        <circle cx="7" cy="17" r="1" fill="var(--node-bg)" />
      </svg>
    </span>
    <span class="label">{config?.label}</span>
  </div>

  {#if config}
    <div class="spec">{config.workers} × {config.service_time_ms} ms</div>
  {/if}

  <div class="meter" aria-label="Utilization">
    <div class="fill" style:width="{barWidth}%"></div>
  </div>

  <div class="stat">
    {#if metrics}
      <span class="value">{formatPercent(metrics.utilization)}</span>
      <span class="unit">
        {formatRps(metrics.incoming_rps)} / {formatRps(metrics.capacity_rps)} req/s
      </span>
    {:else}
      <span class="unit">no data yet</span>
    {/if}
  </div>
</div>
