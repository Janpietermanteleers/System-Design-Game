// A thin, typed wrapper around fetch. Every failure becomes an ApiError with the
// backend's error body, so callers can switch on `status` and `body.code`.

import type {
  Analysis,
  ComponentType,
  DesignResponse,
  DesignSummary,
  ErrorBody,
  Layout,
  SaveDesignBody,
  Topology,
} from './types';

export class ApiError extends Error {
  constructor(
    readonly status: number,
    readonly body: ErrorBody,
  ) {
    super(body.message);
    this.name = 'ApiError';
  }

  get code(): string {
    return this.body.code;
  }
}

const BASE = '/api'; // Vite proxies this to the backend in development.

async function request<T>(method: string, path: string, body?: unknown): Promise<T> {
  let response: Response;
  try {
    response = await fetch(BASE + path, {
      method,
      headers: body === undefined ? undefined : { 'Content-Type': 'application/json' },
      body: body === undefined ? undefined : JSON.stringify(body),
    });
  } catch {
    throw new ApiError(0, {
      code: 'network_error',
      message: "Can't reach the backend. Is it running?",
    });
  }

  if (!response.ok) {
    let error: ErrorBody | undefined;
    try {
      error = (await response.json())?.error;
    } catch {
      // Not JSON (e.g. the proxy's own error page). Fall through.
    }
    throw new ApiError(
      response.status,
      error ?? { code: `http_${response.status}`, message: response.statusText || 'Request failed' },
    );
  }

  return (await response.json()) as T;
}

export const api = {
  componentTypes: () => request<ComponentType[]>('GET', '/component-types'),

  listDesigns: () => request<DesignSummary[]>('GET', '/designs'),

  createDesign: (name: string) => request<DesignResponse>('POST', '/designs', { name }),

  getDesign: (id: string) => request<DesignResponse>('GET', `/designs/${id}`),

  saveDesign: (id: string, body: SaveDesignBody) =>
    request<DesignResponse>('PUT', `/designs/${id}`, body),

  validate: (topology: Topology, layout: Layout) =>
    request<Analysis>('POST', '/designs/validate', { topology, layout }),
};
