import type { MaterialId, Orientation, OutputFormat, SheetFormat, Standard } from './types.js';

export const STANDARD_IDS: readonly Standard[] = ['GOST', 'ISO', 'ASME'];
export const SHEET_IDS: readonly SheetFormat[] = ['auto', 'A4', 'A3', 'A2', 'A1'];
export const SHEET_ORDER: readonly Exclude<SheetFormat, 'auto'>[] = ['A4', 'A3', 'A2', 'A1'];
export const ORIENTATION_IDS: readonly Orientation[] = ['auto', 'landscape', 'portrait'];
export const OUTPUT_IDS: readonly OutputFormat[] = ['png', 'pdf', 'svg'];
export const MODEL_EXTENSIONS = ['step', 'stp', 'iges', 'igs'] as const;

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

export const MATERIAL_IDS: readonly MaterialId[] = MATERIALS.map((m) => m.id);
export const materialById = (id: MaterialId) => MATERIALS.find((m) => m.id === id) ?? MATERIALS[0];

export const ORIENTATION_LABEL: Record<Exclude<Orientation, 'auto'>, string> = {
  landscape: 'альбомная',
  portrait: 'книжная',
};

export const FLANGE_VOLUME_CM3 = 183.28;
export const massKg = (volumeCm3: number, density: number): number =>
  Math.round(((volumeCm3 * density) / 1000) * 100) / 100;
