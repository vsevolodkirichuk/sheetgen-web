import { formatDate } from '../domain/format';
import { STANDARD_LABEL } from '../domain/reference';
import type { GenerationJob } from '../domain/types';
import { StatusBadge } from './ui/StatusBadge';
import styles from './JobHistory.module.css';

/** История построений чертежа: каждое изменение параметров — новая запись. */
export function JobHistory({ jobs }: { jobs: GenerationJob[] }) {
  const rows = [...jobs].reverse();
  return (
    <section aria-labelledby="history-title" className={styles.history}>
      <h2 id="history-title" className="section-title">
        История построений
      </h2>
      <div className={styles.wrap} tabIndex={0} role="region" aria-labelledby="history-title">
        <table className={styles.table}>
          <thead>
            <tr>
              <th scope="col">Когда</th>
              <th scope="col">Стандарт</th>
              <th scope="col">Формат</th>
              <th scope="col">Статус</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((j, i) => (
              <tr key={j.id}>
                <td>
                  {formatDate(j.createdAt)}
                  {i === 0 && <span className={styles.current}> — текущее</span>}
                </td>
                <td>{STANDARD_LABEL[j.params.standard]}</td>
                <td>{j.result?.sheet ?? (j.params.sheet === 'auto' ? 'авто' : j.params.sheet)}</td>
                <td>
                  <StatusBadge status={j.status} />
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </section>
  );
}
