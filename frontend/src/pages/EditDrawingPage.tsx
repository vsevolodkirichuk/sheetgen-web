import { useEffect } from 'react';
import { Link, useNavigate, useParams } from 'react-router-dom';
import { useAppDispatch, useAppSelector } from '../app/hooks';
import { DrawingForm, type DrawingFormSubmit } from '../components/DrawingForm';
import { ErrorState, Skeleton } from '../components/ui/States';
import { fetchDrawing, resetSaveState, updateDrawing } from '../features/drawings/drawingsSlice';
import {
  selectDetailStatus,
  selectDrawingById,
  selectSaveState,
} from '../features/drawings/selectors';
import { useDocumentTitle } from '../hooks/useDocumentTitle';
import styles from './FormPage.module.css';

export function EditDrawingPage() {
  const { id = '' } = useParams();
  const dispatch = useAppDispatch();
  const navigate = useNavigate();
  const drawing = useAppSelector((s) => selectDrawingById(s, id));
  const detail = useAppSelector((s) => selectDetailStatus(s, id));
  const save = useAppSelector(selectSaveState);
  useDocumentTitle(drawing ? `Изменить: ${drawing.params.titleBlock.name}` : 'Изменить чертёж');

  useEffect(() => {
    dispatch(resetSaveState());
    if (!drawing) dispatch(fetchDrawing(id));
    // загрузка нужна один раз при открытии страницы
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [dispatch, id]);

  const handleSubmit = async ({ params }: DrawingFormSubmit) => {
    const result = await dispatch(updateDrawing({ id, params }));
    if (updateDrawing.fulfilled.match(result)) navigate(`/drawings/${id}`);
  };

  if (!drawing) {
    if (detail?.status === 'failed' && detail.error) {
      return (
        <ErrorState
          title={detail.error.code === 'not_found' ? 'Чертёж не найден' : 'Чертёж не загрузился'}
          message={detail.error.message}
          onRetry={detail.error.code === 'not_found' ? undefined : () => dispatch(fetchDrawing(id))}
        >
          <Link to="/">К списку чертежей</Link>
        </ErrorState>
      );
    }
    return (
      <div className={styles.page} aria-busy="true">
        <Skeleton height={40} width="50%" />
        <Skeleton height={320} />
      </div>
    );
  }

  return (
    <section aria-labelledby="page-title" className={styles.page}>
      <div className={styles.head}>
        <Link to={`/drawings/${id}`} className={styles.back}>
          Назад к чертежу
        </Link>
        <h1 id="page-title" className="page-title">
          Изменить параметры
        </h1>
        <p className="muted">
          После сохранения лист «{drawing.params.titleBlock.name}» построится заново, прошлое
          построение останется в истории.
        </p>
      </div>
      <DrawingForm
        key={drawing.id}
        mode="edit"
        part={drawing.part}
        initialParams={drawing.params}
        submitting={save.status === 'loading'}
        serverError={save.status === 'failed' ? save.error : null}
        submitLabel="Сохранить и перестроить"
        onSubmit={handleSubmit}
        onCancel={() => navigate(`/drawings/${id}`)}
      />
    </section>
  );
}
