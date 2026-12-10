import { useState } from 'react';
import { LAYERS, type Layer, type LayerState } from '../domain/sheetSvg';
import { Button } from './ui/Button';
import styles from './SheetViewer.module.css';

const ZOOMS = [1, 1.5, 2, 3];

interface SheetViewerProps {
  label: string;
  /** Растровый лист: превью и полный размер. */
  raster?: { preview: string; full: string; portrait: boolean };
  /** Векторный лист (SVG-разметка, собранная в приложении). */
  svg?: string;
  layers?: LayerState;
  onLayersChange?: (layers: LayerState) => void;
}

/** Просмотр листа: масштаб «по ширине» и крупнее, у векторного листа — слои. */
export function SheetViewer({ label, raster, svg, layers, onLayersChange }: SheetViewerProps) {
  const [zoomIndex, setZoomIndex] = useState(0);
  const zoom = ZOOMS[zoomIndex];
  const hidden = layers ? (Object.keys(layers) as Layer[]).filter((l) => !layers[l]) : [];

  return (
    <div className={styles.viewer}>
      <div className={styles.toolbar}>
        <div className={styles.zoom} role="group" aria-label="Масштаб просмотра">
          <Button
            variant="secondary"
            size="sm"
            onClick={() => setZoomIndex((i) => Math.max(0, i - 1))}
            disabled={zoomIndex === 0}
            aria-label="Уменьшить"
          >
            −
          </Button>
          <span className={styles.zoomValue} aria-live="polite">
            {zoom === 1 ? 'По ширине' : `×${zoom}`}
          </span>
          <Button
            variant="secondary"
            size="sm"
            onClick={() => setZoomIndex((i) => Math.min(ZOOMS.length - 1, i + 1))}
            disabled={zoomIndex === ZOOMS.length - 1}
            aria-label="Увеличить"
          >
            +
          </Button>
        </div>
        {layers && onLayersChange && (
          <fieldset className={styles.layers}>
            <legend className="visually-hidden">Слои листа</legend>
            {LAYERS.map((l) => (
              <label key={l.id} className={styles.layer}>
                <input
                  type="checkbox"
                  checked={layers[l.id]}
                  onChange={(e) => onLayersChange({ ...layers, [l.id]: e.target.checked })}
                />
                {l.label}
              </label>
            ))}
          </fieldset>
        )}
      </div>
      <div
        className={styles.canvas}
        tabIndex={0}
        role="region"
        aria-label={`${label}. Прокрутите, чтобы осмотреть лист`}
      >
        <div className={styles.sheet} style={{ width: `${zoom * (raster?.portrait ? 62 : 100)}%` }}>
          {raster && (
            <img
              src={zoom > 1 ? raster.full : raster.preview}
              alt={label}
              className={styles.img}
              crossOrigin={
                (zoom > 1 ? raster.full : raster.preview).startsWith('http')
                  ? 'use-credentials'
                  : undefined
              }
            />
          )}
          {svg && (
            <div
              className={`${styles.svg} ${hidden.map((l) => `hide-${l}`).join(' ')}`}
              // SVG собирается в приложении из чисел и экранированных строк формы
              dangerouslySetInnerHTML={{ __html: svg }}
            />
          )}
        </div>
      </div>
    </div>
  );
}
