import { useEffect } from 'react';
import { useAppDispatch, useAppSelector } from '../app/hooks';
import { DrawingCard } from '../components/DrawingCard';
import { DrawingsToolbar } from '../components/DrawingsToolbar';
import { ButtonLink, Button } from '../components/ui/Button';
import { EmptyState, ErrorState, Skeleton } from '../components/ui/States';
import { plural } from '../domain/format';
import { fetchDrawings, refreshDrawings } from '../features/drawings/drawingsSlice';
import { resetFilters } from '../features/drawings/filtersSlice';
import {
  selectDrawingsTotal,
  selectHasActiveJobs,
  selectListStatus,
  selectVisibleDrawings,
} from '../features/drawings/selectors';
import { usePolling } from '../hooks/usePolling';
import { useDocumentTitle } from '../hooks/useDocumentTitle';
import styles from './DrawingsPage.module.css';

export function DrawingsPage() {
  useDocumentTitle('Мои чертежи');
  const dispatch = useAppDispatch();
  const { status, error } = useAppSelector(selectListStatus);
  const total = useAppSelector(selectDrawingsTotal);
  const visible = useAppSelector(selectVisibleDrawings);
  const hasActive = useAppSelector(selectHasActiveJobs);

  useEffect(() => {
    dispatch(fetchDrawings());
  }, [dispatch]);

  // пока что-то строится, список обновляется сам
  usePolling(() => dispatch(refreshDrawings()), 1500, hasActive && status === 'succeeded');

  const firstLoad = status === 'idle' || (status === 'loading' && total === 0);

  return (
    <section aria-labelledby="page-title" className={styles.page}>
      <div className={styles.head}>
        <div>
          <h1 id="page-title" className="page-title">
            Мои чертежи
          </h1>
          {status === 'succeeded' && total > 0 && (
            <p className="muted">{plural(total, ['чертёж', 'чертежа', 'чертежей'])}</p>
          )}
        </div>
      </div>

      {status === 'failed' && error ? (
        <ErrorState
          title="Список чертежей не загрузился"
          message={error.message}
          onRetry={() => dispatch(fetchDrawings())}
        />
      ) : firstLoad ? (
        <div className={styles.grid} aria-busy="true" aria-label="Загрузка чертежей">
          {Array.from({ length: 6 }, (_, i) => (
            <div key={i} className={styles.skeletonCard}>
              <Skeleton height={180} />
              <Skeleton height={18} width="70%" />
              <Skeleton height={14} width="50%" />
            </div>
          ))}
        </div>
      ) : total === 0 ? (
        <EmptyState
          title="Чертежей пока нет"
          action={<ButtonLink to="/new">Загрузить модель</ButtonLink>}
        >
          Загрузите STEP-модель детали или выберите деталь из примеров — лист будет готов через
          несколько секунд.
        </EmptyState>
      ) : (
        <>
          <DrawingsToolbar />
          <p className={styles.count} aria-live="polite">
            {visible.length === total
              ? `Показаны все ${plural(total, ['чертёж', 'чертежа', 'чертежей'])}`
              : `Найдено: ${visible.length} из ${total}`}
          </p>
          {visible.length === 0 ? (
            <EmptyState
              title="Ничего не найдено"
              action={
                <Button variant="secondary" onClick={() => dispatch(resetFilters())}>
                  Сбросить фильтры
                </Button>
              }
            >
              Под выбранные условия не подходит ни один чертёж. Измените запрос или фильтры.
            </EmptyState>
          ) : (
            <ul className={styles.grid}>
              {visible.map((d) => (
                <li key={d.id}>
                  <DrawingCard drawing={d} />
                </li>
              ))}
            </ul>
          )}
        </>
      )}
    </section>
  );
}
