import { useMemo } from 'react';
import { api } from '../api';
import { rasterSheetFor, svgDataUrl, vectorSheetFor } from '../domain/render';
import { sampleIso } from '../domain/samples';
import type { Drawing } from '../domain/types';
import { latestJob } from '../domain/types';
import styles from './SheetThumb.module.css';

/** Миниатюра для карточки: готовый лист, а пока его нет — снимок детали. */
export function SheetThumb({ drawing }: { drawing: Drawing }) {
  const job = latestJob(drawing);
  const src = useMemo(() => {
    if (job?.status === 'ok' && job.result) {
      if (job.result.kind === 'generated') {
        return api.fileUrl(drawing.id, 'preview.png', job.id);
      }
      return job.result.kind === 'vector'
        ? svgDataUrl(vectorSheetFor(job))
        : rasterSheetFor(job, 'thumb');
    }
    return null;
  }, [drawing.id, job]);

  if (src) {
    const crossOrigin = src.startsWith('http') ? 'use-credentials' : undefined;
    return (
      <div className={styles.thumb}>
        <img src={src} alt="" loading="lazy" crossOrigin={crossOrigin} />
      </div>
    );
  }

  const sampleId = drawing.part.sampleId;
  return (
    <div className={`${styles.thumb} ${styles.pending}`}>
      {sampleId && sampleId !== 'flange-demo' ? (
        <img src={sampleIso(sampleId)} alt="" loading="lazy" className={styles.iso} />
      ) : (
        <svg viewBox="0 0 64 44" className={styles.placeholder} aria-hidden="true">
          <rect x="1" y="1" width="62" height="42" />
          <rect x="6" y="4" width="54" height="36" />
        </svg>
      )}
    </div>
  );
}
