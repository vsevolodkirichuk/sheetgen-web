import { useId, useState, type DragEvent } from 'react';
import { formatBytes } from '../domain/format';
import { MODEL_EXTENSIONS } from '../domain/validation';
import styles from './FileDrop.module.css';

interface FileDropProps {
  file: File | null;
  onChange: (file: File | null) => void;
  error?: string;
}

/** Выбор модели: перетаскивание или обычный выбор файла. Проверка — в validateModelFile. */
export function FileDrop({ file, onChange, error }: FileDropProps) {
  const id = useId();
  const [over, setOver] = useState(false);

  const onDrop = (e: DragEvent<HTMLDivElement>) => {
    e.preventDefault();
    setOver(false);
    const dropped = e.dataTransfer.files?.[0];
    if (dropped) onChange(dropped);
  };

  return (
    <div className={styles.wrap}>
      <div
        className={`${styles.zone} ${over ? styles.over : ''} ${error ? styles.invalid : ''}`}
        onDragEnter={(e) => {
          e.preventDefault();
          setOver(true);
        }}
        onDragOver={(e) => e.preventDefault()}
        onDragLeave={() => setOver(false)}
        onDrop={onDrop}
      >
        <svg className={styles.icon} viewBox="0 0 40 40" aria-hidden="true">
          <path d="M20 27V9M12 16l8-8 8 8M8 30v4h24v-4" />
        </svg>
        <p className={styles.title}>Перетащите модель сюда</p>
        <input
          id={id}
          type="file"
          className={styles.input}
          accept={MODEL_EXTENSIONS.map((e) => `.${e}`).join(',')}
          aria-describedby={`${id}-hint${error ? ` ${id}-error` : ''}`}
          aria-invalid={error ? true : undefined}
          onChange={(e) => onChange(e.target.files?.[0] ?? null)}
        />
        <label htmlFor={id} className={styles.button}>
          Выбрать файл
        </label>
        <p id={`${id}-hint`} className={styles.hint}>
          STEP или IGES с одной деталью: .step, .stp, .iges, .igs — до 30 МБ
        </p>
      </div>
      {file && (
        <p className={styles.file}>
          <span className={styles.fileName}>{file.name}</span>
          <span className={styles.fileSize}>{formatBytes(file.size)}</span>
          <button type="button" className={styles.remove} onClick={() => onChange(null)}>
            Убрать
          </button>
        </p>
      )}
      {error && (
        <p id={`${id}-error`} className={styles.error}>
          {error}
        </p>
      )}
    </div>
  );
}
