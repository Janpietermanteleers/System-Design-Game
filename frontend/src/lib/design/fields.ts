// Turns a component's JSON schema (from GET /api/component-types) into form fields,
// and checks what the user types against the same limits the backend enforces.
// Adding a setting to a config in Python makes it appear in the inspector automatically.

import type { JsonSchema, JsonSchemaProperty } from '../api/types';

export type FieldSpec = {
  key: string;
  label: string;
  type: 'text' | 'number' | 'integer';
  unit?: string;
  required: boolean;
  min?: number; // inclusive
  max?: number; // inclusive
  exclusiveMin?: number;
  exclusiveMax?: number;
};

// Nicer wording than Pydantic's auto-generated titles ("Requests Per Second").
const PRESENTATION: Record<string, { label: string; unit?: string }> = {
  label: { label: 'Name' },
  requests_per_second: { label: 'Requests per second', unit: 'req/s' },
  workers: { label: 'Workers', unit: 'parallel' },
  service_time_ms: { label: 'Time per request', unit: 'ms' },
  queue_limit: { label: 'Queue limit', unit: 'waiting' },
};

function fieldType(property: JsonSchemaProperty): FieldSpec['type'] {
  if (property.type === 'integer') return 'integer';
  if (property.type === 'number') return 'number';
  return 'text';
}

export function fieldsFromSchema(schema: JsonSchema): FieldSpec[] {
  const required = new Set(schema.required ?? []);
  return Object.entries(schema.properties).map(([key, property]) => ({
    key,
    label: PRESENTATION[key]?.label ?? property.title ?? key,
    unit: PRESENTATION[key]?.unit,
    type: fieldType(property),
    required: required.has(key),
    min: property.minimum,
    max: property.maximum,
    exclusiveMin: property.exclusiveMinimum,
    exclusiveMax: property.exclusiveMaximum,
  }));
}

export type ParseResult = { ok: true; value: string | number } | { ok: false; error: string };

/** Check raw input text against a field's limits. */
export function parseField(spec: FieldSpec, raw: string): ParseResult {
  if (spec.type === 'text') {
    const text = raw.trim();
    if (!text) return { ok: false, error: `${spec.label} can't be empty.` };
    return { ok: true, value: text };
  }

  if (raw.trim() === '') return { ok: false, error: 'Enter a number.' };
  const value = Number(raw);
  if (!Number.isFinite(value)) return { ok: false, error: 'Enter a number.' };
  if (spec.type === 'integer' && !Number.isInteger(value)) {
    return { ok: false, error: 'Enter a whole number.' };
  }
  if (spec.min !== undefined && value < spec.min) {
    return { ok: false, error: `At least ${spec.min}.` };
  }
  if (spec.exclusiveMin !== undefined && value <= spec.exclusiveMin) {
    return { ok: false, error: `Must be more than ${spec.exclusiveMin}.` };
  }
  if (spec.max !== undefined && value > spec.max) {
    return { ok: false, error: `At most ${spec.max}.` };
  }
  if (spec.exclusiveMax !== undefined && value >= spec.exclusiveMax) {
    return { ok: false, error: `Must be less than ${spec.exclusiveMax}.` };
  }
  return { ok: true, value };
}

/** Multiply a number field (the ×2 / ÷2 buttons), kept inside the field's limits. */
export function scaleField(spec: FieldSpec, current: number, factor: number): number {
  let next = current * factor;
  if (spec.type === 'integer') next = factor >= 1 ? Math.ceil(next) : Math.floor(next);
  else next = Math.round(next * 100) / 100;

  const lowest =
    spec.min ??
    (spec.exclusiveMin !== undefined
      ? spec.exclusiveMin + (spec.type === 'integer' ? 1 : 0.01)
      : -Infinity);
  const highest =
    spec.max ??
    (spec.exclusiveMax !== undefined
      ? spec.exclusiveMax - (spec.type === 'integer' ? 1 : 0.01)
      : Infinity);
  return Math.min(highest, Math.max(lowest, next));
}
