import { materialById } from './reference';
import { sampleImage } from './samples';
import { buildFlangeSheet, type LayerState } from './sheetSvg';
import type { DrawingParams, GenerationJob } from './types';

/** SVG листа фланца по параметрам задачи. */
export function vectorSheetFor(job: GenerationJob, layers?: LayerState, forExport = false): string {
  const p: DrawingParams = job.params;
  const tb = p.titleBlock;
  return buildFlangeSheet(
    p.standard,
    {
      name: tb.name,
      designation: tb.designation,
      material: materialById(tb.material).label,
      developer: tb.developer,
      organization: tb.organization,
      date: new Date(job.finishedAt ?? job.createdAt),
      massKg: job.result?.massKg ?? null,
    },
    { layers, forExport },
  );
}

export const rasterSheetFor = (job: GenerationJob, size: 'thumb' | 'preview' | 'full') =>
  job.result?.sampleId ? sampleImage(job.result.sampleId, size) : '';

export const safeFileName = (s: string) =>
  (s.trim() || 'drawing')
    .replace(/[\\/:*?"<>|]+/g, '_')
    .replace(/\s+/g, '_')
    .slice(0, 60);

export function downloadBlob(blob: Blob, filename: string) {
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = filename;
  document.body.append(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

function loadImage(src: string): Promise<HTMLImageElement> {
  return new Promise((resolve, reject) => {
    const img = new Image();
    img.onload = () => resolve(img);
    img.onerror = () => reject(new Error('Не удалось загрузить изображение листа.'));
    img.src = src;
  });
}

/** Рисует изображение на холсте и отдаёт PNG. Ширина — в пикселях итогового файла. */
export async function imageToPng(src: string, width?: number): Promise<Blob> {
  const img = await loadImage(src);
  const w = width ?? img.naturalWidth;
  const h = Math.round((img.naturalHeight / img.naturalWidth) * w);
  const canvas = document.createElement('canvas');
  canvas.width = w;
  canvas.height = h;
  const ctx = canvas.getContext('2d');
  if (!ctx) throw new Error('Браузер не поддерживает холст.');
  ctx.fillStyle = '#ffffff';
  ctx.fillRect(0, 0, w, h);
  ctx.drawImage(img, 0, 0, w, h);
  return new Promise((resolve, reject) =>
    canvas.toBlob(
      (b) => (b ? resolve(b) : reject(new Error('Не удалось собрать PNG.'))),
      'image/png',
    ),
  );
}

export function svgDataUrl(svg: string): string {
  return `data:image/svg+xml;charset=utf-8,${encodeURIComponent(svg)}`;
}
