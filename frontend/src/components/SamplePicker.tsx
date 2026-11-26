import { useEffect } from 'react';
import { useAppDispatch, useAppSelector } from '../app/hooks';
import { plural } from '../domain/format';
import { STANDARD_LABEL } from '../domain/reference';
import { sampleIso, type SamplePart } from '../domain/samples';
import { fetchSamples } from '../features/catalog/catalogSlice';
import { ErrorState, Skeleton } from './ui/States';
import styles from './SamplePicker.module.css';

interface SamplePickerProps {
  value: string | null;
  onChange: (sample: SamplePart) => void;
  error?: string;
}

function FlangeIcon() {
  return (
    <svg viewBox="0 0 120 90" className={styles.flange} aria-hidden="true">
      <circle cx="60" cy="45" r="38" />
      <circle cx="60" cy="45" r="19" />
      <circle cx="60" cy="45" r="12.5" />
      {[
        [88, 45],
        [32, 45],
        [60, 17],
        [60, 73],
      ].map(([x, y]) => (
        <circle key={`${x}-${y}`} cx={x} cy={y} r="4" />
      ))}
    </svg>
  );
}

export function SamplePicker({ value, onChange, error }: SamplePickerProps) {
  const dispatch = useAppDispatch();
  const { items, status, error: loadError } = useAppSelector((s) => s.catalog);

  useEffect(() => {
    dispatch(fetchSamples());
  }, [dispatch]);

  if (status === 'failed' && loadError) {
    return (
      <ErrorState
        title="Примеры не загрузились"
        message={loadError.message}
        onRetry={() => dispatch(fetchSamples())}
      />
    );
  }

  if (status !== 'succeeded') {
    return (
      <div className={styles.grid} aria-busy="true" aria-label="Загрузка примеров">
        {Array.from({ length: 4 }, (_, i) => (
          <Skeleton key={i} height={170} />
        ))}
      </div>
    );
  }

  return (
    <fieldset className={styles.fieldset} aria-describedby={error ? 'sample-error' : undefined}>
      <legend className="visually-hidden">Деталь из примеров</legend>
      <div className={styles.grid}>
        {items.map((s) => {
          const id = `sample-${s.id}`;
          return (
            <div key={s.id} className={styles.item}>
              <input
                type="radio"
                id={id}
                name="sample"
                value={s.id}
                checked={value === s.id}
                onChange={() => onChange(s)}
                className={styles.input}
              />
              <label htmlFor={id} className={styles.card}>
                <span className={styles.image}>
                  {s.kind === 'vector' ? (
                    <FlangeIcon />
                  ) : (
                    <img src={sampleIso(s.id)} alt="" loading="lazy" />
                  )}
                </span>
                <span className={styles.name}>{s.name}</span>
                <span className={styles.meta}>
                  {s.standards.map((st) => STANDARD_LABEL[st]).join(', ')} ·{' '}
                  {plural(s.faces, ['грань', 'грани', 'граней'])}
                </span>
                {s.kind === 'vector' && (
                  <span className={styles.tag}>любой стандарт, свой штамп</span>
                )}
                {s.failure && (
                  <span className={`${styles.tag} ${styles.tagWarn}`}>генератор падает</span>
                )}
              </label>
            </div>
          );
        })}
      </div>
      {error && (
        <p id="sample-error" className={styles.error}>
          {error}
        </p>
      )}
    </fieldset>
  );
}
