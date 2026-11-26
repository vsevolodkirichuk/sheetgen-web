import type { JobStage, JobStatus } from './types';

/** Длительность этапов имитации построения, мс. Порядок — как в конвейере sheetgen. */
export const STAGE_TIMELINE: { stage: JobStage; ms: number; label: string }[] = [
  { stage: 'queued', ms: 900, label: 'В очереди' },
  { stage: 'views', ms: 1500, label: 'Виды и разрезы' },
  { stage: 'dimensions', ms: 2200, label: 'Размеры' },
  { stage: 'layout', ms: 1000, label: 'Компоновка листа' },
  { stage: 'render', ms: 700, label: 'Отрисовка файлов' },
];

export const TOTAL_MS = STAGE_TIMELINE.reduce((sum, s) => sum + s.ms, 0);

export const STAGE_LABEL: Record<JobStage, string> = Object.fromEntries(
  STAGE_TIMELINE.map((s) => [s.stage, s.label]),
) as Record<JobStage, string>;

export interface JobProgress {
  status: JobStatus;
  stage: JobStage;
  /** 0…1 */
  progress: number;
}

/**
 * Состояние задачи по прошедшему времени. Если задача должна упасть,
 * она падает в конце этапа «Размеры» — там же, где падает настоящий генератор.
 */
export function deriveJobProgress(elapsedMs: number, fails = false, speed = 1): JobProgress {
  const t = Math.max(0, elapsedMs) * speed;
  let acc = 0;
  for (const step of STAGE_TIMELINE) {
    const end = acc + step.ms;
    if (fails && step.stage === 'dimensions' && t >= end) {
      return { status: 'error', stage: 'dimensions', progress: end / TOTAL_MS };
    }
    if (t < end) {
      return {
        status: step.stage === 'queued' ? 'queued' : 'running',
        stage: step.stage,
        progress: t / TOTAL_MS,
      };
    }
    acc = end;
  }
  return { status: 'ok', stage: 'render', progress: 1 };
}

export const isFinal = (status: JobStatus) => status === 'ok' || status === 'error';
