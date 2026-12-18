// The API's JSON shapes, mirroring the backend's Pydantic models.
// Later you can generate these instead:
//   npx openapi-typescript http://localhost:8000/openapi.json -o src/lib/api/schema.d.ts

export type NodeKind = 'users' | 'server';

export type UsersConfig = {
  label: string;
  requests_per_second: number;
};

export type ServerConfig = {
  label: string;
  workers: number;
  service_time_ms: number;
  queue_limit: number;
};

export type UsersNodeDto = { id: string; kind: 'users'; config: UsersConfig };
export type ServerNodeDto = { id: string; kind: 'server'; config: ServerConfig };
export type NodeDto = UsersNodeDto | ServerNodeDto;

export type EdgeDto = { id: string; source: string; target: string };

export type Position = { x: number; y: number };

export type Topology = { nodes: NodeDto[]; edges: EdgeDto[] };

export type Layout = Record<string, Position>;

export type Design = {
  id: string;
  name: string;
  version: number;
  topology: Topology;
  layout: Layout;
};

export type Issue = {
  severity: 'error' | 'warning';
  code: string;
  message: string;
  node_id?: string | null;
  edge_id?: string | null;
};

export type ServerMetrics = {
  incoming_rps: number;
  capacity_rps: number;
  utilization: number;
};

export type Analysis = {
  issues: Issue[];
  servers: Record<string, ServerMetrics>;
};

export type DesignResponse = { design: Design; analysis: Analysis };

export type DesignSummary = {
  id: string;
  name: string;
  version: number;
  node_count: number;
};

// The subset of JSON Schema that Pydantic produces for our configs.
export type JsonSchemaProperty = {
  type?: 'string' | 'number' | 'integer';
  title?: string;
  default?: unknown;
  minimum?: number;
  maximum?: number;
  exclusiveMinimum?: number;
  exclusiveMaximum?: number;
  minLength?: number;
};

export type JsonSchema = {
  title?: string;
  properties: Record<string, JsonSchemaProperty>;
  required?: string[];
};

export type ComponentType = {
  kind: NodeKind;
  label: string;
  description: string;
  default_config: Record<string, unknown>;
  config_schema: JsonSchema;
};

export type SaveDesignBody = {
  version: number;
  name: string;
  topology: Topology;
  layout: Layout;
};

export type ErrorBody = {
  code: string;
  message: string;
  issues?: Issue[];
  fields?: { field: string; message: string }[];
  current_version?: number;
};
