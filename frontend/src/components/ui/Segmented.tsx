import { useId } from 'react';
import styles from './Segmented.module.css';

export interface SegmentOption<T extends string> {
  value: T;
  label: string;
  disabled?: boolean;
}

interface SegmentedProps<T extends string> {
  legend: string;
  name: string;
  value: T;
  options: SegmentOption<T>[];
  onChange: (value: T) => void;
  hint?: string;
  error?: string;
  /** Скрыть легенду визуально (остаётся для экранных дикторов). */
  hideLegend?: boolean;
}

/** Переключатель из радиокнопок: стрелки клавиатуры работают как у обычной группы radio. */
export function Segmented<T extends string>({
  legend,
  name,
  value,
  options,
  onChange,
  hint,
  error,
  hideLegend,
}: SegmentedProps<T>) {
  const id = useId();
  const described = error ? `${id}-error` : hint ? `${id}-hint` : undefined;
  return (
    <fieldset className={styles.fieldset} aria-describedby={described}>
      <legend className={hideLegend ? 'visually-hidden' : styles.legend}>{legend}</legend>
      <div className={`${styles.group} ${error ? styles.invalid : ''}`}>
        {options.map((o) => {
          const optionId = `${id}-${o.value}`;
          return (
            <span key={o.value} className={styles.item}>
              <input
                type="radio"
                id={optionId}
                name={name}
                value={o.value}
                checked={value === o.value}
                disabled={o.disabled}
                onChange={() => onChange(o.value)}
                className={styles.input}
              />
              <label htmlFor={optionId} className={styles.option}>
                {o.label}
              </label>
            </span>
          );
        })}
      </div>
      {hint && !error && (
        <p id={`${id}-hint`} className={styles.hint}>
          {hint}
        </p>
      )}
      {error && (
        <p id={`${id}-error`} className={styles.error}>
          {error}
        </p>
      )}
    </fieldset>
  );
}
