import { useState } from 'react';
import { formatMass, formatSeconds } from '../domain/format';
import { OUTPUTS, ORIENTATION_LABEL, STANDARD_LABEL } from '../domain/reference';
import {
  downloadBlob,
  imageToPng,
  rasterSheetFor,
  safeFileName,
  svgDataUrl,
  vectorSheetFor,
} from '../domain/render';
import type { LayerState } from '../domain/sheetSvg';
import type { Drawing, GenerationJob, OutputFormat } from '../domain/types';
import { Button } from './ui/Button';
import styles from './ResultPanel.module.css';

interface ResultPanelProps {
  drawing: Drawing;
  job: GenerationJob;
  layers: LayerState;
}

type Availability = { ok: true } | { ok: false; reason: string };

function availability(format: OutputFormat, kind: 'raster' | 'vector'): Availability {
  if (format === 'pdf') return { ok: false, reason: 'PDF собирает сервер — появится на этапе 4.' };
  if (format === 'svg' && kind === 'raster') {
    return { ok: false, reason: 'Для листов из архива есть только растровое изображение.' };
  }
  return { ok: true };
}

export function ResultPanel({ drawing, job, layers }: ResultPanelProps) {
  const [busy, setBusy] = useState<OutputFormat | null>(null);
  const [message, setMessage] = useState('');
  const result = job.result;
  if (!result) return null;

  const base = safeFileName(
    `${drawing.params.titleBlock.designation || drawing.params.titleBlock.name}_${job.params.standard}`,
  );

  const download = async (format: OutputFormat) => {
    setBusy(format);
    setMessage('');
    try {
      if (format === 'svg') {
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
    ['Построение', formatSeconds(result.totalSeconds)],
  ];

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

      <div className={styles.downloads}>
        <h2 className="section-title">Скачать</h2>
        {requested.map((o) => {
          const a = availability(o.id, result.kind);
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
