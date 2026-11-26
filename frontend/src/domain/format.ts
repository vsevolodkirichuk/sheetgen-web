import type { JobStatus } from './types';

const ru = new Intl.NumberFormat('ru-RU', { maximumFractionDigits: 2 });

export function formatBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes} Б`;
  if (bytes < 1024 * 1024) return `${ru.format(Math.round(bytes / 1024))} КБ`;
  return `${ru.format(Math.round((bytes / (1024 * 1024)) * 10) / 10)} МБ`;
}

export function formatSeconds(s: number): string {
  return `${ru.format(Math.round(s * 10) / 10)} с`;
}

export function formatMass(kg: number | null): string {
  if (kg == null) return '—';
  return `${ru.format(Math.round(kg * 100) / 100)} кг`;
}

export function formatDate(iso: string, now: Date = new Date()): string {
  const d = new Date(iso);
  const sameDay = d.toDateString() === now.toDateString();
  const time = d.toLocaleTimeString('ru-RU', { hour: '2-digit', minute: '2-digit' });
  if (sameDay) return `сегодня, ${time}`;
  const yesterday = new Date(now);
  yesterday.setDate(now.getDate() - 1);
  if (d.toDateString() === yesterday.toDateString()) return `вчера, ${time}`;
  return d.toLocaleDateString('ru-RU', { day: 'numeric', month: 'short', year: 'numeric' });
}

/** Склонение: plural(3, ['размер', 'размера', 'размеров']) → «3 размера». */
export function plural(n: number, forms: [string, string, string]): string {
  const m10 = n % 10;
  const m100 = n % 100;
  const form =
    m10 === 1 && m100 !== 11
      ? forms[0]
      : m10 >= 2 && m10 <= 4 && (m100 < 12 || m100 > 14)
        ? forms[1]
        : forms[2];
  return `${n} ${form}`;
}

export const STATUS_LABEL: Record<JobStatus, string> = {
  queued: 'В очереди',
  running: 'Строится',
  ok: 'Готово',
  error: 'Ошибка',
};

/** Короткий детерминированный хеш строки (FNV-1a) — для выбора примера по имени файла. */
export function hashString(s: string): number {
  let h = 0x811c9dc5;
  for (let i = 0; i < s.length; i += 1) {
    h ^= s.charCodeAt(i);
    h = Math.imul(h, 0x01000193);
  }
  return h >>> 0;
}
