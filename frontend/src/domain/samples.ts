import type { Orientation, SheetFormat, Standard } from './types';

/**
 * Каталог деталей-примеров. Листы построены генератором sheetgen (код от 21.11.2026),
 * числа — из его отчёта. Фланец строится прямо в браузере и доступен во всех стандартах.
 */
export interface SamplePart {
  id: string;
  name: string;
  kind: 'raster' | 'vector';
  /** Стандарты, для которых есть лист. */
  standards: Standard[];
  sheet: Exclude<SheetFormat, 'auto'>;
  orientation: Exclude<Orientation, 'auto'>;
  scale: string;
  sizeMm: number;
  faces: number;
  holes: number;
  dimensions: number;
  views: number;
  seconds: number;
  /** STEP-файл в исходном наборе, МБ. */
  stepMb: number;
  /** Если задано — генератор на этой детали падает (реальный случай). */
  failure?: { message: string; detail: string };
}

export const SAMPLES: SamplePart[] = [
  {
    id: 'flange-demo',
    name: 'Фланец',
    kind: 'vector',
    standards: ['GOST', 'ISO', 'ASME'],
    sheet: 'A4',
    orientation: 'landscape',
    scale: '1:1',
    sizeMm: 120,
    faces: 14,
    holes: 4,
    dimensions: 7,
    views: 2,
    seconds: 1.2,
    stepMb: 0.05,
  },
  {
    id: 's8_r904_3_60',
    name: 'Корпус',
    kind: 'raster',
    standards: ['ASME'],
    sheet: 'A1',
    orientation: 'landscape',
    scale: '2:1',
    sizeMm: 49,
    faces: 79,
    holes: 18,
    dimensions: 61,
    views: 4,
    seconds: 3.5,
    stepMb: 0.24,
  },
  {
    id: 's3_r904_0_67',
    name: 'Кронштейн',
    kind: 'raster',
    standards: ['GOST'],
    sheet: 'A2',
    orientation: 'landscape',
    scale: '2,5:1',
    sizeMm: 51,
    faces: 161,
    holes: 25,
    dimensions: 37,
    views: 3,
    seconds: 7.1,
    stepMb: 0.59,
  },
  {
    id: 's8_r904_1_56',
    name: 'Втулка',
    kind: 'raster',
    standards: ['ISO'],
    sheet: 'A1',
    orientation: 'landscape',
    scale: '1:1',
    sizeMm: 136,
    faces: 375,
    holes: 10,
    dimensions: 48,
    views: 3,
    seconds: 10.7,
    stepMb: 1.67,
  },
  {
    id: 's2_r904_1_43',
    name: 'Крышка',
    kind: 'raster',
    standards: ['GOST'],
    sheet: 'A1',
    orientation: 'landscape',
    scale: '1:1',
    sizeMm: 170,
    faces: 209,
    holes: 0,
    dimensions: 58,
    views: 3,
    seconds: 7.5,
    stepMb: 1.24,
  },
  {
    id: 's2_r904_0_13',
    name: 'Кронштейн',
    kind: 'raster',
    standards: ['ASME'],
    sheet: 'A1',
    orientation: 'landscape',
    scale: '4:1',
    sizeMm: 34,
    faces: 290,
    holes: 4,
    dimensions: 63,
    views: 6,
    seconds: 7.6,
    stepMb: 1.23,
  },
  {
    id: 's6_r904_2_49',
    name: 'Корпус',
    kind: 'raster',
    standards: ['GOST'],
    sheet: 'A1',
    orientation: 'portrait',
    scale: '2,5:1',
    sizeMm: 62,
    faces: 167,
    holes: 7,
    dimensions: 70,
    views: 6,
    seconds: 6.3,
    stepMb: 0.77,
  },
  {
    id: 's6_r904_1_44',
    name: 'Втулка',
    kind: 'raster',
    standards: ['ISO'],
    sheet: 'A1',
    orientation: 'landscape',
    scale: '5:1',
    sizeMm: 27,
    faces: 171,
    holes: 16,
    dimensions: 35,
    views: 4,
    seconds: 9.8,
    stepMb: 0.65,
  },
  {
    id: 's3_r904_1_2',
    name: 'Корпус',
    kind: 'raster',
    standards: ['GOST'],
    sheet: 'A1',
    orientation: 'landscape',
    scale: '2,5:1',
    sizeMm: 47,
    faces: 218,
    holes: 7,
    dimensions: 51,
    views: 5,
    seconds: 9.1,
    stepMb: 1.17,
  },
  {
    id: 's7_r904_0_128',
    name: 'Корпус',
    kind: 'raster',
    standards: ['ASME'],
    sheet: 'A1',
    orientation: 'portrait',
    scale: '1:1',
    sizeMm: 169,
    faces: 181,
    holes: 8,
    dimensions: 108,
    views: 6,
    seconds: 15.2,
    stepMb: 0.8,
  },
  {
    id: 's8_r904_0_120',
    name: 'Корпус',
    kind: 'raster',
    standards: ['GOST'],
    sheet: 'A1',
    orientation: 'landscape',
    scale: '2:1',
    sizeMm: 100,
    faces: 140,
    holes: 12,
    dimensions: 94,
    views: 6,
    seconds: 9.3,
    stepMb: 0.55,
  },
  {
    id: 's7_r904_0_84',
    name: 'Корпус',
    kind: 'raster',
    standards: ['GOST'],
    sheet: 'A1',
    orientation: 'landscape',
    scale: '4:1',
    sizeMm: 28,
    faces: 262,
    holes: 12,
    dimensions: 109,
    views: 11,
    seconds: 11,
    stepMb: 1.02,
  },
  {
    id: 's2_r904_2_159',
    name: 'Корпус',
    kind: 'raster',
    standards: ['GOST'],
    sheet: 'A1',
    orientation: 'landscape',
    scale: '2:1',
    sizeMm: 46,
    faces: 378,
    holes: 8,
    dimensions: 125,
    views: 3,
    seconds: 0,
    stepMb: 1.55,
    failure: {
      message:
        'Не удалось проставить размеры: при пересчёте геометрии вида получилось недопустимое значение. Попробуйте другую деталь — этот случай разбирается.',
      detail: "ExprError: ValueError: math domain error в '-(d_69) + d_93 - d_13 - sqrt(...)'",
    },
  },
];

export const sampleById = (id: string): SamplePart | undefined => SAMPLES.find((s) => s.id === id);

const base = import.meta.env.BASE_URL;

export const sampleImage = (id: string, size: 'thumb' | 'preview' | 'full') =>
  `${base}samples/sheets/${id}-${size}.webp`;

export const sampleIso = (id: string) => `${base}samples/iso/${id}.webp`;
