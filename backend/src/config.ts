import 'dotenv/config';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const BACKEND_ROOT = path.resolve(__dirname, '..');

export type GeneratorMode = 'python' | 'mock';
export type CookieSameSite = 'lax' | 'none' | 'strict';

export interface AppConfig {
  host: string;
  port: number;
  databasePath: string;
  storageDir: string;
  jwtSecret: string;
  cookieName: string;
  cookieSameSite: CookieSameSite;
  cookieSecure: boolean;
  corsOrigins: string[];
  generatorMode: GeneratorMode;
  pythonBin: string;
  workerScript: string;
  sheetgenTimeoutMs: number;
  jobStepMs: number;
  maxUploadBytes: number;
  seedDemo: boolean;
  serveStatic: boolean;
  frontendDistDir: string;
  landingDir: string;
  docsDir: string;
}

const resolveFromRoot = (raw: string) => (path.isAbsolute(raw) ? raw : path.resolve(BACKEND_ROOT, raw));

export function loadConfig(env: NodeJS.ProcessEnv = process.env): AppConfig {
  const sameSiteRaw = (env.COOKIE_SAMESITE ?? 'lax').toLowerCase();
  const cookieSameSite: CookieSameSite =
    sameSiteRaw === 'none' || sameSiteRaw === 'strict' ? sameSiteRaw : 'lax';
  const cookieSecure = env.COOKIE_SECURE === 'true' || cookieSameSite === 'none';

  return {
    host: env.HOST ?? '0.0.0.0',
    port: Number(env.PORT ?? 3001),
    databasePath: resolveFromRoot(env.DATABASE_PATH ?? './data/sheetgen.db'),
    storageDir: resolveFromRoot(env.STORAGE_DIR ?? './data/storage'),
    jwtSecret: env.JWT_SECRET ?? 'dev-only-sheetgen-secret-change-in-prod',
    cookieName: env.COOKIE_NAME ?? 'sgw_token',
    cookieSameSite,
    cookieSecure,
    corsOrigins: (
      env.CORS_ORIGIN ??
      'http://localhost:5173,http://127.0.0.1:5173,https://vsevolodkirichuk.github.io'
    )
      .split(',')
      .map((s) => s.trim())
      .filter(Boolean),
    generatorMode: env.GENERATOR_MODE === 'mock' ? 'mock' : 'python',
    pythonBin: env.PYTHON_BIN ?? 'python3.11',
    workerScript: resolveFromRoot(env.WORKER_SCRIPT ?? '../worker/run_sheetgen.py'),
    sheetgenTimeoutMs: Number(env.SHEETGEN_TIMEOUT_MS ?? 90_000),
    jobStepMs: Number(env.JOB_STEP_MS ?? 250),
    maxUploadBytes: Number(env.MAX_UPLOAD_BYTES ?? 30 * 1024 * 1024),
    seedDemo: env.SEED_DEMO !== 'false',
    serveStatic: env.SERVE_STATIC === 'true',
    frontendDistDir: resolveFromRoot(env.FRONTEND_DIST_DIR ?? '../frontend/dist'),
    landingDir: resolveFromRoot(env.LANDING_DIR ?? '../landing'),
    docsDir: resolveFromRoot(env.DOCS_DIR ?? '../docs'),
  };
}
