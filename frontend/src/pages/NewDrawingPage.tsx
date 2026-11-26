import { useEffect } from 'react';
import { useNavigate } from 'react-router-dom';
import { useAppDispatch, useAppSelector } from '../app/hooks';
import { DrawingForm, type DrawingFormSubmit } from '../components/DrawingForm';
import { DEFAULT_PARAMS } from '../domain/reference';
import { createDrawing, resetSaveState } from '../features/drawings/drawingsSlice';
import { selectSaveState } from '../features/drawings/selectors';
import { useDocumentTitle } from '../hooks/useDocumentTitle';
import styles from './FormPage.module.css';

export function NewDrawingPage() {
  useDocumentTitle('Новый чертёж');
  const dispatch = useAppDispatch();
  const navigate = useNavigate();
  const save = useAppSelector(selectSaveState);

  useEffect(() => {
    dispatch(resetSaveState());
  }, [dispatch]);

  const handleSubmit = async ({ source, params }: DrawingFormSubmit) => {
    if (!source) return;
    const result = await dispatch(createDrawing({ source, params }));
    if (createDrawing.fulfilled.match(result)) {
      navigate(`/drawings/${result.payload.id}`, { state: { created: true } });
    }
  };

  return (
    <section aria-labelledby="page-title" className={styles.page}>
      <div className={styles.head}>
        <h1 id="page-title" className="page-title">
          Новый чертёж
        </h1>
        <p className="muted">
          Загрузите модель детали, выберите стандарт и заполните основную надпись.
        </p>
      </div>
      <DrawingForm
        mode="create"
        initialParams={DEFAULT_PARAMS}
        submitting={save.status === 'loading'}
        serverError={save.status === 'failed' ? save.error : null}
        submitLabel="Построить чертёж"
        onSubmit={handleSubmit}
        onCancel={() => navigate(-1)}
      />
    </section>
  );
}
