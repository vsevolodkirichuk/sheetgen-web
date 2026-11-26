/*
 * Лист фланца-примера в SVG: A4, масштаб 1:1, три стандарта, слои и основная надпись из формы.
 * Упрощённая копия того, что на сервере делает генератор sheetgen. Координаты — миллиметры листа.
 */
import type { Standard } from './types';

export type Layer = 'visible' | 'hidden' | 'center' | 'dims' | 'hatch';
export const LAYERS: { id: Layer; label: string }[] = [
  { id: 'visible', label: 'Видимые линии' },
  { id: 'hidden', label: 'Невидимые линии' },
  { id: 'center', label: 'Осевые' },
  { id: 'dims', label: 'Размеры' },
  { id: 'hatch', label: 'Штриховка' },
];
export type LayerState = Record<Layer, boolean>;
export const ALL_LAYERS_ON: LayerState = {
  visible: true,
  hidden: true,
  center: true,
  dims: true,
  hatch: true,
};

export interface SheetTitle {
  name: string;
  designation: string;
  material: string;
  developer: string;
  organization: string;
  date: Date;
  massKg: number | null;
}

const PART = {
  hubLength: 25,
  diskThickness: 15,
  outerD: 120,
  hubD: 60,
  boreD: 40,
  holeD: 12,
  holeCount: 4,
  pcd: 90,
};

interface StdStyle {
  label: string;
  font: string;
  italic: boolean;
  projection: 'first' | 'third';
  inch: boolean;
  decimalComma: boolean;
  holes: (d: string) => string;
  diam: string;
}

const STD: Record<Standard, StdStyle> = {
  GOST: {
    label: 'ГОСТ',
    font: "osifont, 'IBM Plex Sans', sans-serif",
    italic: true,
    projection: 'first',
    inch: false,
    decimalComma: true,
    holes: (d) => `${PART.holeCount} отв. ${d}`,
    diam: '⌀',
  },
  ISO: {
    label: 'ISO',
    font: "'IBM Plex Sans', Arial, sans-serif",
    italic: false,
    projection: 'first',
    inch: false,
    decimalComma: false,
    holes: (d) => `${PART.holeCount}× ${d}`,
    diam: 'Ø',
  },
  ASME: {
    label: 'ASME',
    font: "'IBM Plex Sans', Arial, sans-serif",
    italic: false,
    projection: 'third',
    inch: true,
    decimalComma: false,
    holes: (d) => `${PART.holeCount}X ${d}`,
    diam: 'Ø',
  },
};

/** Размер в единицах стандарта: мм с запятой для ГОСТ, дюймы без ведущего нуля для ASME. */
export function formatDimension(standard: Standard, mm: number): string {
  const std = STD[standard];
  if (std.inch) {
    const s = (mm / 25.4).toFixed(3);
    return s.startsWith('0') ? s.slice(1) : s;
  }
  const s = String(mm);
  return std.decimalComma ? s.replace('.', ',') : s;
}

export function escapeXml(s: string): string {
  return s
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;');
}

/** Высота шрифта, при которой строка помещается в ячейку штампа. */
export function fitFontSize(text: string, cellWidth: number, maxSize: number): number {
  if (!text) return maxSize;
  const byWidth = cellWidth / (text.length * 0.56);
  return Math.max(1.6, Math.min(maxSize, Math.round(byWidth * 10) / 10));
}

const n = (v: number) => Math.round(v * 100) / 100;
const line = (x1: number, y1: number, x2: number, y2: number, extra = '') =>
  `<line x1="${n(x1)}" y1="${n(y1)}" x2="${n(x2)}" y2="${n(y2)}"${extra}/>`;
const circle = (cx: number, cy: number, r: number, extra = '') =>
  `<circle cx="${n(cx)}" cy="${n(cy)}" r="${n(r)}"${extra}/>`;

interface TextOpts {
  size?: number;
  anchor?: 'start' | 'middle' | 'end';
  rotate?: number;
  weight?: number;
}
function text(x: number, y: number, str: string, opts: TextOpts = {}) {
  const { size = 3.5, anchor = 'middle', rotate = 0, weight } = opts;
  const t = rotate ? ` transform="rotate(${rotate} ${n(x)} ${n(y)})"` : '';
  const w = weight ? ` font-weight="${weight}"` : '';
  return `<text x="${n(x)}" y="${n(y)}" font-size="${size}" text-anchor="${anchor}"${w}${t}>${escapeXml(str)}</text>`;
}

function arrow(x: number, y: number, angleDeg: number) {
  const a = (angleDeg * Math.PI) / 180;
  const bx = x - Math.cos(a) * 2.5;
  const by = y - Math.sin(a) * 2.5;
  const px = -Math.sin(a) * 0.45;
  const py = Math.cos(a) * 0.45;
  return `<polygon points="${n(x)},${n(y)} ${n(bx + px)},${n(by + py)} ${n(bx - px)},${n(by - py)}"/>`;
}

const dimV = (x: number, y1: number, y2: number, label: string) =>
  line(x, y1, x, y2) +
  arrow(x, y1, -90) +
  arrow(x, y2, 90) +
  text(x - 1, (y1 + y2) / 2, label, { rotate: -90 });
const dimH = (y: number, x1: number, x2: number, label: string) =>
  line(x1, y, x2, y) + arrow(x1, y, 180) + arrow(x2, y, 0) + text((x1 + x2) / 2, y - 1, label);

function leader(fx: number, fy: number, kx: number, ky: number, shelfTo: number, label: string) {
  const right = shelfTo > kx;
  const angle = (Math.atan2(fy - ky, fx - kx) * 180) / Math.PI;
  return (
    line(kx, ky, fx, fy) +
    arrow(fx, fy, angle) +
    line(kx, ky, shelfTo, ky) +
    text(right ? kx + 0.8 : kx - 0.8, ky - 1, label, { anchor: right ? 'start' : 'end' })
  );
}

interface ViewParts {
  visible: string;
  hidden: string;
  center: string;
  hatch: string;
  dims: string;
}

function frontView(standard: Standard, x0: number, y0: number): ViewParts {
  const std = STD[standard];
  const a = x0;
  const b = x0 + PART.hubLength;
  const c = b + PART.diskThickness;
  const R = PART.outerD / 2;
  const Rh = PART.hubD / 2;
  const rb = PART.boreD / 2;
  const hy = PART.pcd / 2;
  const rh = PART.holeD / 2;
  const f = (mm: number) => formatDimension(standard, mm);

  const visible = [
    line(a, y0 - Rh, a, y0),
    line(a, y0 - Rh, b, y0 - Rh),
    line(b, y0 - R, b, y0 - Rh),
    line(b, y0 - R, c, y0 - R),
    line(c, y0 - R, c, y0),
    line(b, y0 - hy - rh, c, y0 - hy - rh),
    line(b, y0 - hy + rh, c, y0 - hy + rh),
    line(a, y0 - rb, c, y0 - rb),
    line(a, y0, a, y0 + Rh),
    line(a, y0 + Rh, b, y0 + Rh),
    line(b, y0 + Rh, b, y0 + R),
    line(b, y0 + R, c, y0 + R),
    line(c, y0, c, y0 + R),
  ].join('');
  const hidden = [
    line(a, y0 + rb, c, y0 + rb),
    line(b, y0 + hy - rh, c, y0 + hy - rh),
    line(b, y0 + hy + rh, c, y0 + hy + rh),
  ].join('');
  const center = [
    line(a - 5, y0, c + 5, y0),
    line(b - 3, y0 - hy, c + 3, y0 - hy),
    line(b - 3, y0 + hy, c + 3, y0 + hy),
  ].join('');
  const poly = (pts: [number, number][]) =>
    `<polygon points="${pts.map(([x, y]) => `${n(x)},${n(y)}`).join(' ')}"/>`;
  const hatch =
    poly([
      [a, y0 - Rh],
      [b, y0 - Rh],
      [b, y0 - hy + rh],
      [c, y0 - hy + rh],
      [c, y0 - rb],
      [a, y0 - rb],
    ]) +
    poly([
      [b, y0 - R],
      [c, y0 - R],
      [c, y0 - hy - rh],
      [b, y0 - hy - rh],
    ]);
  const D = std.diam;
  const dims = [
    line(b, y0 - R, a - 30, y0 - R),
    line(b, y0 + R, a - 30, y0 + R),
    line(a, y0 - Rh, a - 20, y0 - Rh),
    line(a, y0 + Rh, a - 20, y0 + Rh),
    line(a, y0 - rb, a - 10, y0 - rb),
    line(a, y0 + rb, a - 10, y0 + rb),
    dimV(a - 28, y0 - R, y0 + R, `${D}${f(PART.outerD)}`),
    dimV(a - 18, y0 - Rh, y0 + Rh, `${D}${f(PART.hubD)}`),
    dimV(a - 8, y0 - rb, y0 + rb, `${D}${f(PART.boreD)}`),
    line(b, y0 + R, b, y0 + R + 12),
    line(c, y0 + R, c, y0 + R + 22),
    line(a, y0 + Rh, a, y0 + R + 22),
    dimH(y0 + R + 10, b, c, f(PART.diskThickness)),
    dimH(y0 + R + 20, a, c, f(PART.hubLength + PART.diskThickness)),
  ].join('');
  return { visible, hidden, center, hatch, dims };
}

function sideView(standard: Standard, cx: number, cy: number): ViewParts {
  const std = STD[standard];
  const R = PART.outerD / 2;
  const hy = PART.pcd / 2;
  const rh = PART.holeD / 2;
  const holes: [number, number][] = [
    [cx + hy, cy],
    [cx - hy, cy],
    [cx, cy - hy],
    [cx, cy + hy],
  ];
  const visible = [
    circle(cx, cy, R),
    circle(cx, cy, PART.hubD / 2),
    circle(cx, cy, PART.boreD / 2),
    ...holes.map(([x, y]) => circle(x, y, rh)),
  ].join('');
  const center = [
    line(cx - R - 5, cy, cx + R + 5, cy),
    line(cx, cy - R - 5, cx, cy + R + 5),
    circle(cx, cy, hy),
    line(cx + hy, cy - rh - 2, cx + hy, cy + rh + 2),
    line(cx - hy, cy - rh - 2, cx - hy, cy + rh + 2),
    line(cx - rh - 2, cy - hy, cx + rh + 2, cy - hy),
    line(cx - rh - 2, cy + hy, cx + rh + 2, cy + hy),
  ].join('');
  const k = Math.SQRT1_2;
  const d = std.diam;
  const dims =
    leader(
      cx + rh * k,
      cy - hy - rh * k,
      cx + 18,
      14,
      cx + 48,
      std.holes(`${d}${formatDimension(standard, PART.holeD)}`),
    ) +
    leader(
      cx - hy * k,
      cy - hy * k,
      cx - 42,
      18,
      cx - 58,
      `${d}${formatDimension(standard, PART.pcd)}`,
    );
  return { visible, hidden: '', center, hatch: '', dims };
}

function projectionSymbol(x: number, y: number, method: 'first' | 'third') {
  const cone = (ox: number) =>
    `<polygon points="${ox},${y - 2} ${ox + 9},${y - 4} ${ox + 9},${y + 4} ${ox},${y + 2}" class="ts-thin"/>` +
    line(ox - 1, y, ox + 10, y, ' class="ts-axis"');
  const rings = (cx: number) =>
    circle(cx, y, 4, ' class="ts-thin"') +
    circle(cx, y, 2, ' class="ts-thin"') +
    line(cx - 5, y, cx + 5, y, ' class="ts-axis"') +
    line(cx, y - 5, cx, y + 5, ' class="ts-axis"');
  return method === 'first' ? cone(x) + rings(x + 16) : rings(x + 4) + cone(x + 11);
}

interface Block {
  thick: string;
  thin: string;
  text: string;
  symbol?: string;
}

const pad = (v: number) => String(v).padStart(2, '0');
const ruDate = (d: Date) =>
  `${pad(d.getDate())}.${pad(d.getMonth() + 1)}.${String(d.getFullYear()).slice(2)}`;
const isoDate = (d: Date) => `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;

function gostBlock(t: SheetTitle): Block {
  const x = 107;
  const y = 150;
  const thick = [
    `<rect x="${x}" y="${y}" width="185" height="55"/>`,
    line(172, y, 172, 205),
    line(114, y, 114, 175),
    line(124, y, 124, 205),
    line(147, y, 147, 205),
    line(162, y, 162, 205),
    line(x, 175, 172, 175),
    line(172, 165, 292, 165),
    line(172, 190, 292, 190),
    line(242, 165, 242, 205),
    line(242, 185, 292, 185),
    line(257, 165, 257, 185),
    line(274, 165, 274, 185),
  ].join('');
  const thin = [
    ...[155, 160, 165, 170, 180, 185, 190, 195, 200].map((yy) => line(x, yy, 172, yy)),
    line(242, 170, 292, 170),
    line(267, 185, 267, 190),
  ].join('');
  const mass = t.massKg == null ? '' : String(t.massKg).replace('.', ',');
  const s = 2.2;
  const txt = [
    text(110.5, 174, 'Изм.', { size: s }),
    text(119, 174, 'Лист', { size: s }),
    text(135.5, 174, '№ докум.', { size: s }),
    text(154.5, 174, 'Подп.', { size: s }),
    text(167, 174, 'Дата', { size: s }),
    text(108, 179, 'Разраб.', { size: s, anchor: 'start' }),
    text(125, 179, t.developer, { size: fitFontSize(t.developer, 21, s), anchor: 'start' }),
    text(167, 179, ruDate(t.date), { size: 1.9 }),
    text(108, 184, 'Пров.', { size: s, anchor: 'start' }),
    text(108, 189, 'Т.контр.', { size: s, anchor: 'start' }),
    text(108, 199, 'Н.контр.', { size: s, anchor: 'start' }),
    text(108, 204, 'Утв.', { size: s, anchor: 'start' }),
    text(232, 160, t.designation, { size: fitFontSize(t.designation, 114, 6) }),
    text(207, 180, t.name, { size: fitFontSize(t.name, 66, 6) }),
    text(249.5, 169, 'Лит.', { size: s }),
    text(265.5, 169, 'Масса', { size: s }),
    text(283, 169, 'Масштаб', { size: s }),
    text(249.5, 179.5, 'У', { size: 3.5 }),
    text(265.5, 179.5, mass, { size: 3.5 }),
    text(283, 179.5, '1:1', { size: 3.5 }),
    text(254.5, 189, 'Лист 1', { size: s }),
    text(279.5, 189, 'Листов 1', { size: s }),
    text(207, 199.5, t.material, { size: fitFontSize(t.material, 66, 3.5) }),
    text(267, 199.5, t.organization, { size: fitFontSize(t.organization, 47, 3.5) }),
  ].join('');
  return { thick, thin, text: txt };
}

function isoBlock(t: SheetTitle): Block {
  const x = 112;
  const y = 176;
  const thick = [
    `<rect x="${x}" y="${y}" width="180" height="29"/>`,
    line(x, 185, 292, 185),
    line(157, y, 157, 205),
    line(202, y, 202, 185),
    line(247, 185, 247, 205),
  ].join('');
  const thin = [line(247, 195, 292, 195), line(262, 195, 262, 205), line(277, 195, 277, 205)].join(
    '',
  );
  const lbl = (xx: number, yy: number, s: string) =>
    text(xx, yy, s, { size: 1.8, anchor: 'start' });
  const txt = [
    lbl(113, 178.5, 'Created by'),
    text(113, 183.3, t.developer || '—', {
      size: fitFontSize(t.developer, 42, 2.8),
      anchor: 'start',
    }),
    lbl(158, 178.5, 'Approved by'),
    text(158, 183.3, '—', { size: 2.8, anchor: 'start' }),
    lbl(203, 178.5, 'Document type'),
    text(203, 183.3, `Detail drawing, ${isoDate(t.date)}`, { size: 2.6, anchor: 'start' }),
    text(113, 191, t.organization, {
      size: fitFontSize(t.organization, 42, 3.2),
      anchor: 'start',
      weight: 600,
    }),
    lbl(158, 187.5, 'Title'),
    text(202, 197.5, t.name, { size: fitFontSize(t.name, 86, 5.5) }),
    lbl(248, 187.5, 'Drawing no.'),
    text(248, 193, t.designation, { size: fitFontSize(t.designation, 42, 3.2), anchor: 'start' }),
    lbl(248, 197.5, 'Rev.'),
    text(254.5, 203.5, 'A', { size: 3 }),
    lbl(263, 197.5, 'Scale'),
    text(269.5, 203.5, '1:1', { size: 3 }),
    lbl(278, 197.5, 'Size'),
    text(284.5, 203.5, 'A4', { size: 3 }),
  ].join('');
  return { thick, thin, text: txt, symbol: projectionSymbol(118, 199, 'first') };
}

function asmeBlock(t: SheetTitle): Block {
  const x = 122;
  const y = 173;
  const thick = [
    `<rect x="${x}" y="${y}" width="170" height="32"/>`,
    line(182, y, 182, 205),
    line(182, 183, 292, 183),
    line(182, 193, 292, 193),
    line(182, 200, 292, 200),
    line(197, 193, 197, 200),
    line(272, 193, 272, 200),
    line(222, 200, 222, 205),
    line(262, 200, 262, 205),
  ].join('');
  const lbl = (xx: number, yy: number, s: string) =>
    text(xx, yy, s, { size: 1.7, anchor: 'start' });
  const lb = t.massKg == null ? '—' : `${(t.massKg * 2.20462).toFixed(2)} lb`;
  const org = t.organization.toUpperCase();
  const name = t.name.toUpperCase();
  const txt = [
    text(124, 177, 'UNLESS OTHERWISE SPECIFIED:', { size: 1.9, anchor: 'start' }),
    text(124, 180, 'DIMENSIONS ARE IN INCHES', { size: 1.9, anchor: 'start' }),
    text(124, 183, 'TOLERANCES: .XX ±.01  .XXX ±.005', { size: 1.9, anchor: 'start' }),
    text(124, 187, `DRAWN: ${t.developer || '—'}  ${isoDate(t.date)}`, {
      size: 1.9,
      anchor: 'start',
    }),
    text(152, 203.5, 'THIRD ANGLE PROJECTION', { size: 1.7 }),
    text(237, 180, org, { size: fitFontSize(org, 104, 4), weight: 600 }),
    lbl(183.5, 186, 'TITLE:'),
    text(237, 190.5, name, { size: fitFontSize(name, 96, 4.5) }),
    lbl(183, 195.5, 'SIZE'),
    text(189.5, 199.2, 'A4', { size: 2.6 }),
    lbl(198, 195.5, 'DWG. NO.'),
    text(234.5, 199.2, t.designation, { size: fitFontSize(t.designation, 70, 2.6) }),
    lbl(273, 195.5, 'REV'),
    text(282, 199.2, 'A', { size: 2.6 }),
    text(202, 203.8, 'SCALE 1:1', { size: 2 }),
    text(242, 203.8, `WEIGHT ${lb}`, { size: 2 }),
    text(277, 203.8, 'SHEET 1 OF 1', { size: 2 }),
  ].join('');
  return { thick, thin: '', text: txt, symbol: projectionSymbol(140, 192, 'third') };
}

const LAYOUT = { first: { frontX: 62, sideX: 200 }, third: { frontX: 195, sideX: 90 } };

export interface BuildOptions {
  layers?: LayerState;
  /** Для скачивания: выключенные слои вырезаются из файла. */
  forExport?: boolean;
}

export function buildFlangeSheet(
  standard: Standard,
  title: SheetTitle,
  opts: BuildOptions = {},
): string {
  const std = STD[standard];
  const layers = opts.layers ?? ALL_LAYERS_ON;
  const lay = LAYOUT[std.projection];
  const fv = frontView(standard, lay.frontX, 80);
  const sv = sideView(standard, lay.sideX, 80);
  const block =
    standard === 'GOST'
      ? gostBlock(title)
      : standard === 'ISO'
        ? isoBlock(title)
        : asmeBlock(title);

  const group = (name: Layer, content: string) => {
    if (opts.forExport && !layers[name]) return '';
    return `<g class="l-${name}" data-layer="${name}">${content}</g>`;
  };

  const style = `
    .frame, .tb-thick { fill: none; stroke: #1b1d20; stroke-width: 0.6; }
    .tb-thin { fill: none; stroke: #1b1d20; stroke-width: 0.25; }
    .l-visible { fill: none; stroke: #1b1d20; stroke-width: 0.6; stroke-linecap: round; }
    .l-hidden { fill: none; stroke: #1b1d20; stroke-width: 0.3; stroke-dasharray: 3 1.5; }
    .l-center { fill: none; stroke: #1b1d20; stroke-width: 0.25; stroke-dasharray: 9 1.5 1 1.5; }
    .l-dims line { stroke: #1b1d20; stroke-width: 0.25; }
    .l-dims polygon { fill: #1b1d20; stroke: none; }
    .l-hatch polygon { fill: url(#hatch); stroke: none; }
    .ts-thin { fill: none; stroke: #1b1d20; stroke-width: 0.3; }
    .ts-axis { stroke: #1b1d20; stroke-width: 0.2; stroke-dasharray: 3 0.8 0.6 0.8; }
    text { fill: #1b1d20; }`;

  const italic = std.italic ? ' font-style="italic"' : '';
  const label = escapeXml(title.name || 'Фланец');

  return `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 297 210" width="297mm" height="210mm" role="img" aria-label="Чертёж: ${label}, ${std.label}, A4, 1:1">
<defs>
  <pattern id="hatch" patternUnits="userSpaceOnUse" width="2" height="2" patternTransform="rotate(45)">
    <line x1="0" y1="0" x2="0" y2="2" stroke="#1b1d20" stroke-width="0.2"/>
  </pattern>
  <style>${style}</style>
</defs>
<rect width="297" height="210" fill="#ffffff"/>
<rect x="0.5" y="0.5" width="296" height="209" class="tb-thin"/>
<rect x="20" y="5" width="272" height="200" class="frame"/>
<g font-family="${std.font}"${italic}>
${group('hatch', fv.hatch)}
${group('hidden', fv.hidden)}
${group('center', fv.center + sv.center)}
${group('visible', fv.visible + sv.visible)}
${group('dims', fv.dims + sv.dims)}
<g class="tb-thick">${block.thick}</g>
<g class="tb-thin">${block.thin}</g>
${block.symbol ?? ''}
<g class="tb-text">${block.text}</g>
</g>
</svg>`;
}
