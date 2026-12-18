import { describe, expect, it } from 'vitest';
import type { JsonSchema } from '../api/types';
import { fieldsFromSchema, parseField, scaleField } from './fields';

// What Pydantic generates for the backend's ServerConfig and UsersConfig.
const serverSchema: JsonSchema = {
  title: 'ServerConfig',
  properties: {
    label: { default: 'Server', title: 'Label', type: 'string' },
    workers: { maximum: 1024, minimum: 1, title: 'Workers', type: 'integer' },
    service_time_ms: { exclusiveMinimum: 0, title: 'Service Time Ms', type: 'number' },
    queue_limit: { default: 100, minimum: 0, title: 'Queue Limit', type: 'integer' },
  },
  required: ['workers', 'service_time_ms'],
};

const usersSchema: JsonSchema = {
  title: 'UsersConfig',
  properties: {
    label: { default: 'Users', title: 'Label', type: 'string' },
    requests_per_second: {
      exclusiveMinimum: 0,
      maximum: 100000,
      title: 'Requests Per Second',
      type: 'number',
    },
  },
  required: ['requests_per_second'],
};

const field = (schema: JsonSchema, key: string) => {
  const spec = fieldsFromSchema(schema).find((f) => f.key === key);
  if (!spec) throw new Error(`no field ${key}`);
  return spec;
};

describe('fieldsFromSchema', () => {
  it('keeps the schema order', () => {
    expect(fieldsFromSchema(serverSchema).map((f) => f.key)).toEqual([
      'label',
      'workers',
      'service_time_ms',
      'queue_limit',
    ]);
  });

  it('maps types and limits', () => {
    expect(field(serverSchema, 'workers')).toMatchObject({ type: 'integer', min: 1, max: 1024 });
    expect(field(serverSchema, 'service_time_ms')).toMatchObject({
      type: 'number',
      exclusiveMin: 0,
    });
    expect(field(serverSchema, 'label').type).toBe('text');
  });

  it('uses friendly labels and units', () => {
    expect(field(usersSchema, 'requests_per_second')).toMatchObject({
      label: 'Requests per second',
      unit: 'req/s',
    });
  });

  it('falls back to the schema title for unknown settings', () => {
    const schema: JsonSchema = { properties: { cache_mb: { title: 'Cache Mb', type: 'number' } } };
    expect(fieldsFromSchema(schema)[0].label).toBe('Cache Mb');
  });

  it('marks required fields', () => {
    expect(field(serverSchema, 'workers').required).toBe(true);
    expect(field(serverSchema, 'queue_limit').required).toBe(false);
  });
});

describe('parseField', () => {
  const workers = () => field(serverSchema, 'workers');
  const serviceTime = () => field(serverSchema, 'service_time_ms');
  const rps = () => field(usersSchema, 'requests_per_second');
  const label = () => field(serverSchema, 'label');

  it('accepts a valid integer', () => {
    expect(parseField(workers(), '8')).toEqual({ ok: true, value: 8 });
  });

  it.each([[''], ['  '], ['abc']])('rejects %j as a number', (raw: string) => {
    expect(parseField(workers(), raw).ok).toBe(false);
  });

  it('rejects a fraction for an integer field', () => {
    expect(parseField(workers(), '2.5')).toEqual({ ok: false, error: 'Enter a whole number.' });
  });

  it('enforces inclusive limits', () => {
    expect(parseField(workers(), '0').ok).toBe(false);
    expect(parseField(workers(), '1').ok).toBe(true);
    expect(parseField(workers(), '1024').ok).toBe(true);
    expect(parseField(workers(), '1025').ok).toBe(false);
  });

  it('enforces exclusive limits', () => {
    expect(parseField(serviceTime(), '0').ok).toBe(false);
    expect(parseField(serviceTime(), '0.1').ok).toBe(true);
  });

  it('accepts fractional req/s', () => {
    expect(parseField(rps(), '0.5')).toEqual({ ok: true, value: 0.5 });
  });

  it('trims text and refuses empty text', () => {
    expect(parseField(label(), '  API  ')).toEqual({ ok: true, value: 'API' });
    expect(parseField(label(), '   ').ok).toBe(false);
  });
});

describe('scaleField', () => {
  it('doubles and halves', () => {
    expect(scaleField(field(usersSchema, 'requests_per_second'), 40, 2)).toBe(80);
    expect(scaleField(field(usersSchema, 'requests_per_second'), 40, 0.5)).toBe(20);
  });

  it('stays within the maximum', () => {
    expect(scaleField(field(serverSchema, 'workers'), 800, 2)).toBe(1024);
  });

  it('never halves an integer below its minimum', () => {
    expect(scaleField(field(serverSchema, 'workers'), 1, 0.5)).toBe(1);
  });

  it('never halves past an exclusive minimum', () => {
    expect(scaleField(field(serverSchema, 'service_time_ms'), 0.01, 0.5)).toBeGreaterThan(0);
  });

  it('rounds integers in the direction of the change', () => {
    expect(scaleField(field(serverSchema, 'workers'), 3, 0.5)).toBe(1);
    expect(scaleField(field(serverSchema, 'workers'), 3, 2)).toBe(6);
  });
});
