import { MATERIALS, ORIENTATIONS, OUTPUTS, SHEETS, STANDARDS } from './reference';
import { sampleById } from './samples';
import type { DrawingParams, FieldErrors, PartSource } from './types';

export const MAX_MODEL_BYTES = 30 * 1024 * 1024;
export const MODEL_EXTENSIONS = ['step', 'stp', 'iges', 'igs'] as const;

export interface FileLike {
  name: string;
  size: number;
}

export function fileExtension(name: string): string {
  const dot = name.lastIndexOf('.');
  return dot > 0 ? name.slice(dot + 1).toLowerCase() : '';
}

/** Проверка модели до загрузки. Возвращает текст ошибки или null. */
export function validateModelFile(file: FileLike | null | undefined): string | null {
  if (!file) return 'Выберите файл модели.';
  if (!(MODEL_EXTENSIONS as readonly string[]).includes(fileExtension(file.name))) {
    return `Файл «${file.name}» не подойдёт: нужен .step, .stp, .iges или .igs.`;
  }
  if (file.size === 0) return `Файл «${file.name}» пустой. Сохраните модель заново.`;
  if (file.size > MAX_MODEL_BYTES) {
    return `Файл «${file.name}» больше 30 МБ. Загрузите модель одной детали.`;
  }
  return null;
}

const DESIGNATION_RE = /^[\p{L}\d.\- ]*$/u;

/** Проверка параметров чертежа. Одна и та же функция работает в форме и в мок-API. */
export function validateParams(params: DrawingParams): FieldErrors {
  const errors: FieldErrors = {};
  const tb = params.titleBlock;

  if (!STANDARDS.some((s) => s.id === params.standard)) errors.standard = 'Выберите стандарт.';
  if (!SHEETS.some((s) => s.id === params.sheet)) errors.sheet = 'Выберите формат листа.';
  if (!ORIENTATIONS.some((o) => o.id === params.orientation)) {
    errors.orientation = 'Выберите ориентацию.';
  }
  if (params.outputs.length === 0) errors.outputs = 'Отметьте хотя бы один формат файла.';
  else if (params.outputs.some((o) => !OUTPUTS.some((x) => x.id === o))) {
    errors.outputs = 'Неизвестный формат файла.';
  }

  const name = tb.name.trim();
  if (name.length === 0)
    errors.name = 'Укажите наименование детали — оно попадёт в основную надпись.';
  else if (name.length < 2) errors.name = 'Наименование слишком короткое: нужно хотя бы 2 символа.';
  else if (name.length > 60)
    errors.name = 'Наименование длиннее 60 символов не поместится в штамп.';

  if (tb.designation.length > 30) errors.designation = 'Обозначение — не длиннее 30 символов.';
  else if (!DESIGNATION_RE.test(tb.designation)) {
    errors.designation = 'В обозначении допустимы буквы, цифры, точка, дефис и пробел.';
  }

  if (!MATERIALS.some((m) => m.id === tb.material))
    errors.material = 'Выберите материал из списка.';
  if (tb.developer.length > 40) errors.developer = 'Фамилия разработчика — не длиннее 40 символов.';
  if (tb.organization.length > 60) errors.organization = 'Организация — не длиннее 60 символов.';

  return errors;
}

/** Совместимость детали-примера и стандарта: для листов из архива есть только один стандарт. */
export function validateSampleStandard(
  source: PartSource,
  sampleId: string | undefined,
  params: DrawingParams,
): FieldErrors {
  if (source !== 'sample') return {};
  if (!sampleId) return { sample: 'Выберите деталь из примеров.' };
  const sample = sampleById(sampleId);
  if (!sample) return { sample: 'Такой детали нет в примерах.' };
  if (!sample.standards.includes(params.standard)) {
    const list = sample.standards.join(', ');
    return { standard: `Для этой детали в примерах есть лист только по стандарту ${list}.` };
  }
  return {};
}

export const hasErrors = (errors: FieldErrors) => Object.values(errors).some(Boolean);

export interface DrawingFormValues {
  source: PartSource;
  file: FileLike | null;
  sampleId: string | null;
  params: DrawingParams;
}

/**
 * Проверка всей формы чертежа. В режиме редактирования модель уже загружена,
 * поэтому файл и выбор примера не проверяются.
 */
export function validateDrawingForm(
  values: DrawingFormValues,
  mode: 'create' | 'edit',
): FieldErrors {
  // порядок ключей = порядок полей в форме: так же идут пункты в сводке ошибок
  const errors: FieldErrors = {};
  if (mode === 'create' && values.source === 'upload') {
    const fileError = validateModelFile(values.file);
    if (fileError) errors.file = fileError;
  }
  const sampleErrors = validateSampleStandard(
    values.source,
    values.sampleId ?? undefined,
    values.params,
  );
  if (sampleErrors.sample) errors.sample = sampleErrors.sample;
  Object.assign(errors, validateParams(values.params));
  if (sampleErrors.standard) errors.standard = sampleErrors.standard;
  return errors;
}
