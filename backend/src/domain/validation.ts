import { z } from 'zod';
import { MODEL_EXTENSIONS } from './reference.js';
import { sampleById } from './samples.js';
import type { DrawingParams, FieldErrors, PartSource } from './types.js';

const DESIGNATION_RE = /^[\p{L}\d.\- ]*$/u;

export const registerSchema = z.object({
  name: z
    .string({ required_error: 'Укажите имя.' })
    .trim()
    .min(2, 'Имя должно быть не короче 2 символов.')
    .max(60, 'Имя не длиннее 60 символов.'),
  email: z
    .string({ required_error: 'Укажите email.' })
    .trim()
    .toLowerCase()
    .email('Введите корректный адрес электронной почты.')
    .max(120, 'Email слишком длинный.'),
  password: z
    .string({ required_error: 'Укажите пароль.' })
    .min(6, 'Пароль должен содержать минимум 6 символов.')
    .max(100, 'Пароль не длиннее 100 символов.'),
});

export const loginSchema = z.object({
  email: z
    .string({ required_error: 'Укажите email.' })
    .trim()
    .toLowerCase()
    .email('Введите корректный адрес электронной почты.'),
  password: z.string({ required_error: 'Укажите пароль.' }).min(1, 'Введите пароль.'),
});

const titleBlockSchema = z.object({
  name: z
    .string({ required_error: 'Укажите наименование детали — оно попадёт в основную надпись.' })
    .transform((s) => s.trim())
    .refine((s) => s.length > 0, 'Укажите наименование детали — оно попадёт в основную надпись.')
    .refine((s) => s.length >= 2, 'Наименование слишком короткое: нужно хотя бы 2 символа.')
    .refine((s) => s.length <= 60, 'Наименование длиннее 60 символов не поместится в штамп.'),
  designation: z
    .string()
    .default('')
    .refine((s) => s.length <= 30, 'Обозначение — не длиннее 30 символов.')
    .refine(
      (s) => DESIGNATION_RE.test(s),
      'В обозначении допустимы буквы, цифры, точка, дефис и пробел.',
    ),
  material: z.enum(
    ['steel45', 'steel20', 'stainless', 'amg6', 'd16t', 'brass', 'bronze', 'caprolon'],
    { errorMap: () => ({ message: 'Выберите материал из списка.' }) },
  ),
  developer: z
    .string()
    .default('')
    .refine((s) => s.length <= 40, 'Фамилия разработчика — не длиннее 40 символов.'),
  organization: z
    .string()
    .default('')
    .refine((s) => s.length <= 60, 'Организация — не длиннее 60 символов.'),
});

export const drawingParamsSchema = z.object({
  standard: z.enum(['GOST', 'ISO', 'ASME'], {
    errorMap: () => ({ message: 'Выберите стандарт.' }),
  }),
  sheet: z.enum(['auto', 'A4', 'A3', 'A2', 'A1'], {
    errorMap: () => ({ message: 'Выберите формат листа.' }),
  }),
  orientation: z.enum(['auto', 'landscape', 'portrait'], {
    errorMap: () => ({ message: 'Выберите ориентацию.' }),
  }),
  outputs: z
    .array(
      z.enum(['png', 'pdf', 'svg'], {
        errorMap: () => ({ message: 'Неизвестный формат файла.' }),
      }),
    )
    .min(1, 'Отметьте хотя бы один формат файла.')
    .transform((arr) => Array.from(new Set(arr))),
  titleBlock: titleBlockSchema,
});

export const createDrawingSchema = z.object({
  partId: z.string({ required_error: 'Не указана модель детали.' }).min(1, 'Не указана модель детали.'),
  params: drawingParamsSchema,
});

export const updateDrawingSchema = z.object({
  params: drawingParamsSchema,
});

export const samplePartSchema = z.object({
  sampleId: z.string({ required_error: 'Выберите деталь из примеров.' }).min(1),
});

export function zodFieldErrors(err: z.ZodError): FieldErrors {
  const out: FieldErrors = {};
  for (const issue of err.issues) {
    const key = String(issue.path[issue.path.length - 1] ?? 'form');
    if (!out[key]) out[key] = issue.message;
  }
  return out;
}

export function fileExtension(name: string): string {
  const dot = name.lastIndexOf('.');
  return dot > 0 ? name.slice(dot + 1).toLowerCase() : '';
}

export function validateUploadedFile(
  filename: string,
  sizeBytes: number,
  maxBytes: number,
): { status: number; message: string } | null {
  if (!(MODEL_EXTENSIONS as readonly string[]).includes(fileExtension(filename))) {
    return {
      status: 415,
      message: `Файл «${filename}» не подойдёт: нужен .step, .stp, .iges или .igs.`,
    };
  }
  if (sizeBytes === 0) {
    return {
      status: 422,
      message: `Файл «${filename}» пустой. Сохраните модель заново.`,
    };
  }
  if (sizeBytes > maxBytes) {
    return {
      status: 413,
      message: `Файл «${filename}» больше 30 МБ. Загрузите модель одной детали.`,
    };
  }
  return null;
}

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
    return {
      standard: `Для этой детали в примерах есть лист только по стандарту ${sample.standards.join(', ')}.`,
    };
  }
  return {};
}
