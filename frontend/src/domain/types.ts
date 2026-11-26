/* Модель данных приложения. Повторяет сущности из защиты идеи: Part, Drawing, GenerationJob.
 * На этапе 4 те же типы будут описывать ответы REST API. */

export type Standard = 'GOST' | 'ISO' | 'ASME';
export type SheetFormat = 'auto' | 'A4' | 'A3' | 'A2' | 'A1';
export type Orientation = 'auto' | 'landscape' | 'portrait';
export type OutputFormat = 'png' | 'pdf' | 'svg';
export type MaterialId =
  | 'steel45'
  | 'steel20'
  | 'stainless'
  | 'amg6'
  | 'd16t'
  | 'brass'
  | 'bronze'
  | 'caprolon';

export interface TitleBlock {
  name: string;
  designation: string;
  material: MaterialId;
  developer: string;
  organization: string;
}

export interface DrawingParams {
  standard: Standard;
  sheet: SheetFormat;
  orientation: Orientation;
  outputs: OutputFormat[];
  titleBlock: TitleBlock;
}

export type PartSource = 'upload' | 'sample';

/** Загруженная модель или деталь из набора примеров. */
export interface Part {
  id: string;
  source: PartSource;
  filename: string;
  sizeBytes: number;
  /** Для деталей из набора примеров — ссылка на каталог. */
  sampleId?: string;
  createdAt: string;
}

export type JobStatus = 'queued' | 'running' | 'ok' | 'error';
export type JobStage = 'queued' | 'views' | 'dimensions' | 'layout' | 'render';

export interface SheetResult {
  kind: 'raster' | 'vector';
  /** Деталь каталога, чей лист показан. */
  sampleId: string;
  sheet: Exclude<SheetFormat, 'auto'>;
  orientation: Exclude<Orientation, 'auto'>;
  scale: string;
  views: number;
  dimensions: number;
  massKg: number | null;
  totalSeconds: number;
  /** Расхождения с тем, что просил пользователь (формат, ориентация, пример вместо своей детали). */
  notes: string[];
}

export interface JobError {
  code: 'timeout' | 'geometry' | 'load';
  message: string;
  detail?: string;
}

export interface GenerationJob {
  id: string;
  status: JobStatus;
  stage: JobStage;
  createdAt: string;
  finishedAt?: string;
  /** Параметры, с которыми запускалось построение. */
  params: DrawingParams;
  result?: SheetResult;
  error?: JobError;
}

export interface Drawing {
  id: string;
  part: Part;
  params: DrawingParams;
  /** История построений, последнее — в конце. */
  jobs: GenerationJob[];
  createdAt: string;
  updatedAt: string;
}

export interface CreateDrawingInput {
  partId: string;
  params: DrawingParams;
}

export interface UpdateDrawingInput {
  id: string;
  params: DrawingParams;
}

export type FieldErrors = Partial<Record<string, string>>;

export interface ApiError {
  status: number;
  code: 'network' | 'validation' | 'not_found' | 'server';
  message: string;
  fieldErrors?: FieldErrors;
}

export const latestJob = (drawing: Drawing): GenerationJob | undefined =>
  drawing.jobs[drawing.jobs.length - 1];
