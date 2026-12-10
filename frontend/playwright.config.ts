import { defineConfig } from '@playwright/test';
import os from 'node:os';
import path from 'node:path';

const port = 3109;
const tmpRoot = path.join(os.tmpdir(), `sgw-e2e-${process.pid}`);

export default defineConfig({
  testDir: './e2e',
  testMatch: /app\.spec\.ts/,
  timeout: 30_000,
  retries: 0,
  use: {
    baseURL: `http://127.0.0.1:${port}/app/`,
    viewport: { width: 1280, height: 800 },
  },
  webServer: {
    command: 'node ../backend/dist/index.js',
    url: `http://127.0.0.1:${port}/api/health`,
    reuseExistingServer: false,
    timeout: 20_000,
    env: {
      HOST: '127.0.0.1',
      PORT: String(port),
      DATABASE_PATH: path.join(tmpRoot, 'e2e.db'),
      STORAGE_DIR: path.join(tmpRoot, 'storage'),
      JWT_SECRET: 'e2e-test-jwt-secret-value',
      COOKIE_SAMESITE: 'lax',
      COOKIE_SECURE: 'false',
      GENERATOR_MODE: 'mock',
      JOB_STEP_MS: '40',
      SEED_DEMO: 'true',
      SERVE_STATIC: 'true',
      FRONTEND_DIST_DIR: path.resolve('dist'),
      LANDING_DIR: path.resolve('../landing'),
      DOCS_DIR: path.resolve('../docs'),
    },
  },
});
