import fs from 'node:fs';
import path from 'node:path';
import zlib from 'node:zlib';
import { materialById } from './reference.js';
import type { DrawingParams, LayersSummary } from './types.js';

const escapeXml = (s: string) =>
  s.replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;');

const toAscii = (s: string) =>
  s
    .replace(/[^\x20-\x7E]/g, (ch) => {
      const map: Record<string, string> = {
        А: 'A', Б: 'B', В: 'V', Г: 'G', Д: 'D', Е: 'E', Ё: 'E', Ж: 'Zh', З: 'Z', И: 'I',
        Й: 'Y', К: 'K', Л: 'L', М: 'M', Н: 'N', О: 'O', П: 'P', Р: 'R', С: 'S', Т: 'T',
        У: 'U', Ф: 'F', Х: 'Kh', Ц: 'Ts', Ч: 'Ch', Ш: 'Sh', Щ: 'Shch', Ы: 'Y', Э: 'E', Ю: 'Yu', Я: 'Ya',
        а: 'a', б: 'b', в: 'v', г: 'g', д: 'd', е: 'e', ё: 'e', ж: 'zh', з: 'z', и: 'i',
        й: 'y', к: 'k', л: 'l', м: 'm', н: 'n', о: 'o', п: 'p', р: 'r', с: 's', т: 't',
        у: 'u', ф: 'f', х: 'kh', ц: 'ts', ч: 'ch', ш: 'sh', щ: 'shch', ы: 'y', э: 'e', ю: 'yu', я: 'ya',
      };
      return map[ch] ?? '';
    })
    .replace(/[()\\]/g, '');

/** Строит корректный одностраничный PDF 1.4 без внешних зависимостей (для mock-режима и векторного фланца). */
export function buildSimplePdf(lines: string[]): Buffer {
  const contentLines = [
    'BT',
    '/F1 18 Tf',
    '56 540 Td',
    `(${toAscii(lines[0] ?? 'Sheetgen Web Drawing')}) Tj`,
    '/F1 11 Tf',
    '0 -28 Td',
    ...lines.slice(1).flatMap((line) => [`(${toAscii(line)}) Tj`, '0 -18 Td']),
    'ET',
    '0.8 w 28 28 786 539 re S',
  ].join('\n');

  const objects: string[] = [
    '1 0 obj << /Type /Catalog /Pages 2 0 R >> endobj',
    '2 0 obj << /Type /Pages /Kids [3 0 R] /Count 1 >> endobj',
    '3 0 obj << /Type /Page /Parent 2 0 R /MediaBox [0 0 842 595] /Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >> endobj',
    `4 0 obj << /Length ${Buffer.byteLength(contentLines, 'ascii')} >> stream\n${contentLines}\nendstream endobj`,
    '5 0 obj << /Type /Font /Subtype /Type1 /BaseFont /Helvetica >> endobj',
  ];

  let out = '%PDF-1.4\n';
  const offsets: number[] = [0];
  for (const obj of objects) {
    offsets.push(Buffer.byteLength(out, 'ascii'));
    out += `${obj}\n`;
  }
  const xrefPos = Buffer.byteLength(out, 'ascii');
  out += `xref\n0 ${objects.length + 1}\n0000000000 65535 f \n`;
  for (let i = 1; i <= objects.length; i += 1) {
    out += `${String(offsets[i]).padStart(10, '0')} 00000 n \n`;
  }
  out += `trailer << /Size ${objects.length + 1} /Root 1 0 R >>\nstartxref\n${xrefPos}\n%%EOF\n`;
  return Buffer.from(out, 'ascii');
}

function crc32(buf: Buffer): number {
  let c = 0xffffffff;
  for (let i = 0; i < buf.length; i += 1) {
    c ^= buf[i];
    for (let k = 0; k < 8; k += 1) c = c & 1 ? 0xedb88320 ^ (c >>> 1) : c >>> 1;
  }
  return (c ^ 0xffffffff) >>> 0;
}

function pngChunk(type: string, data: Buffer): Buffer {
  const len = Buffer.alloc(4);
  len.writeUInt32BE(data.length, 0);
  const t = Buffer.from(type, 'ascii');
  const crc = Buffer.alloc(4);
  crc.writeUInt32BE(crc32(Buffer.concat([t, data])), 0);
  return Buffer.concat([len, t, data, crc]);
}

/** Минимальный валидный растровый PNG (белый лист с рамкой и осями) для mock-режима. */
export function buildPlaceholderPng(width = 420, height = 297): Buffer {
  const rowSize = 1 + width * 3;
  const raw = Buffer.alloc(rowSize * height, 255);
  for (let y = 0; y < height; y += 1) {
    raw[y * rowSize] = 0; // filter None
    for (let x = 0; x < width; x += 1) {
      const border = x === 20 || x === width - 8 || y === 8 || y === height - 8;
      const inFrame = x >= 20 && x <= width - 8 && y >= 8 && y <= height - 8;
      const tb = inFrame && x >= width - 190 && y >= height - 60 && (x === width - 190 || y === height - 60);
      const rect = (x === 80 || x === 180) && y >= 70 && y <= 200;
      const rectH = (y === 70 || y === 200) && x >= 80 && x <= 180;
      const dx = x - 290;
      const dy = y - 135;
      const r = Math.hypot(dx, dy);
      const ring = Math.abs(r - 58) < 1 || Math.abs(r - 24) < 1;
      if (border || tb || rect || rectH || ring) {
        const idx = y * rowSize + 1 + x * 3;
        raw[idx] = 27;
        raw[idx + 1] = 29;
        raw[idx + 2] = 32;
      }
    }
  }
  const ihdr = Buffer.alloc(13);
  ihdr.writeUInt32BE(width, 0);
  ihdr.writeUInt32BE(height, 4);
  ihdr[8] = 8; // bit depth
  ihdr[9] = 2; // RGB
  const idat = zlib.deflateSync(raw);
  return Buffer.concat([
    Buffer.from([137, 80, 78, 71, 13, 10, 26, 10]),
    pngChunk('IHDR', ihdr),
    pngChunk('IDAT', idat),
    pngChunk('IEND', Buffer.alloc(0)),
  ]);
}

export function buildMockSvg(filename: string, params: DrawingParams, mass: number): string {
  const tb = params.titleBlock;
  const mat = materialById(tb.material).label;
  return `<?xml version="1.0" encoding="UTF-8"?>
<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 297 210" width="297mm" height="210mm">
  <rect width="297" height="210" fill="#ffffff"/>
  <rect x="20" y="5" width="272" height="200" fill="none" stroke="#1b1d20" stroke-width="0.6"/>
  <g class="l-visible" fill="none" stroke="#1b1d20" stroke-width="0.6">
    <rect x="52" y="46" width="54" height="84"/>
    <circle cx="196" cy="88" r="42"/>
    <circle cx="196" cy="88" r="16"/>
  </g>
  <g class="l-center" fill="none" stroke="#1b1d20" stroke-width="0.25" stroke-dasharray="8 2 1 2">
    <line x1="44" y1="88" x2="114" y2="88"/>
    <line x1="146" y1="88" x2="246" y2="88"/>
    <line x1="196" y1="38" x2="196" y2="138"/>
  </g>
  <g class="tb" fill="none" stroke="#1b1d20" stroke-width="0.5">
    <rect x="122" y="160" width="170" height="45"/>
    <line x1="122" y1="175" x2="292" y2="175"/>
    <line x1="122" y1="190" x2="292" y2="190"/>
  </g>
  <g fill="#1b1d20" font-family="sans-serif">
    <text x="207" y="170" font-size="4.8" text-anchor="middle">${escapeXml(tb.name)}</text>
    <text x="207" y="185" font-size="3.4" text-anchor="middle">${escapeXml(tb.designation || filename)} · ${params.standard} · ${mass} kg</text>
    <text x="207" y="199" font-size="2.8" text-anchor="middle">${escapeXml(mat)} ${escapeXml(tb.developer)} ${escapeXml(tb.organization)}</text>
  </g>
</svg>`;
}

export function writeMockArtifacts(
  outDir: string,
  filename: string,
  params: DrawingParams,
  mass: number,
  sheet: string,
): void {
  fs.mkdirSync(outDir, { recursive: true });
  const png = buildPlaceholderPng();
  fs.writeFileSync(path.join(outDir, 'sheet.png'), png);
  fs.writeFileSync(path.join(outDir, 'preview.png'), png);
  fs.writeFileSync(path.join(outDir, 'sheet.svg'), buildMockSvg(filename, params, mass), 'utf-8');
  fs.writeFileSync(
    path.join(outDir, 'sheet.pdf'),
    buildSimplePdf([
      `Sheetgen Web - ${params.titleBlock.name}`,
      `Designation: ${params.titleBlock.designation || '-'}`,
      `Source file: ${filename}`,
      `Standard: ${params.standard} | Sheet: ${sheet} | Orientation: ${params.orientation}`,
      `Material: ${materialById(params.titleBlock.material).label} | Mass: ${mass} kg`,
      `Developer: ${params.titleBlock.developer || '-'} | Organization: ${params.titleBlock.organization || '-'}`,
    ]),
  );
  const layers: LayersSummary = {
    widthMm: 297,
    heightMm: 210,
    totalPrimitives: 18,
    layers: { visible: 3, hidden: 2, center: 3, dims: 4, hatch: 2, frame: 4 },
  };
  fs.writeFileSync(path.join(outDir, 'layers.json'), JSON.stringify(layers), 'utf-8');
}
