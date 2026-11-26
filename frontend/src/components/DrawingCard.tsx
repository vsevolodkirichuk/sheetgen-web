import { Link } from 'react-router-dom';
import { formatDate } from '../domain/format';
import { STANDARD_LABEL } from '../domain/reference';
import { latestJob, type Drawing } from '../domain/types';
import { SheetThumb } from './SheetThumb';
import { StatusBadge } from './ui/StatusBadge';
import styles from './DrawingCard.module.css';

export function DrawingCard({ drawing }: { drawing: Drawing }) {
  const job = latestJob(drawing);
  const tb = drawing.params.titleBlock;
  const sheet =
    job?.result?.sheet ?? (drawing.params.sheet === 'auto' ? 'авто' : drawing.params.sheet);
  return (
    <article className={styles.card}>
      <SheetThumb drawing={drawing} />
      <div className={styles.body}>
        <div className={styles.top}>
          <h3 className={styles.title}>
            {/* вся карточка кликабельна через растянутую ссылку */}
            <Link to={`/drawings/${drawing.id}`} className={styles.link}>
              {tb.name}
            </Link>
          </h3>
          {job && <StatusBadge status={job.status} />}
        </div>
        <p className={styles.meta}>
          {tb.designation && <span>{tb.designation}</span>}
          <span>{drawing.part.filename}</span>
        </p>
        <p className={styles.meta}>
          <span>{STANDARD_LABEL[drawing.params.standard]}</span>
          <span>{sheet}</span>
          <span>{formatDate(drawing.createdAt)}</span>
        </p>
      </div>
    </article>
  );
}
