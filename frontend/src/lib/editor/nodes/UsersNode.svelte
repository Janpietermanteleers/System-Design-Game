<script lang="ts">
  import { Handle, Position, type NodeProps } from '@xyflow/svelte';
  import type { FlowNode } from '../../design/convert';
  import { formatRps } from '../../design/convert';
  import { editor } from '../../design/editor.svelte';

  let { id, data, selected }: NodeProps<FlowNode> = $props();

  const config = $derived(data.kind === 'users' ? data.config : null);
  const issues = $derived(editor.issuesFor(id));
  const hasError = $derived(issues.some((i) => i.severity === 'error'));
</script>

<div
  class="node users"
  class:selected
  class:warning={issues.length > 0 && !hasError}
  class:error={hasError}
  title={issues.map((i) => i.message).join('\n')}
>
  <div class="header">
    <span class="icon" aria-hidden="true">
      <svg viewBox="0 0 24 24" width="16" height="16">
        <circle cx="9" cy="8" r="3.2" fill="currentColor" />
        <circle cx="17" cy="9" r="2.4" fill="currentColor" opacity="0.7" />
        <path d="M3 19c0-3.3 2.7-5.5 6-5.5s6 2.2 6 5.5z" fill="currentColor" />
        <path d="M14.5 19c0-2.2-.8-3.9-2-4.9 1.1-.6 2.4-.9 3.5-.9 2.8 0 5 1.8 5 4.6v1.2z" fill="currentColor" opacity="0.7" />
      </svg>
    </span>
    <span class="label">{config?.label}</span>
  </div>
  <div class="stat">
    <span class="value">{config ? formatRps(config.requests_per_second) : '–'}</span>
    <span class="unit">req/s</span>
  </div>

  <!-- Users only send requests, so they only have an outgoing handle. -->
  <Handle type="source" position={Position.Right} />
</div>
