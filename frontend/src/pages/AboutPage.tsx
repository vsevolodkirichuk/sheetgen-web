import { useCallback, useEffect, useState } from 'react';
import { api } from '../api';
import { Button } from '../components/ui/Button';
import type { HealthStatus } from '../domain/types';
import { useDocumentTitle } from '../hooks/useDocumentTitle';
import styles from './AboutPage.module.css';

export function AboutPage() {
  useDocumentTitle('О проекте');
  const [health, setHealth] = useState<HealthStatus | null>(null);
  const [error, setError] = useState('');
  const [loading, setLoading] = useState(true);

  const checkHealth = useCallback(async () => {
    setLoading(true);
    setError('');
    try {
      setHealth(await api.getHealth());
    } catch (e) {
      setHealth(null);
      setError(e instanceof Error ? e.message : 'Сервер недоступен.');
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void checkHealth();
  }, [checkHealth]);

  return (
    <article className={styles.page} aria-labelledby="page-title">
      <h1 id="page-title" className="page-title">
        О проекте
      </h1>

      <section className={styles.block}>
        <p className={styles.lead}>
          Sheetgen Web строит чертёж детали по её 3D-модели: виды и разрезы, размеры, рамку и
          основную надпись по ГОСТ, ISO или ASME. Учебный проект курса веб-разработки МФТИ, 2026.
        </p>
      </section>

      <section className={styles.block} aria-labelledby="arch-title">
        <h2 id="arch-title" className="section-title">
          Архитектура
        </h2>
        <ul className={styles.list}>
          <li>
            <strong>Frontend:</strong> React 18, TypeScript, Redux Toolkit (
            <code>createAsyncThunk</code>, <code>createEntityAdapter</code>,{' '}
            <code>createSelector</code>), React Router v6, CSS Modules.
          </li>
          <li>
            <strong>Backend:</strong> собственный REST API на Node.js + Fastify + TypeScript,
            разделённый на маршруты, сервисы и репозитории; валидация <code>zod</code>, постоянная
            база SQLite.
          </li>
          <li>
            <strong>Обработка CAD-файлов:</strong> загруженные STEP/IGES сохраняются по SHA-1 и
            передаются в изолированный Python-воркер <code>sheetgen</code> (OpenCASCADE) с таймаутом
            90 с, повтором в полигональном режиме и кэшем по <code>(sha1, параметры)</code>.
          </li>
          <li>
            <strong>Реальное время и доступ:</strong> обновления этапов приходят по WebSocket{' '}
            <code>/ws/drawings/:id</code> (с резервным опросом); авторизация на JWT в{' '}
            <code>httpOnly</code>-cookie разделяет чертежи между пользователями.
          </li>
        </ul>
      </section>

      <section className={styles.block} aria-labelledby="limits-title">
        <h2 id="limits-title" className="section-title">
          Ограничения генератора
        </h2>
        <p className="muted">
          Лучше всего получаются тела вращения, плиты и кронштейны с отверстиями, корпусные детали
          средней сложности (в файле должно быть ровно одно твёрдое тело). Пока не строятся местные
          и ступенчатые разрезы, таблицы зубчатых колёс, знаки зенковки и цековки.
        </p>
      </section>

      <section className={`${styles.block} ${styles.dev}`} aria-labelledby="status-title">
        <h2 id="status-title" className="section-title">
          Состояние сервера
        </h2>
        <p role="status" aria-live="polite" className={styles.message}>
          {loading
            ? 'Проверка подключения к API…'
            : health
              ? `API онлайн · БД: ${health.db} · режим генератора: ${health.generatorMode === 'python' ? 'sheetgen (OpenCASCADE)' : 'mock'}`
              : `Нет связи с API: ${error}`}
        </p>
        <div>
          <Button variant="secondary" size="sm" onClick={checkHealth} loading={loading}>
            Проверить снова
          </Button>
        </div>
      </section>
    </article>
  );
}
