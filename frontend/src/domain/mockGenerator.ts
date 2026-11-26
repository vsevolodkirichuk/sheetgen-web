import { materialById, SHEET_ORDER, ORIENTATION_LABEL, STANDARD_LABEL } from './reference';
import { SAMPLES, sampleById, type SamplePart } from './samples';
import { hashString } from './format';
import type { DrawingParams, JobError, Part, SheetResult } from './types';

/** Объём фланца-примера, см³ (диск ⌀120×15 с отверстием ⌀40 и 4×⌀12, ступица ⌀60×25). */
export const FLANGE_VOLUME_CM3 = 183.28;

export function massKg(volumeCm3: number, density: number): number {
  return Math.round(((volumeCm3 * density) / 1000) * 100) / 100;
}

/**
 * Какой лист показать. Для детали из примеров — её лист. Для своей модели в MVP
 * генератора нет, поэтому берётся пример с тем же стандартом, детерминированно по имени файла.
 */
export function pickSample(part: Part, params: DrawingParams): SamplePart {
  if (part.source === 'sample' && part.sampleId) {
    const own = sampleById(part.sampleId);
    if (own) return own;
  }
  const pool = SAMPLES.filter((s) => !s.failure && s.standards.includes(params.standard));
  return pool[hashString(`${part.filename}:${part.sizeBytes}`) % pool.length];
}

export type GenerationOutcome = { ok: true; result: SheetResult } | { ok: false; error: JobError };

export function generateSheet(part: Part, params: DrawingParams): GenerationOutcome {
  const sample = pickSample(part, params);
  if (sample.failure) {
    return {
      ok: false,
      error: { code: 'geometry', message: sample.failure.message, detail: sample.failure.detail },
    };
  }

  const notes: string[] = [];
  if (part.source === 'upload') {
    notes.push(
      `Это MVP без сервера: вместо вашей модели показан лист детали из примеров по ${STANDARD_LABEL[params.standard]}. Настоящее построение появится на этапе 4.`,
    );
  }
  if (params.sheet !== 'auto' && params.sheet !== sample.sheet) {
    const wanted = SHEET_ORDER.indexOf(params.sheet);
    const got = SHEET_ORDER.indexOf(sample.sheet);
    notes.push(
      got > wanted
        ? `На ${params.sheet} виды с размерами не помещаются — лист построен на ${sample.sheet}.`
        : `Деталь поместилась на меньший формат — лист построен на ${sample.sheet}.`,
    );
  }
  if (params.orientation !== 'auto' && params.orientation !== sample.orientation) {
    notes.push(`Ориентация выбрана по раскладке видов: ${ORIENTATION_LABEL[sample.orientation]}.`);
  }
  if (sample.kind === 'raster') {
    notes.push(
      'Основная надпись на этом листе — исходная из архива; поля формы попадают на лист фланца-примера.',
    );
  }

  const mass =
    sample.kind === 'vector'
      ? massKg(FLANGE_VOLUME_CM3, materialById(params.titleBlock.material).density)
      : null;

  return {
    ok: true,
    result: {
      kind: sample.kind,
      sampleId: sample.id,
      sheet: sample.sheet,
      orientation: sample.orientation,
      scale: sample.scale,
      views: sample.views,
      dimensions: sample.dimensions,
      massKg: mass,
      totalSeconds: sample.seconds,
      notes,
    },
  };
}
