import { useState } from 'react';
import { api } from '../api';
import type { SheetFileName } from '../api/types';
import { formatMass, formatSeconds } from '../domain/format';
import { ORIENTATION_LABEL, OUTPUTS, STANDARD_LABEL } from '../domain/reference';
import {
  downloadBlob,
  imageToPng,
  rasterSheetFor,
  safeFileName,
  svgDataUrl,
  vectorSheetFor,
} from '../domain/render';
import type { LayerState } from '../domain/sheetSvg';
import type { Drawing, GenerationJob, LayersSummary, OutputFormat, SheetResult } from '../domain/types';
import { Button } from './ui/Button';
import styles from './ResultPanel.module.css';

interface ResultPanelProps {
  drawing: Drawing;
  job: GenerationJob;
  layers: LayerState;
  layersSummary?: LayersSummary | null;
}

type Availability = { ok: true } | { ok: false; reason: string };

function availability(format: OutputFormat, result: SheetResult): Availability {
  if (result.kind === 'generated') {
    const allowed = result.availableFormats ?? ['png'];
    if (allowed.includes(format)) return { ok: true };
    return { ok: false, reason: `Формат ${format.toUpperCase()} не был запрошен при построении.` };
  }
  if (format === 'pdf') {
    if (result.availableFormats?.includes('pdf')) return { ok: true };
    return { ok: false, reason: 'Для архивного растрового примера PDF не сохранён.' };
  }
  if (format === 'svg' && result.kind === 'raster') {
    return { ok: false, reason: 'Для листов из архива есть только растровое изображение.' };
  }
  return { ok: true };
}

export function ResultPanel({ drawing, job, layers, layersSummary }: ResultPanelProps) {
  const [busy, setBusy] = useState<OutputFormat | null>(null);
  const [message, setMessage] = useState('');
  const result = job.result;
  if (!result) return null;

  const base = safeFileName(
    `${drawing.params.titleBlock.designation || drawing.params.titleBlock.name}_${job.params.standard}`,
  );

  const downloadFromServer = async (name: SheetFileName, targetName: string) => {
    const res = await fetch(api.fileUrl(drawing.id, name, job.id, true), {
      credentials: 'include',
    });
    if (!res.ok) throw new Error(`Сервер вернул HTTP ${res.status} при скачивании.`);
    downloadBlob(await res.blob(), targetName);
  };

  const download = async (format: OutputFormat) => {
    setBusy(format);
    setMessage('');
    try {
      if (result.kind === 'generated') {
        await downloadFromServer(`sheet.${format}`, `${base}.${format}`);
      } else if (format === 'pdf') {
        await downloadFromServer('sheet.pdf', `${base}.pdf`);
      } else if (format === 'svg') {
        const svg = vectorSheetFor(job, layers, true);
        downloadBlob(
          new Blob([`<?xml version="1.0" encoding="UTF-8"?>\n${svg}`], { type: 'image/svg+xml' }),
          `${base}.svg`,
        );
      } else {
        const src =
          result.kind === 'vector'
            ? svgDataUrl(vectorSheetFor(job, layers, true))
            : rasterSheetFor(job, 'full');
        downloadBlob(
          await imageToPng(src, result.kind === 'vector' ? 3508 : undefined),
          `${base}.png`,
        );
      }
      setMessage(`Файл ${base}.${format} сохранён.`);
    } catch (e) {
      setMessage(e instanceof Error ? e.message : 'Не получилось сохранить файл.');
    } finally {
      setBusy(null);
    }
  };

  const facts: [string, string][] = [
    ['Стандарт', STANDARD_LABEL[job.params.standard]],
    ['Формат', result.sheet],
    ['Ориентация', ORIENTATION_LABEL[result.orientation]],
    ['Масштаб', result.scale],
    ['Видов', String(result.views)],
    ['Размеров', String(result.dimensions)],
    ['Масса', formatMass(result.massKg)],
    ['Построение', result.cached ? 'из кэша' : formatSeconds(result.totalSeconds)],
  ];
  if (result.poly) facts.push(['HLR', 'полигональный']);
  if (layersSummary) facts.push(['Примитивов', String(layersSummary.totalPrimitives)]);

  const requested = OUTPUTS.filter((o) => job.params.outputs.includes(o.id));

  return (
    <aside className={styles.panel} aria-label="Результат построения">
      <dl className={styles.facts}>
        {facts.map(([k, v]) => (
          <div key={k}>
            <dt>{k}</dt>
            <dd>{v}</dd>
          </div>
        ))}
      </dl>

      {result.notes.length > 0 && (
        <ul className={styles.notes}>
          {result.notes.map((n) => (
            <li key={n}>{n}</li>
          ))}
        </ul>
      )}

      {layersSummary && (
        <p className={styles.why}>
          Слои листа: видимых {layersSummary.layers.visible}, скрытых {layersSummary.layers.hidden},
          осевых {layersSummary.layers.center}, размеров {layersSummary.layers.dims}, штриховки{' '}
          {layersSummary.layers.hatch}.
        </p>
      )}

      <div className={styles.downloads}>
        <h2 className="section-title">Скачать</h2>
        {requested.map((o) => {
          const a = availability(o.id, result);
          return (
            <div key={o.id} className={styles.download}>
              <Button
                variant={o.id === requested[0]?.id ? 'primary' : 'secondary'}
                block
                disabled={!a.ok}
                loading={busy === o.id}
                onClick={() => download(o.id)}
                aria-describedby={!a.ok ? `why-${o.id}` : undefined}
              >
                {o.label}
              </Button>
              {!a.ok && (
                <p id={`why-${o.id}`} className={styles.why}>
                  {a.reason}
                </p>
              )}
            </div>
          );
        })}
        <p className={styles.message} role="status" aria-live="polite">
          {message}
        </p>
      </div>
    </aside>
  );
}
