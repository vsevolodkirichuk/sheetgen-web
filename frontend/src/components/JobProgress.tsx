import { STAGE_TIMELINE } from '../domain/job';
import type { GenerationJob } from '../domain/types';
import styles from './JobProgress.module.css';

/** Этапы построения листа: пройденные, текущий и оставшиеся. */
export function JobProgress({ job }: { job: GenerationJob }) {
  const current = STAGE_TIMELINE.findIndex((s) => s.stage === job.stage);
  return (
    <div className={styles.box}>
      <p className={styles.title} role="status" aria-live="polite">
        {job.status === 'queued'
          ? 'Чертёж в очереди'
          : `Строится: ${STAGE_TIMELINE[current]?.label.toLowerCase()}`}
      </p>
      <ol className={styles.steps}>
        {STAGE_TIMELINE.map((s, i) => {
          const state = i < current ? 'done' : i === current ? 'current' : 'next';
          return (
            <li
              key={s.stage}
              className={styles[state]}
              aria-current={state === 'current' ? 'step' : undefined}
            >
              <span className={styles.marker} aria-hidden="true" />
              <span>{s.label}</span>
              {state === 'done' && <span className="visually-hidden"> — готово</span>}
            </li>
          );
        })}
      </ol>
      <p className={styles.note}>
        Обычно лист готов за несколько секунд. Страницу можно закрыть — чертёж сохранится в списке.
      </p>
    </div>
  );
}
