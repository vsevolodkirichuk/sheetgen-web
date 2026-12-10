import { useEffect, useMemo, useState } from 'react';
import { Link, useLocation, useNavigate, useParams } from 'react-router-dom';
import { api } from '../api';
import { useAppDispatch, useAppSelector } from '../app/hooks';
import { JobHistory } from '../components/JobHistory';
import { JobProgress } from '../components/JobProgress';
import { ResultPanel } from '../components/ResultPanel';
import { SheetViewer } from '../components/SheetViewer';
import { Button, ButtonLink } from '../components/ui/Button';
import { ConfirmDialog } from '../components/ui/ConfirmDialog';
import { ErrorState, Skeleton } from '../components/ui/States';
import { StatusBadge } from '../components/ui/StatusBadge';
import { formatBytes, formatDate } from '../domain/format';
import { isFinal } from '../domain/job';
import { STANDARD_LABEL } from '../domain/reference';
import { rasterSheetFor, vectorSheetFor } from '../domain/render';
import { sampleById, sampleIso } from '../domain/samples';
import { ALL_LAYERS_ON, type LayerState } from '../domain/sheetSvg';
import { latestJob, type LayersSummary } from '../domain/types';
import { deleteDrawing, fetchDrawing, resetRemoveState } from '../features/drawings/drawingsSlice';
import {
  selectDetailStatus,
  selectDrawingById,
  selectRemoveState,
} from '../features/drawings/selectors';
import { useDocumentTitle } from '../hooks/useDocumentTitle';
import { useDrawingSocket } from '../hooks/useDrawingSocket';
import styles from './DrawingPage.module.css';

export function DrawingPage() {
  const { id = '' } = useParams();
  const dispatch = useAppDispatch();
  const navigate = useNavigate();
  const location = useLocation();
  const drawing = useAppSelector((s) => selectDrawingById(s, id));
  const detail = useAppSelector((s) => selectDetailStatus(s, id));
  const remove = useAppSelector(selectRemoveState);
  const [confirmOpen, setConfirmOpen] = useState(false);
  const [layers, setLayers] = useState<LayerState>(ALL_LAYERS_ON);
  const [layersSummary, setLayersSummary] = useState<LayersSummary | null>(null);

  const job = drawing ? latestJob(drawing) : undefined;
  const running = !!job && !isFinal(job.status);
  useDocumentTitle(drawing?.params.titleBlock.name ?? 'Чертёж');

  useEffect(() => {
    void dispatch(fetchDrawing(id));
    dispatch(resetRemoveState());
  }, [dispatch, id]);

  useDrawingSocket(id, running);

  useEffect(() => {
    let cancelled = false;
    if (job?.status === 'ok' && job.result?.kind === 'generated' && job.result.hasLayers) {
      api
        .getLayers(id, job.id)
        .then((data) => {
          if (!cancelled) setLayersSummary(data);
        })
        .catch(() => {
          if (!cancelled) setLayersSummary(null);
        });
    } else {
      setLayersSummary(null);
    }
    return () => {
      cancelled = true;
    };
  }, [id, job?.id, job?.status, job?.result?.kind, job?.result?.hasLayers]);

  const svg = useMemo(
    () => (job?.status === 'ok' && job.result?.kind === 'vector' ? vectorSheetFor(job) : undefined),
    [job],
  );

  const handleDelete = async () => {
    const result = await dispatch(deleteDrawing(id));
    if (deleteDrawing.fulfilled.match(result)) {
      setConfirmOpen(false);
      navigate('/', { replace: true });
    }
  };

  if (!drawing) {
    if (detail?.status === 'failed' && detail.error) {
      const notFound = detail.error.code === 'not_found';
      return (
        <ErrorState
          title={notFound ? 'Чертёж не найден' : 'Чертёж не загрузился'}
          message={detail.error.message}
          onRetry={notFound ? undefined : () => dispatch(fetchDrawing(id))}
        >
          <ButtonLink to="/" variant="secondary">
            К списку чертежей
          </ButtonLink>
        </ErrorState>
      );
    }
    return (
      <div className={styles.loading} aria-busy="true" aria-label="Загрузка чертежа">
        <Skeleton height={44} width="40%" />
        <Skeleton height={20} width="25%" />
        <Skeleton height={420} />
      </div>
    );
  }

  const tb = drawing.params.titleBlock;
  const sample = drawing.part.sampleId ? sampleById(drawing.part.sampleId) : undefined;
  const label = `Лист «${tb.name}», ${STANDARD_LABEL[drawing.params.standard]}`;

  const rasterProps =
    job?.status === 'ok' && job.result
      ? job.result.kind === 'generated'
        ? {
            preview: api.fileUrl(drawing.id, 'preview.png', job.id),
            full: api.fileUrl(drawing.id, 'sheet.png', job.id),
            portrait: job.result.orientation === 'portrait',
          }
        : job.result.kind === 'raster'
          ? {
              preview: rasterSheetFor(job, 'preview'),
              full: rasterSheetFor(job, 'full'),
              portrait: job.result.orientation === 'portrait',
            }
          : undefined
      : undefined;

  return (
    <article className={styles.page} aria-labelledby="page-title">
      <div className={styles.head}>
        <div className={styles.titleBlock}>
          <Link to="/" className={styles.back}>
            Все чертежи
          </Link>
          <div className={styles.titleRow}>
            <h1 id="page-title" className="page-title">
              {tb.name}
            </h1>
            {job && <StatusBadge status={job.status} />}
          </div>
          <p className="muted">
            {[
              tb.designation,
              STANDARD_LABEL[drawing.params.standard],
              `создан ${formatDate(drawing.createdAt)}`,
            ]
              .filter(Boolean)
              .join(', ')}
          </p>
        </div>
        <div className={styles.actions}>
          <ButtonLink to={`/drawings/${id}/edit`} variant="secondary">
            Изменить параметры
          </ButtonLink>
          <Button variant="danger" onClick={() => setConfirmOpen(true)}>
            Удалить
          </Button>
        </div>
      </div>

      {location.state?.created && running && (
        <p className={styles.flash} role="status">
          Чертёж создан и поставлен в очередь. Статус обновляется в реальном времени по WebSocket.
        </p>
      )}
      {detail?.status === 'failed' && detail.error && detail.error.code !== 'not_found' && (
        <p className={styles.warning} role="alert">
          Не удалось обновить статус: {detail.error.message}
        </p>
      )}

      {job && running && <JobProgress job={job} />}

      {job?.status === 'error' && (
        <ErrorState
          title="Лист не построен"
          message={job.error?.message ?? 'Генератор завершился с ошибкой.'}
        >
          <ButtonLink to="/new">Новый чертёж</ButtonLink>
          <ButtonLink to={`/drawings/${id}/edit`} variant="secondary">
            Изменить параметры
          </ButtonLink>
          {job.error?.detail && (
            <details className={styles.detail}>
              <summary>Технические подробности</summary>
              <code>{job.error.detail}</code>
            </details>
          )}
        </ErrorState>
      )}

      {job?.status === 'ok' && job.result && (
        <div className={styles.result}>
          <SheetViewer
            label={label}
            svg={svg}
            raster={rasterProps}
            layers={job.result.kind === 'vector' ? layers : undefined}
            onLayersChange={job.result.kind === 'vector' ? setLayers : undefined}
          />
          <ResultPanel
            drawing={drawing}
            job={job}
            layers={layers}
            layersSummary={layersSummary}
          />
        </div>
      )}

      <div className={styles.lower}>
        <section aria-labelledby="part-title" className={styles.part}>
          <h2 id="part-title" className="section-title">
            Модель
          </h2>
          <div className={styles.partBody}>
            {sample && sample.kind === 'raster' && (
              <img
                src={sampleIso(sample.id)}
                alt={`Деталь ${sample.name}, изометрия`}
                className={styles.iso}
              />
            )}
            <dl className={styles.partFacts}>
              <div>
                <dt>Файл</dt>
                <dd>{drawing.part.filename}</dd>
              </div>
              <div>
                <dt>Размер</dt>
                <dd>{formatBytes(drawing.part.sizeBytes)}</dd>
              </div>
              <div>
                <dt>Источник</dt>
                <dd>
                  {drawing.part.source === 'sample' ? 'Деталь из примеров' : 'Загружена вами'}
                </dd>
              </div>
              {drawing.part.sha1 && !drawing.part.sha1.startsWith('sample:') && (
                <div>
                  <dt>SHA-1</dt>
                  <dd>
                    <code>{drawing.part.sha1.slice(0, 12)}</code>
                  </dd>
                </div>
              )}
              {sample && sample.kind === 'raster' && (
                <div>
                  <dt>Граней, отверстий</dt>
                  <dd>
                    {sample.faces}, {sample.holes}
                  </dd>
                </div>
              )}
            </dl>
          </div>
        </section>
        <JobHistory jobs={drawing.jobs} />
      </div>

      <ConfirmDialog
        open={confirmOpen}
        title={`Удалить чертёж «${tb.name}»?`}
        confirmLabel="Удалить"
        danger
        loading={remove.status === 'loading'}
        onConfirm={handleDelete}
        onCancel={() => setConfirmOpen(false)}
      >
        <p>Лист, файлы и вся история построений будут удалены с сервера.</p>
        {remove.status === 'failed' && remove.error && (
          <p className={styles.dialogError}>{remove.error.message}</p>
        )}
      </ConfirmDialog>
    </article>
  );
}
