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

export type SheetFileName = 'preview.png' | 'sheet.png' | 'sheet.pdf' | 'sheet.svg';

/**
 * Контракт API, который использует клиент:
 *
 *   getHealth       GET    /api/health
 *   getMe           GET    /api/auth/me
 *   register        POST   /api/auth/register
 *   login           POST   /api/auth/login
 *   logout          POST   /api/auth/logout
 *   listSamples     GET    /api/samples
 *   uploadPart      POST   /api/parts               (multipart)
 *   partFromSample  POST   /api/parts               (json)
 *   listDrawings    GET    /api/drawings
 *   getDrawing      GET    /api/drawings/:id
 *   createDrawing   POST   /api/drawings
 *   updateDrawing   PATCH  /api/drawings/:id
 *   deleteDrawing   DELETE /api/drawings/:id
 *   getLayers       GET    /api/drawings/:id/layers
 *   fileUrl         GET    /api/drawings/:id/files/:name
 *   wsUrl           WS     /ws/drawings/:id
 */
export interface DrawingsApi {
  getHealth(): Promise<HealthStatus>;
  getMe(): Promise<User>;
  register(input: RegisterInput): Promise<User>;
  login(input: LoginInput): Promise<User>;
  logout(): Promise<void>;
  listSamples(): Promise<SamplePart[]>;
  uploadPart(file: File): Promise<Part>;
  partFromSample(sampleId: string): Promise<Part>;
  listDrawings(): Promise<Drawing[]>;
  getDrawing(id: string): Promise<Drawing>;
  createDrawing(input: CreateDrawingInput): Promise<Drawing>;
  updateDrawing(input: UpdateDrawingInput): Promise<Drawing>;
  deleteDrawing(id: string): Promise<void>;
  getLayers(drawingId: string, jobId?: string): Promise<LayersSummary>;
  fileUrl(drawingId: string, name: SheetFileName, jobId?: string, download?: boolean): string;
  wsUrl(drawingId: string): string | null;
}

export function isApiError(value: unknown): value is ApiError {
  return (
    typeof value === 'object' &&
    value !== null &&
    'status' in value &&
    'code' in value &&
    'message' in value
  );
}

export function toApiError(error: unknown): ApiError {
  if (isApiError(error)) return error;
  return {
    status: 0,
    code: 'network',
    message: 'Не удалось связаться с сервером. Проверьте подключение и попробуйте ещё раз.',
  };
}
