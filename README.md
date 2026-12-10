# Sheetgen Web

Веб-сервис, который автоматически строит машиностроительный чертёж детали по её 3D-модели: пользователь
регистрируется, загружает файл STEP или IGES (или выбирает деталь из каталога примеров), задаёт стандарт
(ГОСТ, ISO, ASME), формат листа и основную надпись и получает готовый лист с видами, разрезами, размерами
и рамкой в PNG, PDF и SVG.

Учебный full-stack проект курса веб-разработки МФТИ, 2026.

| Этап | Срок | Статус | Каталог / артефакт |
| --- | --- | --- | --- |
| 1. Презентация и защита идеи | 8 октября | сдан | `docs/Sheetgen_Web_Этап1.pdf` |
| 2. Статический лендинг | 29 октября | сдан | `landing/` |
| 3. Frontend MVP | 19 ноября | сдан | `frontend/` |
| 4. Веб-бэкенд, интеграция и финальная сдача | 10 декабря | готов | `backend/`, `worker/`, `frontend/` |

## Ссылки

- Презентация (этап 1): https://vsevolodkirichuk.github.io/sheetgen-web/docs/Sheetgen_Web_Этап1.pdf (файл: `docs/Sheetgen_Web_Этап1.pdf`)
- Лендинг (этап 2): https://vsevolodkirichuk.github.io/sheetgen-web/
- Приложение (full-stack на Render, same-origin — работает во всех браузерах, включая Safari): https://sheetgen-web.onrender.com/app/
- Приложение (статика на GitHub Pages, подключается к API через переменную репозитория `vars.VITE_API_URL`): https://vsevolodkirichuk.github.io/sheetgen-web/app/
- Backend API (Render Free, `GENERATOR_MODE=mock`): https://sheetgen-web.onrender.com (healthcheck: https://sheetgen-web.onrender.com/api/health; сервис засыпает после 15 мин простоя — холодный старт ~30–50 с, диск эфемерный, демо-аккаунт пересоздаётся автоматически; для реального Python-воркера OpenCASCADE используется локальный запуск `./scripts/start-mac.sh`)
- Репозиторий: https://github.com/vsevolodkirichuk/sheetgen-web

**Демо-аккаунт** (создаётся автоматически при `SEED_DEMO=true` с тремя стартовыми чертежами):
`demo@sheetgen.local` / `demo1234` (также можно зарегистрировать собственного пользователя на `/login`).

---

## Возможности

- Регистрация, вход и выход (JWT в `httpOnly`-cookie); у каждого пользователя свои загруженные модели, чертежи и история.
- Загрузка CAD-моделей `.step`, `.stp`, `.iges`, `.igs` до 30 МБ (drag&drop, клиентская и серверная валидация, SHA-1 содержимого).
- Каталог из 13 деталей-примеров (интерактивный векторный фланец во всех стандартах, 11 реальных листов `sheetgen` и 1 деталь с реальной ошибкой генератора `s2_r904_2_159`).
- Выбор стандарта (`ГОСТ`, `ISO`, `ASME`), формата листа (`Авто`, `A4–A1`), ориентации, выходных файлов (`PNG`, `PDF`, `SVG`) и заполнение основной надписи (наименование, обозначение, материал с расчётом массы по объёму и плотности, разработчик, организация).
- Асинхронная генерация листа на сервере в изолированном Python-процессе `sheetgen` с таймаутом 90 с, автоматическим повтором в полигональном HLR-режиме (`poly=True`) и кэшированием по `(sha1, параметры)`.
- Отслеживание этапов построения в реальном времени (`В очереди → Виды и разрезы → Размеры → Компоновка листа → Отрисовка файлов`) через WebSocket `/ws/drawings/:id` с автоматическим fallback на polling.
- Просмотр листа с масштабированием (`По ширине`, `×1.5`, `×2`, `×3`), статистикой векторных слоёв (`/api/drawings/:id/layers`) и переключением 5 слоёв на векторном листе фланца.
- Полный CRUD по чертежам: редактирование параметров запускает новое построение, сохраняя предыдущее в истории; удаление каскадно чистит записи БД и файлы на диске.
- Поиск (без учёта регистра и `ё/е`), фильтрация по стандарту и статусу, сортировка.
- Явные состояния интерфейса: скелеты загрузки, спиннеры на кнопках, раздельные пустые состояния («Чертежей пока нет» и «Ничего не найдено»), ошибки сети с повтором, 404, 422 по полям формы, ошибка генератора с раскрывающимися деталями.

---

## Архитектура

```text
Браузер (SPA, frontend/)                 API-сервер (Node.js, backend/)              Воркер (Python 3.11, worker/)
React 18 · TS · RTK · Router             Fastify 5 · TS · zod · JWT cookie           run_sheetgen.py + sheetgen
────────────────────────────             ──────────────────────────────────          ─────────────────────────────
fetch(..., credentials:'include') ─────► routes/ ──► services/ ──► repositories/     child_process.spawn (--timeout 90s)
                                                          │              │           ├─► stdout JSON Lines (этапы)
WS /ws/drawings/:id ◄───────────── push ─ jobEvents ◄── jobRunner    SQLite          ├─► повтор с --poly при сбое/таймауте
GET /api/drawings/:id/files/:name ◄──────────────────── backend/data/storage/ ◄───── └─► sheet.png, preview.png, .pdf, .svg,
                                                                                         layers.json
```

### Структура репозитория

```text
sheetgen-web/
├── frontend/
│   ├── .storybook/             конфиг Storybook 8 (@storybook/react-vite)
│   ├── e2e/                    Playwright E2E (app.spec.ts) и визуальные тесты (visual.spec.ts + __screenshots__/)
│   └── src/
│       ├── api/                контракт DrawingsApi, HTTP-клиент (httpApi.ts), мок для unit-тестов (mockApi.ts)
│       ├── app/                Redux store (createAppStore + extraArgument DI), типизированные хуки, createAppAsyncThunk
│       ├── features/
│       │   ├── auth/           authSlice (fetchMe, registerUser, loginUser, logoutUser)
│       │   ├── drawings/       drawingsSlice (createEntityAdapter, CRUD thunk-и, drawingPushed для WS), filtersSlice, селекторы
│       │   └── catalog/        catalogSlice (каталог примеров с condition)
│       ├── domain/             типы, справочники, валидация, SVG-лист фланца, экспорт, форматирование
│       ├── components/         ui/ (Button, Field, Segmented, StatusBadge, States, ConfirmDialog + *.stories.tsx)
│       │                       и доменные (AppLayout, RequireAuth, DrawingForm, FileDrop, SamplePicker, SheetViewer, …)
│       ├── pages/              LoginPage, DrawingsPage, NewDrawingPage, DrawingPage, EditDrawingPage, AboutPage, NotFoundPage
│       └── hooks/              useDrawingSocket (WS + fallback polling), usePolling, useDocumentTitle
├── backend/
│   └── src/
│       ├── db/                 database.ts — инициализация SQLite (node:sqlite, WAL, foreign_keys)
│       ├── domain/             типы, справочники, каталог, zod-схемы валидации, fallback-генератор файлов (mock-режим)
│       ├── repositories/       userRepository.ts, partRepository.ts, drawingRepository.ts (SQL-слой)
│       ├── services/           authService.ts (scrypt), partService.ts (SHA-1), drawingService.ts (CRUD + кэш),
│       │                       jobRunner.ts (очередь + spawn Python-воркера + retry), jobEvents.ts (pub/sub для WS)
│       ├── middleware/         auth.ts (проверка JWT из httpOnly-cookie)
│       ├── routes/             healthRoutes, authRoutes, sampleRoutes, partRoutes, drawingRoutes, wsRoutes
│       ├── app.ts              сборка Fastify (CORS, cookie, jwt, multipart, websocket, опционально статика)
│       ├── index.ts            точка входа и graceful shutdown
│       └── api.test.ts         интеграционные тесты REST API, SQLite и WebSocket
├── worker/
│   ├── run_sheetgen.py         CLI-обёртка в «чистом» веб-режиме (прогресс в stdout, preview <= 2000 px, PDF, SVG, layers.json)
│   ├── sheetgen/               изолированная копия пакета генератора чертежей (с передачей developer/organization в штамп)
│   ├── assets/                 шрифт osifont
│   └── requirements.txt        зависимости Python
├── landing/                    статический лендинг этапа 2 (HTML/CSS/JS без React)
├── docs/                       Sheetgen_Web_Этап1.pdf — презентация этапа 1
├── scripts/start-mac.sh        запуск собранного full-stack сервера на macOS
├── Dockerfile                  единый образ Node.js 24 + Python 3.11 + OpenCASCADE
├── docker-compose.yml          контейнер с persistent volume для SQLite и файлов
├── .env.example                шаблон переменных окружения
├── flange_test.step            синтетическая тестовая STEP-модель OpenCASCADE для проверки загрузки (не GrabCAD)
└── .github/workflows/pages.yml CI (backend + frontend проверки) и публикация статики на GitHub Pages
```

---

## Модель данных (SQLite)

Схема автоматически применяется при запуске сервера (`backend/src/db/database.ts`):

- **`users`** (`id`, `email UNIQUE`, `password_hash`, `name`, `created_at`) — учётные записи пользователей (пароли хешируются через `crypto.scryptSync` с индивидуальной солью).
- **`parts`** (`id`, `user_id → users`, `source` `upload|sample`, `filename`, `size_bytes`, `sha1`, `sample_id`, `storage_path`, `created_at`) — загруженные 3D-модели (дедупликация файла на диске по SHA-1 содержимого) и ссылки на примеры.
- **`drawings`** (`id`, `user_id → users`, `part_id → parts`, `params_json`, `created_at`, `updated_at`) — основной ресурс с полным CRUD.
- **`generation_jobs`** (`id`, `drawing_id → drawings ON DELETE CASCADE`, `part_sha1`, `params_hash`, `params_json`, `status`, `stage`, `attempt`, `poly`, `result_json`, `error_json`, `storage_dir`, `created_at`, `started_at`, `finished_at`) — история запусков построения для каждого чертежа и индекс кэша `(part_sha1, params_hash, status)`.

Связи: `User 1:N Part`, `User 1:N Drawing`, `Part 1:N Drawing`, `Drawing 1:N GenerationJob`. Файлы моделей и готовых листов хранятся на диске (`STORAGE_DIR/parts/` и `STORAGE_DIR/jobs/<jobId>/`), в базе — только пути.

---

## Документация REST API и WebSocket

Все защищённые маршруты требуют `httpOnly`-cookie `sgw_token` (при отсутствии/просрочке — `401`). Ошибки возвращаются в едином формате:

```json
{
  "status": 422,
  "code": "validation",
  "message": "Проверьте поля формы.",
  "fieldErrors": { "name": "Укажите наименование детали — оно попадёт в основную надпись." }
}
```

| Метод | Путь | Описание | Коды |
| --- | --- | --- | --- |
| `GET` | `/api/health` | Состояние API, БД и режим генератора (`python` / `mock`) | `200` |
| `POST` | `/api/auth/register` | Регистрация `{ name, email, password }`, установка `httpOnly`-cookie | `201`, `409`, `422` |
| `POST` | `/api/auth/login` | Вход `{ email, password }`, установка `httpOnly`-cookie | `200`, `401`, `422` |
| `POST` | `/api/auth/logout` | Выход (очистка cookie) | `200` |
| `GET` | `/api/auth/me` | Текущий авторизованный пользователь | `200`, `401` |
| `GET` | `/api/samples` | Каталог из 13 деталей-примеров | `200` |
| `POST` | `/api/parts` | Загрузка CAD-файла (`multipart/form-data`, поле `file`) или `{ sampleId }` (JSON) | `201`, `401`, `404`, `413`, `415`, `422` |
| `GET` | `/api/drawings` | Список чертежей пользователя (`?q=&standard=&status=&sort=`) | `200`, `401` |
| `POST` | `/api/drawings` | Создать чертёж `{ partId, params }` и поставить задачу (или вернуть из кэша) | `202`, `401`, `404`, `422` |
| `GET` | `/api/drawings/:id` | Карточка чертежа со всей историей `jobs` | `200`, `401`, `404` |
| `PATCH` | `/api/drawings/:id` | Изменить `{ params }` → добавить новый `GenerationJob` | `202`, `401`, `404`, `422` |
| `DELETE` | `/api/drawings/:id` | Удалить чертёж, историю задач и артефакты с диска | `204`, `401`, `404` |
| `GET` | `/api/drawings/:id/files/:name` | Получить `preview.png`, `sheet.png`, `sheet.pdf` или `sheet.svg` (`?jobId=&download=1`) | `200`, `401`, `404` |
| `GET` | `/api/drawings/:id/layers` | Сводка векторных слоёв листа (`?jobId=`) | `200`, `401`, `404`, `409` |
| `WS` | `/ws/drawings/:id` | Поток обновлений `{ "type": "drawing", "drawing": { ... } }` | close `4401`, `4404` |

### Примеры запросов и ответов

`POST /api/drawings`:

```json
{
  "partId": "part_8f31c9a2e104b7d0",
  "params": {
    "standard": "GOST",
    "sheet": "auto",
    "orientation": "auto",
    "outputs": ["png", "pdf", "svg"],
    "titleBlock": {
      "name": "Фланец",
      "designation": "SGW.01.001",
      "material": "steel45",
      "developer": "Киричук",
      "organization": "МФТИ"
    }
  }
}
```

Ответ `202 Accepted`:

```json
{
  "id": "drw_4b92e018c7a3f512",
  "part": { "id": "part_8f31c9a2e104b7d0", "source": "upload", "filename": "flange_test.step", "sizeBytes": 34858, "sha1": "..." },
  "params": { "...": "..." },
  "jobs": [{ "id": "job_...", "status": "queued", "stage": "queued", "attempt": 1, "poly": false }],
  "createdAt": "2026-12-10T12:00:00.000Z",
  "updatedAt": "2026-12-10T12:00:00.000Z"
}
```

---

## Переменные окружения

Шаблоны без реальных секретов: `.env.example`, `backend/.env.example`, `frontend/.env.example`.

| Переменная | Где | По умолчанию | Назначение |
| --- | --- | --- | --- |
| `HOST` / `PORT` | backend | `0.0.0.0` / `3001` | Адрес и порт HTTP/WS-сервера |
| `DATABASE_PATH` | backend | `./data/sheetgen.db` | Путь к файлу SQLite |
| `STORAGE_DIR` | backend | `./data/storage` | Каталог для загруженных моделей и готовых листов |
| `JWT_SECRET` | backend | *(задайте в `.env`)* | Секрет подписи JWT |
| `COOKIE_NAME` | backend | `sgw_token` | Имя `httpOnly`-cookie |
| `COOKIE_SAMESITE` / `COOKIE_SECURE` | backend | `lax` / `false` | Политика cookie (`none` + `true` для cross-origin HTTPS) |
| `CORS_ORIGIN` | backend | `http://localhost:5173,…` | Разрешённые origin через запятую |
| `GENERATOR_MODE` | backend | `python` | `python` (реальный `sheetgen`) или `mock` (без OpenCASCADE) |
| `PYTHON_BIN` | backend | `python3.11` | Интерпретатор Python с пакетами из `worker/requirements.txt` |
| `WORKER_SCRIPT` | backend | `../worker/run_sheetgen.py` | Путь к CLI-обёртке воркера |
| `SHEETGEN_TIMEOUT_MS` | backend | `90000` | Лимит времени на одну попытку генерации, мс |
| `JOB_STEP_MS` | backend | `250` | Пауза между этапами для примеров и `mock`-режима, мс |
| `MAX_UPLOAD_BYTES` | backend | `31457280` | Лимит размера загружаемого файла (30 МБ) |
| `SEED_DEMO` | backend | `true` | Создавать ли демо-аккаунт при первом запуске |
| `SERVE_STATIC` | backend | `false` | Отдавать `landing/` (`/`), `frontend/dist` (`/app/`) и `docs/` (`/docs/`) самим сервером |
| `VITE_API_URL` | frontend | *(пусто)* | Базовый URL backend API (пусто при Vite proxy или `SERVE_STATIC=true`) |
| `BASE_PATH` | frontend | `/` | Базовый URL приложения (`/sheetgen-web/app/` для GitHub Pages, `/app/` для сервера) |

---

## Локальный запуск и подготовка БД

Требуется **Node.js 22.13+ / 24** (используется встроенный `node:sqlite`) и, для реального построения CAD-моделей, **Python 3.11** с зависимостями `cadquery-ocp`, `matplotlib`, `numpy`, `shapely`, `fonttools`, `pillow`.

### Подготовка базы данных

Отдельных миграций запускать не нужно: при первом старте сервер автоматически создаст каталог `backend/data/`, применит схему таблиц с `WAL` и `foreign_keys = ON`, а при `SEED_DEMO=true` добавит демо-аккаунт `demo@sheetgen.local` / `demo1234` с тремя примерами. Чтобы полностью сбросить базу, остановите сервер и удалите `backend/data/`.

### Вариант 1. Режим разработки (два терминала, Vite proxy)

```bash
# 1. Backend
cd backend
cp .env.example .env
# При необходимости укажите PYTHON_BIN=/путь/к/venv/bin/python или GENERATOR_MODE=mock
npm install
npm run dev          # http://127.0.0.1:3001

# 2. Frontend (в другом терминале)
cd frontend
npm install
npm run dev          # http://localhost:5173 (проксирует /api и /ws на :3001)
```

### Вариант 2. Собранный full-stack сервер + Cloudflare Tunnel (macOS)

```bash
cd backend && npm install && npm run build
cd ../frontend && npm install && BASE_PATH=/app/ npm run build
cd ..
./scripts/start-mac.sh

# В другом терминале — публичный HTTPS-адрес прямо с Mac:
cloudflared tunnel --protocol http2 --url http://127.0.0.1:3001
```

Приложение откроется по `https://<случайное-имя>.trycloudflare.com/app/` в том же origin, что и API/WebSocket (благодаря этому `httpOnly`-cookie работают без ограничений third-party cookies во всех браузерах, включая Safari). Для работы публичного фронтенда с GitHub Pages укажите URL туннеля в переменной репозитория `vars.VITE_API_URL` и запустите бэкенд с `COOKIE_SAMESITE=none COOKIE_SECURE=true`.

### Вариант 3. Docker Compose

```bash
cp .env.example .env
docker compose up --build
# http://localhost:3001/app/
```

### Вариант 4. Облачный деплой на Render (Free tier)

Рабочий сервис развёрнут как Node Web Service (`sheetgen-web`) из ветки `main`:

- **Build Command:** `npm --prefix backend ci && npm --prefix backend run build && npm --prefix frontend ci && BASE_PATH=/app/ npm --prefix frontend run build`
- **Start Command:** `node backend/dist/index.js`
- **Переменные окружения:** `NODE_VERSION=24`, `JWT_SECRET` *(сгенерированный секрет)*, `GENERATOR_MODE=mock`, `COOKIE_SAMESITE=none`, `COOKIE_SECURE=true`, `CORS_ORIGIN=https://vsevolodkirichuk.github.io`, `SEED_DEMO=true`, `SERVE_STATIC=true`.

Из-за лимита памяти Free-тарифа (512 МБ) на Render включён `GENERATOR_MODE=mock`; диск эфемерный (SQLite пересоздаётся при редеплое/перезапуске, демо-пользователь добавляется заново), а после 15 минут простоя инстанс засыпает (перед проверкой удобно открыть `/api/health`).

---

## Тестирование

### 1. Unit- и компонентные тесты frontend (Vitest + React Testing Library — 60 тестов)

```bash
cd frontend
npm test
npm run typecheck
npm run lint
```

### 2. Компонентные и визуальные тесты (Storybook 8 + Playwright screenshots — 12 снимков для 4 UI-компонентов)

Истории описаны для `Button`, `Field` (`TextField` / `SelectField`), `Segmented` и `StatusBadge` (`frontend/src/components/ui/*.stories.tsx`).

```bash
cd frontend
npm run storybook           # интерактивный просмотр на http://localhost:6006
npm run build-storybook     # сборка storybook-static/
npm run test:visual         # сравнение скриншотов с эталонами в e2e/__screenshots__/
```

### 3. Интеграционные тесты backend API (Vitest + Fastify `inject` + WebSocket — 7 сценариев)

Каждый тест создаёт изолированный временный файл SQLite и временный каталог хранилища в `os.tmpdir()` — production-БД не затрагивается. Проверяются health/samples, авторизация (`httpOnly`-cookie, 409, 401, logout), полный CRUD с загрузкой STEP, выдачей PDF/SVG/layers и удалением файлов, изоляция разных пользователей, коды валидации (413, 415, 422) и 404, кэш по SHA-1, сохранность данных после перезапуска БД и WebSocket `/ws/drawings/:id`.

```bash
cd backend
npm test
```

### 4. End-to-end-тесты (Playwright — 2 сквозных сценария)

Playwright автоматически поднимает собранный backend (`backend/dist/index.js`) с временной БД и собранным `frontend/dist`, после чего в реальном Chromium проходит регистрацию, загрузку STEP, построение по WebSocket, редактирование с проверкой истории, перезагрузку страницы (подтверждая запись в SQLite), удаление с подтверждением, а также вход в демо-аккаунт, ошибку пароля и фильтрацию.

```bash
cd backend && npm run build
cd ../frontend && BASE_PATH=/app/ npm run build
npx playwright install chromium   # один раз
npm run test:e2e
```

---

## Функция повышенной сложности

В основной пользовательский сценарий встроены сразу три взаимосвязанных механизма:

1. **Загрузка и серверная обработка CAD-файлов (STEP/IGES):** файлы сохраняются по SHA-1 содержимого и обрабатываются в изолированном дочернем процессе Python (`worker/run_sheetgen.py`, `sheetgen` на базе OpenCASCADE) в «чистом» веб-режиме с основной надписью из формы, ограничением времени (90 с), автоматическим повтором в полигональном HLR-режиме (`--poly`), генерацией превью (`<= 2000 px`), векторных PDF и SVG, сводки слоёв и кэшированием по `(part_sha1, params_hash)`.
2. **Обновление прогресса по WebSocket:** воркер печатает JSON Lines при смене стадии (`views → dimensions → layout → render`), сервер сохраняет состояние в SQLite и мгновенно рассылает обновлённый объект чертежа подписчикам `WS /ws/drawings/:id`; на клиенте `useDrawingSocket` автоматически переключается на polling при обрыве соединения.
3. **Авторизация и разграничение доступа:** `scrypt`-хеширование паролей, JWT в `httpOnly`-cookie и проверка владельца `user_id` во всех репозиториях и при WebSocket-рукопожатии.

---

## Обоснование ключевых технических решений

- **Node.js + Fastify + TypeScript** — быстрый типизированный REST API с нативной поддержкой плагинов (`@fastify/cors`, `@fastify/cookie`, `@fastify/jwt`, `@fastify/multipart`, `@fastify/websocket`) и чётким разделением `routes → services → repositories`.
- **SQLite (`node:sqlite`)** — реляционная БД с транзакциями, внешними ключами и WAL-режимом без отдельного сервера БД и без нативной компиляции (`node-gyp`), идеально подходящая для автономного запуска и изолированных интеграционных тестов.
- **Изолированный subprocess для Python `sheetgen`** — вычисления OpenCASCADE нельзя прервать внутри одного процесса и на битой геометрии возможен аварийный выход; отдельный процесс с `SIGKILL` по таймауту и повтором `--poly` защищает веб-сервер от зависаний и падений.
- **DI через `thunk.extraArgument` в Redux Toolkit** — переход этапа 3 → этап 4 свелся к добавлению `httpApi.ts` и замене одной строки в `frontend/src/api/index.ts`, при этом все существующие unit-тесты с мок-API продолжили работать без изменений.
- **Vitest вместо Jest** — совместимое с Jest API при едином конфиге с Vite (`vite.config.ts`), мгновенной поддержке TypeScript/ESM и CSS Modules.
- **`SERVE_STATIC=true`** — позволяет на одном URL (Render, локальный запуск или Cloudflare Tunnel) раздавать и интерфейс, и API/WebSocket без проблем с cross-site cookies, сохраняя при этом отдельный деплой статики на GitHub Pages.

## Лицензии и шрифты

Шрифты osifont (LGPL 3.0 с исключением для шрифтов) и IBM Plex Sans (OFL 1.1). Модели GrabCAD в публичный репозиторий не включены; в корне лежит синтетический `flange_test.step`, созданный OpenCASCADE.
