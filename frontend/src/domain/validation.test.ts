import { describe, expect, it } from 'vitest';
import { DEFAULT_PARAMS } from './reference';
import type { DrawingParams } from './types';
import {
  fileExtension,
  validateDrawingForm,
  validateModelFile,
  validateParams,
} from './validation';

const params = (
  patch: Partial<DrawingParams['titleBlock']> = {},
  rest: Partial<DrawingParams> = {},
): DrawingParams => ({
  ...DEFAULT_PARAMS,
  ...rest,
  titleBlock: { ...DEFAULT_PARAMS.titleBlock, name: 'Фланец', ...patch },
});

describe('validateModelFile', () => {
  it('принимает STEP и IGES в любом регистре', () => {
    expect(validateModelFile({ name: 'part.STEP', size: 1000 })).toBeNull();
    expect(validateModelFile({ name: 'part.igs', size: 1000 })).toBeNull();
  });

  it('отклоняет чужие расширения, пустой и слишком большой файл', () => {
    expect(validateModelFile({ name: 'part.stl', size: 10 })).toMatch(/не подойдёт/);
    expect(validateModelFile({ name: 'part.step', size: 0 })).toMatch(/пустой/);
    expect(validateModelFile({ name: 'part.step', size: 31 * 1024 * 1024 })).toMatch(/30 МБ/);
    expect(validateModelFile(null)).toMatch(/Выберите файл/);
  });

  it('берёт расширение после последней точки', () => {
    expect(fileExtension('flange.v2.final.stp')).toBe('stp');
    expect(fileExtension('.step')).toBe('');
  });
});

describe('validateParams', () => {
  it('корректные параметры — без ошибок', () => {
    expect(validateParams(params())).toEqual({});
  });

  it('требует наименование от 2 до 60 символов', () => {
    expect(validateParams(params({ name: '  ' })).name).toMatch(/Укажите/);
    expect(validateParams(params({ name: 'Ф' })).name).toMatch(/короткое/);
    expect(validateParams(params({ name: 'Ф'.repeat(61) })).name).toMatch(/60/);
  });

  it('проверяет символы обозначения и хотя бы один формат файла', () => {
    expect(validateParams(params({ designation: 'SGW.01-001 А' })).designation).toBeUndefined();
    expect(validateParams(params({ designation: 'SGW/01' })).designation).toMatch(/допустимы/);
    expect(validateParams(params({}, { outputs: [] })).outputs).toMatch(/хотя бы один/);
  });
});

describe('validateDrawingForm', () => {
  it('для загрузки требует файл, а в режиме редактирования — нет', () => {
    const values = { source: 'upload' as const, file: null, sampleId: null, params: params() };
    expect(validateDrawingForm(values, 'create').file).toBeDefined();
    expect(validateDrawingForm(values, 'edit').file).toBeUndefined();
  });

  it('не даёт выбрать стандарт, для которого у примера нет листа', () => {
    const values = {
      source: 'sample' as const,
      file: null,
      sampleId: 's8_r904_1_56',
      params: params({}, { standard: 'GOST' }),
    };
    expect(validateDrawingForm(values, 'create').standard).toMatch(/только по стандарту ISO/);
  });

  it('ставит ошибки в порядке полей формы', () => {
    const values = {
      source: 'upload' as const,
      file: null,
      sampleId: null,
      params: params({ name: '' }),
    };
    expect(Object.keys(validateDrawingForm(values, 'create'))).toEqual(['file', 'name']);
  });
});
