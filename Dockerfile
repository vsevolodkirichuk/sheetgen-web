# Full-stack образ Sheetgen Web: Node.js 24 (Fastify + SQLite) + Python 3.11 (sheetgen / OpenCASCADE)
FROM node:24-bookworm-slim AS frontend-build
WORKDIR /src/frontend
ARG BASE_PATH=/app/
ARG VITE_API_URL=
ENV BASE_PATH=${BASE_PATH}
ENV VITE_API_URL=${VITE_API_URL}
COPY frontend/package*.json ./
RUN npm ci
COPY frontend/ ./
RUN npm run build

FROM node:24-bookworm-slim AS backend-build
WORKDIR /src/backend
COPY backend/package*.json ./
RUN npm ci
COPY backend/ ./
RUN npm run build

FROM python:3.11-slim-bookworm
WORKDIR /app

# Системные библиотеки для OpenCASCADE (cadquery-ocp) и шрифтов + Node.js 24
RUN apt-get update && apt-get install -y --no-install-recommends \
    curl ca-certificates gnupg libgl1 libglu1-mesa libxrender1 libxext6 libsm6 libice6 libx11-6 libfontconfig1 \
    && curl -fsSL https://deb.nodesource.com/setup_24.x | bash - \
    && apt-get install -y --no-install-recommends nodejs \
    && rm -rf /var/lib/apt/lists/*

# Python-зависимости для генерации чертежей (без opencv/pymupdf, не нужных в вебе)
RUN pip install --no-cache-dir \
    cadquery-ocp==7.8.1.1.post1 \
    fonttools==4.65.0 \
    matplotlib==3.11.2 \
    numpy==2.4.6 \
    pillow==12.3.0 \
    shapely==2.1.2

COPY backend/package*.json ./backend/
RUN cd backend && npm ci --omit=dev
COPY --from=backend-build /src/backend/dist ./backend/dist
COPY --from=frontend-build /src/frontend/dist ./frontend/dist
COPY landing ./landing
COPY docs ./docs
COPY worker ./worker

ENV HOST=0.0.0.0 \
    PORT=3001 \
    DATABASE_PATH=/app/backend/data/sheetgen.db \
    STORAGE_DIR=/app/backend/data/storage \
    PYTHON_BIN=python3 \
    WORKER_SCRIPT=/app/worker/run_sheetgen.py \
    GENERATOR_MODE=python \
    SERVE_STATIC=true \
    FRONTEND_DIST_DIR=/app/frontend/dist \
    LANDING_DIR=/app/landing \
    DOCS_DIR=/app/docs \
    PYTHONIOENCODING=utf-8

EXPOSE 3001
VOLUME ["/app/backend/data"]

CMD ["node", "backend/dist/index.js"]
