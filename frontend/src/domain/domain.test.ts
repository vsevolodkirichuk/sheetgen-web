import { describe, expect, it } from 'vitest';
import { formatBytes, hashString, plural } from './format';
import { deriveJobProgress, TOTAL_MS } from './job';
import { FLANGE_VOLUME_CM3, generateSheet, massKg, pickSample } from './mockGenerator';
import { DEFAULT_PARAMS } from './reference';
import { buildFlangeSheet, escapeXml, fitFontSize, formatDimension } from './sheetSvg';
import type { Part } from './types';

const upload = (filename: string): Part => ({
  id: 'p',
  source: 'upload',
  filename,
  sizeBytes: 2048,
  createdAt: '2026-11-26T10:00:00Z',
});

describe('deriveJobProgress', () => {
  it('идёт по этапам: очередь, построение, готово', () => {
    expect(deriveJobProgress(0)).toMatchObject({ status: 'queued', stage: 'queued' });
    expect(deriveJobProgress(1000)).toMatchObject({ status: 'running', stage: 'views' });
    expect(deriveJobProgress(3000)).toMatchObject({ status: 'running', stage: 'dimensions' });
    expect(deriveJobProgress(TOTAL_MS + 1)).toEqual({ status: 'ok', stage: 'render', progress: 1 });
  });

  it('падающая деталь завершается ошибкой на этапе размеров', () => {
    expect(deriveJobProgress(TOTAL_MS, true)).toMatchObject({
      status: 'error',
      stage: 'dimensions',
    });
    expect(deriveJobProgress(1000, true).status).toBe('running');
  });

  it('учитывает ускорение таймлайна', () => {
    expect(deriveJobProgress(TOTAL_MS / 10 + 1, false, 10).status).toBe('ok');
  });
});

describe('mockGenerator', () => {
  it('для своей модели детерминированно берёт пример нужного стандарта', () => {
    const params = { ...DEFAULT_PARAMS, standard: 'ASME' as const };
    const a = pickSample(upload('shaft.step'), params);
    expect(a.standards).toContain('ASME');
    expect(pickSample(upload('shaft.step'), params).id).toBe(a.id);
    expect(a.failure).toBeUndefined();
  });

  it('считает массу фланца по плотности материала', () => {
    expect(massKg(FLANGE_VOLUME_CM3, 7.85)).toBe(1.44);
    expect(massKg(FLANGE_VOLUME_CM3, 2.64)).toBe(0.48);
  });

  it('пишет пояснение, если формат листа не совпал с выбранным', () => {
    const part: Part = { ...upload('x.step'), source: 'sample', sampleId: 's3_r904_0_67' };
    const out = generateSheet(part, { ...DEFAULT_PARAMS, sheet: 'A4' });
    expect(out.ok).toBe(true);
    if (out.ok)
      expect(out.result.notes.join(' ')).toMatch(
        /На A4 виды с размерами не помещаются — лист построен на A2/,
      );
  });

  it('возвращает ошибку генератора для детали, на которой он падает', () => {
    const part: Part = { ...upload('x.step'), source: 'sample', sampleId: 's2_r904_2_159' };
    const out = generateSheet(part, DEFAULT_PARAMS);
    expect(out.ok).toBe(false);
  });
});

describe('sheetSvg', () => {
  it('пишет размеры в единицах стандарта', () => {
    expect(formatDimension('GOST', 12.5)).toBe('12,5');
    expect(formatDimension('ISO', 12.5)).toBe('12.5');
    expect(formatDimension('ASME', 12)).toBe('.472');
    expect(formatDimension('ASME', 120)).toBe('4.724');
  });

  it('экранирует текст из формы и уменьшает шрифт длинных строк', () => {
    expect(escapeXml('<a & "b">')).toBe('&lt;a &amp; &quot;b&quot;&gt;');
    expect(fitFontSize('Ф'.repeat(40), 66, 6)).toBeLessThan(6);
    expect(fitFontSize('Вал', 66, 6)).toBe(6);
  });

  it('вставляет основную надпись и вырезает выключенные слои при экспорте', () => {
    const title = {
      name: 'Вал <1>',
      designation: 'SGW',
      material: 'Сталь 45',
      developer: 'Иванов',
      organization: 'МФТИ',
      date: new Date(2026, 10, 26),
      massKg: 1.44,
    };
    const svg = buildFlangeSheet('GOST', title, {
      layers: { visible: true, hidden: true, center: true, dims: false, hatch: true },
      forExport: true,
    });
    expect(svg).toContain('Вал &lt;1&gt;');
    expect(svg).toContain('26.11.26');
    expect(svg).not.toContain('data-layer="dims"');
    expect(svg).toContain('data-layer="visible"');
  });
});

describe('format', () => {
  it('склоняет числительные', () => {
    expect(plural(1, ['чертёж', 'чертежа', 'чертежей'])).toBe('1 чертёж');
    expect(plural(3, ['чертёж', 'чертежа', 'чертежей'])).toBe('3 чертежа');
    expect(plural(11, ['чертёж', 'чертежа', 'чертежей'])).toBe('11 чертежей');
    expect(plural(22, ['чертёж', 'чертежа', 'чертежей'])).toBe('22 чертежа');
  });

  it('пишет размер файла по-русски', () => {
    expect(formatBytes(500)).toBe('500 Б');
    expect(formatBytes(1536 * 1024)).toBe('1,5 МБ');
  });

  it('хеш стабилен', () => {
    expect(hashString('flange.step')).toBe(hashString('flange.step'));
    expect(hashString('a')).not.toBe(hashString('b'));
  });
});
