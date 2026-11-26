import type {
  DrawingParams,
  MaterialId,
  Orientation,
  OutputFormat,
  SheetFormat,
  Standard,
} from './types';

export const STANDARDS: { id: Standard; label: string; hint: string }[] = [
  {
    id: 'GOST',
    label: 'ГОСТ',
    hint: 'Первый угол проецирования, мм, основная надпись по ГОСТ 2.104',
  },
  { id: 'ISO', label: 'ISO', hint: 'Первый угол проецирования, мм, основная надпись ISO 7200' },
  { id: 'ASME', label: 'ASME', hint: 'Третий угол проецирования, дюймы или мм, ASME Y14.1' },
];

export const STANDARD_LABEL: Record<Standard, string> = { GOST: 'ГОСТ', ISO: 'ISO', ASME: 'ASME' };

export const SHEETS: { id: SheetFormat; label: string }[] = [
  { id: 'auto', label: 'Авто: подобрать формат' },
  { id: 'A4', label: 'A4 (297 × 210)' },
  { id: 'A3', label: 'A3 (420 × 297)' },
  { id: 'A2', label: 'A2 (594 × 420)' },
  { id: 'A1', label: 'A1 (841 × 594)' },
];

/** Форматы по возрастанию: нужен для сравнения «просили A3 — получилось A1». */
export const SHEET_ORDER: Exclude<SheetFormat, 'auto'>[] = ['A4', 'A3', 'A2', 'A1'];

export const ORIENTATIONS: { id: Orientation; label: string }[] = [
  { id: 'auto', label: 'Авто' },
  { id: 'landscape', label: 'Альбомная' },
  { id: 'portrait', label: 'Книжная' },
];

export const ORIENTATION_LABEL: Record<Exclude<Orientation, 'auto'>, string> = {
  landscape: 'альбомная',
  portrait: 'книжная',
};

export const OUTPUTS: { id: OutputFormat; label: string }[] = [
  { id: 'png', label: 'PNG' },
  { id: 'pdf', label: 'PDF' },
  { id: 'svg', label: 'SVG' },
];

/** Плотность, г/см³ — по ней считается масса в основной надписи. */
export const MATERIALS: { id: MaterialId; label: string; density: number }[] = [
  { id: 'steel45', label: 'Сталь 45 ГОСТ 1050–2013', density: 7.85 },
  { id: 'steel20', label: 'Сталь 20 ГОСТ 1050–2013', density: 7.85 },
  { id: 'stainless', label: 'Сталь 12Х18Н10Т ГОСТ 5632–2014', density: 7.9 },
  { id: 'amg6', label: 'АМг6 ГОСТ 4784–2019', density: 2.64 },
  { id: 'd16t', label: 'Д16Т ГОСТ 4784–2019', density: 2.78 },
  { id: 'brass', label: 'Латунь ЛС59-1 ГОСТ 15527–2004', density: 8.5 },
  { id: 'bronze', label: 'БрАЖ9-4 ГОСТ 18175–78', density: 7.6 },
  { id: 'caprolon', label: 'Капролон ТУ 2224-036-00203803', density: 1.15 },
];

export const materialById = (id: MaterialId) => MATERIALS.find((m) => m.id === id) ?? MATERIALS[0];

export const DEFAULT_PARAMS: DrawingParams = {
  standard: 'GOST',
  sheet: 'auto',
  orientation: 'auto',
  outputs: ['png', 'pdf'],
  titleBlock: { name: '', designation: '', material: 'steel45', developer: '', organization: '' },
};
