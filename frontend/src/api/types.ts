import type {
  ApiError,
  CreateDrawingInput,
  Drawing,
  Part,
  UpdateDrawingInput,
} from '../domain/types';
import type { SamplePart } from '../domain/samples';

/**
 * Контракт API, который использует клиент. На этапе 3 его реализует мок в браузере,
 * на этапе 4 — HTTP-клиент к собственному серверу с теми же методами:
 *
 *   listSamples     GET    /api/samples
 *   uploadPart      POST   /api/parts               (multipart)
 *   listDrawings    GET    /api/drawings
 *   getDrawing      GET    /api/drawings/:id
 *   createDrawing   POST   /api/drawings
 *   updateDrawing   PATCH  /api/drawings/:id
 *   deleteDrawing   DELETE /api/drawings/:id
 */
export interface DrawingsApi {
  listSamples(): Promise<SamplePart[]>;
  uploadPart(file: File): Promise<Part>;
  partFromSample(sampleId: string): Promise<Part>;
  listDrawings(): Promise<Drawing[]>;
  getDrawing(id: string): Promise<Drawing>;
  createDrawing(input: CreateDrawingInput): Promise<Drawing>;
  updateDrawing(input: UpdateDrawingInput): Promise<Drawing>;
  deleteDrawing(id: string): Promise<void>;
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
