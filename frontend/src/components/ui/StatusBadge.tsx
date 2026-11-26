import { STATUS_LABEL } from '../../domain/format';
import type { JobStatus } from '../../domain/types';
import styles from './StatusBadge.module.css';

export function StatusBadge({ status }: { status: JobStatus }) {
  return (
    <span className={`${styles.badge} ${styles[status]}`}>
      <span className={styles.dot} aria-hidden="true" />
      {STATUS_LABEL[status]}
    </span>
  );
}
