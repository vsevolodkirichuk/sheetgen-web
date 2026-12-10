import type { SamplePart } from '../domain/samples';
import type {
  ApiError,
  CreateDrawingInput,
  Drawing,
  HealthStatus,
  LayersSummary,
  LoginInput,
  Part,
  RegisterInput,
  UpdateDrawingInput,
  User,
} from '../domain/types';
import { isApiError, type DrawingsApi, type SheetFileName } from './types';

function codeForStatus(status: number): ApiError['code'] {
  if (status === 401) return 'unauthorized';
  if (status === 404) return 'not_found';
  if (status === 409) return 'conflict';
  if (status >= 400 && status < 500) return 'validation';
  return 'server';
}

export function createHttpApi(rawBaseUrl = ''): DrawingsApi {
  const base = rawBaseUrl.replace(/\/$/, '');
  const url = (p: string) => `${base}${p}`;

  async function request<T>(path: string, init: RequestInit = {}): Promise<T> {
    let response: Response;
    try {
      response = await fetch(url(path), {
        credentials: 'include',
        ...init,
      });
    } catch {
      throw {
        status: 0,
        code: 'network',
        message: 'Сервер не отвечает. Проверьте подключение и попробуйте ещё раз.',
      } satisfies ApiError;
    }

    if (response.status === 204) {
      return undefined as T;
    }

    const contentType = response.headers.get('content-type') ?? '';
    const data: unknown = contentType.includes('application/json')
      ? await response.json().catch(() => null)
      : null;

    if (!response.ok) {
      if (isApiError(data)) throw data;
      throw {
        status: response.status,
        code: codeForStatus(response.status),
        message:
          response.status === 401
            ? 'Требуется вход в аккаунт.'
            : `Ошибка сервера (HTTP ${response.status}).`,
      } satisfies ApiError;
    }

    return data as T;
  }

  const jsonInit = (method: string, body: unknown): RequestInit => ({
    method,
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  });

  return {
    getHealth: () => request<HealthStatus>('/api/health'),

    getMe: async () => (await request<{ user: User }>('/api/auth/me')).user,

    register: async (input: RegisterInput) =>
      (await request<{ user: User }>('/api/auth/register', jsonInit('POST', input))).user,

    login: async (input: LoginInput) =>
      (await request<{ user: User }>('/api/auth/login', jsonInit('POST', input))).user,

    logout: async () => {
      await request('/api/auth/logout', { method: 'POST' });
    },

    listSamples: () => request<SamplePart[]>('/api/samples'),

    uploadPart: (file: File) => {
      const form = new FormData();
      form.append('file', file);
      return request<Part>('/api/parts', { method: 'POST', body: form });
    },

    partFromSample: (sampleId: string) =>
      request<Part>('/api/parts', jsonInit('POST', { sampleId })),

    listDrawings: () => request<Drawing[]>('/api/drawings'),

    getDrawing: (id: string) => request<Drawing>(`/api/drawings/${encodeURIComponent(id)}`),

    createDrawing: (input: CreateDrawingInput) =>
      request<Drawing>('/api/drawings', jsonInit('POST', input)),

    updateDrawing: ({ id, params }: UpdateDrawingInput) =>
      request<Drawing>(`/api/drawings/${encodeURIComponent(id)}`, jsonInit('PATCH', { params })),

    deleteDrawing: (id: string) =>
      request<void>(`/api/drawings/${encodeURIComponent(id)}`, { method: 'DELETE' }),

    getLayers: (drawingId: string, jobId?: string) => {
      const qs = jobId ? `?jobId=${encodeURIComponent(jobId)}` : '';
      return request<LayersSummary>(`/api/drawings/${encodeURIComponent(drawingId)}/layers${qs}`);
    },

    fileUrl: (drawingId: string, name: SheetFileName, jobId?: string, download = false) => {
      const q = new URLSearchParams();
      if (jobId) q.set('jobId', jobId);
      if (download) q.set('download', '1');
      const qs = q.toString();
      return url(`/api/drawings/${encodeURIComponent(drawingId)}/files/${name}${qs ? `?${qs}` : ''}`);
    },

    wsUrl: (drawingId: string) => {
      const suffix = `/ws/drawings/${encodeURIComponent(drawingId)}`;
      if (base.startsWith('http://') || base.startsWith('https://')) {
        return `${base.replace(/^http/, 'ws')}${suffix}`;
      }
      if (typeof window === 'undefined') return null;
      const proto = window.location.protocol === 'https:' ? 'wss:' : 'ws:';
      return `${proto}//${window.location.host}${base}${suffix}`;
    },
  };
}
