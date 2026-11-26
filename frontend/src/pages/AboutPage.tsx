import { useState } from 'react';
import { api } from '../api';
import { FAIL_KEY } from '../api/mockApi';
import { useAppDispatch } from '../app/hooks';
import { Button } from '../components/ui/Button';
import { fetchDrawings } from '../features/drawings/drawingsSlice';
import { resetFilters } from '../features/drawings/filtersSlice';
import { useDocumentTitle } from '../hooks/useDocumentTitle';
import styles from './AboutPage.module.css';

const readFlag = () => {
  try {
    return localStorage.getItem(FAIL_KEY) === '1';
  } catch {
    return false;
  }
};

export function AboutPage() {
  useDocumentTitle('О проекте');
  const dispatch = useAppDispatch();
  const [failNetwork, setFailNetwork] = useState(readFlag);
  const [message, setMessage] = useState('');

  const toggleFailure = (on: boolean) => {
    api.setNetworkFailure(on);
    setFailNetwork(on);
    setMessage(
      on ? 'Сбой сети включён: запросы к API будут завершаться ошибкой.' : 'Сбой сети выключен.',
    );
  };

  const resetData = () => {
    api.reset();
    dispatch(resetFilters());
    dispatch(fetchDrawings());
    setMessage('Демо-данные восстановлены: в списке снова три чертежа-примера.');
  };

  return (
    <article className={styles.page} aria-labelledby="page-title">
      <h1 id="page-title" className="page-title">
        О проекте
      </h1>

      <section className={styles.block}>
        <p className={styles.lead}>
          Sheetgen Web строит чертёж детали по её 3D-модели: виды и разрезы, размеры, рамку и
          основную надпись по ГОСТ, ISO или ASME. Это учебный проект курса веб-разработки МФТИ,
          2026.
        </p>
      </section>

      <section className={styles.block} aria-labelledby="mvp-title">
        <h2 id="mvp-title" className="section-title">
          Что работает в этой версии
        </h2>
        <ul className={styles.list}>
          <li>
            Создание чертежа по своей модели или детали из примеров, проверка файла и полей формы.
          </li>
          <li>
            Построение со статусами «в очереди → строится → готово» и ошибкой генератора на реальной
            детали.
          </li>
          <li>Просмотр листа с масштабом, слои на листе фланца, скачивание PNG и SVG.</li>
          <li>
            Изменение параметров с перестроением и историей, удаление, поиск и фильтры в списке.
          </li>
        </ul>
        <p className="muted">
          Сервера пока нет: данные хранятся в этом браузере, а построение имитируется. Листы деталей
          из примеров — настоящие результаты генератора sheetgen. Свою модель он начнёт обрабатывать
          на этапе 4.
        </p>
      </section>

      <section className={styles.block} aria-labelledby="limits-title">
        <h2 id="limits-title" className="section-title">
          Ограничения генератора
        </h2>
        <p className="muted">
          Лучше всего получаются тела вращения, плиты и кронштейны с отверстиями, корпусные детали
          средней сложности. Пока не строятся местные и ступенчатые разрезы, таблицы зубчатых колёс,
          знаки зенковки и цековки. На сложных деталях размеров бывает больше, чем поставил бы
          конструктор.
        </p>
      </section>

      <section className={`${styles.block} ${styles.dev}`} aria-labelledby="dev-title">
        <h2 id="dev-title" className="section-title">
          Для проверки состояний интерфейса
        </h2>
        <label className={styles.toggle}>
          <input
            type="checkbox"
            checked={failNetwork}
            onChange={(e) => toggleFailure(e.target.checked)}
          />
          Имитировать сбой сети
        </label>
        <p className="muted">
          Когда включено, каждый запрос к API завершается ошибкой — так видно экраны ошибок и кнопку
          «Повторить».
        </p>
        <div>
          <Button variant="secondary" onClick={resetData}>
            Восстановить демо-данные
          </Button>
        </div>
        <p role="status" aria-live="polite" className={styles.message}>
          {message}
        </p>
      </section>
    </article>
  );
}
