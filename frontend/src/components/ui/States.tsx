import type { ReactNode } from 'react';
import { Button } from './Button';
import styles from './States.module.css';

interface EmptyStateProps {
  title: string;
  children?: ReactNode;
  action?: ReactNode;
}

export function EmptyState({ title, children, action }: EmptyStateProps) {
  return (
    <div className={styles.box}>
      <svg className={styles.mark} viewBox="0 0 64 44" aria-hidden="true">
        <rect x="1" y="1" width="62" height="42" />
        <rect x="6" y="4" width="54" height="36" />
        <path d="M30 31h30M30 35h30M44 31v9" />
      </svg>
      <h2 className={styles.title}>{title}</h2>
      {children && <div className={styles.text}>{children}</div>}
      {action && <div className={styles.action}>{action}</div>}
    </div>
  );
}

interface ErrorStateProps {
  title: string;
  message: string;
  onRetry?: () => void;
  retryLabel?: string;
  children?: ReactNode;
}

export function ErrorState({
  title,
  message,
  onRetry,
  retryLabel = 'Повторить',
  children,
}: ErrorStateProps) {
  return (
    <div className={`${styles.box} ${styles.error}`} role="alert">
      <h2 className={styles.title}>{title}</h2>
      <p className={styles.text}>{message}</p>
      {(onRetry || children) && (
        <div className={styles.action}>
          {onRetry && (
            <Button variant="secondary" onClick={onRetry}>
              {retryLabel}
            </Button>
          )}
          {children}
        </div>
      )}
    </div>
  );
}

export function Skeleton({
  height = 16,
  width = '100%',
}: {
  height?: number | string;
  width?: number | string;
}) {
  return <span className={styles.skeleton} style={{ height, width }} aria-hidden="true" />;
}
