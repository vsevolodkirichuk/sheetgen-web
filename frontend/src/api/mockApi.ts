import { deriveJobProgress, isFinal } from '../domain/job';
import { generateSheet } from '../domain/mockGenerator';
import { SAMPLES, sampleById } from '../domain/samples';
import {
  hasErrors,
  validateModelFile,
  validateParams,
  validateSampleStandard,
} from '../domain/validation';
import type {
  ApiError,
  CreateDrawingInput,
  Drawing,
  DrawingParams,
  GenerationJob,
  Part,
  UpdateDrawingInput,
} from '../domain/types';
import type { DrawingsApi } from './types';

/**
 * Мок-сервер: хранит данные в localStorage, отвечает с задержкой, умеет имитировать
 * сбой сети. Задача построения «идёт» по таймлайну из domain/job.ts — состояние
 * пересчитывается при каждом чтении, как если бы его обновлял воркер на сервере.
 */

export interface MockStorage {
  getItem(key: string): string | null;
  setItem(key: string, value: string): void;
  removeItem(key: string): void;
}

interface Db {
  version: 1;
  parts: Part[];
  drawings: Drawing[];
}

export interface MockApiOptions {
  storage?: MockStorage;
  /** Задержка ответа, мс. В тестах — 0. */
  latency?: number;
  now?: () => number;
  /** Ускорение таймлайна построения (тесты). */
  speed?: number;
  seed?: boolean;
}

export const DB_KEY = 'sgw.mock.db.v1';
export const FAIL_KEY = 'sgw.mock.failNetwork';

const memoryStorage = (): MockStorage => {
  const map = new Map<string, string>();
  return {
    getItem: (k) => map.get(k) ?? null,
    setItem: (k, v) => void map.set(k, v),
    removeItem: (k) => void map.delete(k),
  };
};

const uid = (prefix: string) =>
  `${prefix}_${Date.now().toString(36)}${Math.random().toString(36).slice(2, 7)}`;

const err = (
  status: number,
  code: ApiError['code'],
  message: string,
  fieldErrors?: ApiError['fieldErrors'],
): ApiError => ({
  status,
  code,
  message,
  ...(fieldErrors ? { fieldErrors } : {}),
});

const DEFAULT_TITLE = {
  designation: '',
  material: 'steel45' as const,
  developer: 'Киричук',
  organization: 'МФТИ',
};

function seedDb(now: number): Db {
  const day = 24 * 3600 * 1000;
  const mk = (
    sampleId: string,
    params: Omit<DrawingParams, 'titleBlock'> & { name: string; designation: string },
    ageMs: number,
  ): { part: Part; drawing: Drawing } => {
    const created = new Date(now - ageMs).toISOString();
    const sample = sampleById(sampleId)!;
    const part: Part = {
      id: uid('part'),
      source: 'sample',
      filename: `${sampleId}.step`,
      sizeBytes: Math.round(sample.stepMb * 1024 * 1024),
      sampleId,
      createdAt: created,
    };
    const full: DrawingParams = {
      standard: params.standard,
      sheet: params.sheet,
      orientation: params.orientation,
      outputs: params.outputs,
      titleBlock: { ...DEFAULT_TITLE, name: params.name, designation: params.designation },
    };
    const outcome = generateSheet(part, full);
    const job: GenerationJob = {
      id: uid('job'),
      status: outcome.ok ? 'ok' : 'error',
      stage: outcome.ok ? 'render' : 'dimensions',
      createdAt: created,
      finishedAt: created,
      params: full,
      ...(outcome.ok ? { result: outcome.result } : { error: outcome.error }),
    };
    return {
      part,
      drawing: {
        id: uid('drw'),
        part,
        params: full,
        jobs: [job],
        createdAt: created,
        updatedAt: created,
      },
    };
  };
  const rows = [
    mk(
      'flange-demo',
      {
        standard: 'GOST',
        sheet: 'auto',
        orientation: 'auto',
        outputs: ['png', 'svg'],
        name: 'Фланец',
        designation: 'SGW.01.001',
      },
      2 * day,
    ),
    mk(
      's8_r904_1_56',
      {
        standard: 'ISO',
        sheet: 'A2',
        orientation: 'auto',
        outputs: ['png', 'pdf'],
        name: 'Втулка',
        designation: 'SGW.02.004',
      },
      1.2 * day,
    ),
    mk(
      's2_r904_2_159',
      {
        standard: 'GOST',
        sheet: 'auto',
        orientation: 'auto',
        outputs: ['pdf'],
        name: 'Корпус редуктора',
        designation: 'SGW.03.010',
      },
      0.3 * day,
    ),
  ];
  return { version: 1, parts: rows.map((r) => r.part), drawings: rows.map((r) => r.drawing) };
}

export function createMockApi(options: MockApiOptions = {}): DrawingsApi & {
  reset(): void;
  setNetworkFailure(on: boolean): void;
} {
  const storage =
    options.storage ?? (typeof localStorage !== 'undefined' ? localStorage : memoryStorage());
  const latency = options.latency ?? 450;
  const now = options.now ?? (() => Date.now());
  const speed = options.speed ?? 1;
  const seed = options.seed ?? true;

  const load = (): Db => {
    try {
      const raw = storage.getItem(DB_KEY);
      if (raw) {
        const db = JSON.parse(raw) as Db;
        if (db.version === 1) return db;
      }
    } catch {
      /* испорченные данные — начинаем заново */
    }
    const fresh: Db = seed ? seedDb(now()) : { version: 1, parts: [], drawings: [] };
    save(fresh);
    return fresh;
  };
  const save = (db: Db) => {
    try {
      storage.setItem(DB_KEY, JSON.stringify(db));
    } catch {
      /* хранилище недоступно — работаем в памяти до перезагрузки */
    }
  };

  const respond = async <T>(fn: () => T): Promise<T> => {
    if (latency > 0) await new Promise((r) => setTimeout(r, latency * (0.7 + Math.random() * 0.6)));
    if (storage.getItem(FAIL_KEY) === '1') {
      throw err(0, 'network', 'Сервер не отвечает. Проверьте подключение и попробуйте ещё раз.');
    }
    // structuredClone: наружу отдаём копию, как это сделал бы настоящий HTTP-ответ
    return structuredClone(fn());
  };

  /** Продвигает незавершённые задачи по таймлайну и сохраняет итог. */
  const advance = (drawing: Drawing): boolean => {
    const job = drawing.jobs[drawing.jobs.length - 1];
    if (!job || isFinal(job.status)) return false;
    const outcome = generateSheet(drawing.part, job.params);
    const p = deriveJobProgress(now() - Date.parse(job.createdAt), !outcome.ok, speed);
    job.status = p.status;
    job.stage = p.stage;
    if (isFinal(p.status)) {
      job.finishedAt = new Date(now()).toISOString();
      if (outcome.ok) job.result = outcome.result;
      else job.error = outcome.error;
      drawing.updatedAt = job.finishedAt;
    }
    return true;
  };

  const newJob = (params: DrawingParams): GenerationJob => ({
    id: uid('job'),
    status: 'queued',
    stage: 'queued',
    createdAt: new Date(now()).toISOString(),
    params,
  });

  const checkParams = (part: Part, params: DrawingParams) => {
    const fieldErrors = {
      ...validateParams(params),
      ...validateSampleStandard(part.source, part.sampleId, params),
    };
    if (hasErrors(fieldErrors)) {
      throw err(422, 'validation', 'Проверьте поля формы.', fieldErrors);
    }
  };

  return {
    getHealth: () =>
      respond(() => ({
        status: 'ok' as const,
        generatorMode: 'mock' as const,
        db: 'ok' as const,
        timestamp: new Date(now()).toISOString(),
      })),

    getMe: () =>
      respond(() => ({
        id: 'usr_demo',
        email: 'demo@sheetgen.local',
        name: 'Демо-пользователь',
        createdAt: new Date(now()).toISOString(),
      })),

    register: ({ email, name }) =>
      respond(() => ({
        id: uid('usr'),
        email,
        name,
        createdAt: new Date(now()).toISOString(),
      })),

    login: ({ email }) =>
      respond(() => ({
        id: 'usr_demo',
        email,
        name: 'Демо-пользователь',
        createdAt: new Date(now()).toISOString(),
      })),

    logout: () => respond(() => undefined),

    listSamples: () => respond(() => SAMPLES),

    uploadPart: (file) =>
      respond(() => {
        const problem = validateModelFile(file);
        if (problem)
          throw err(problem.includes('30 МБ') ? 413 : 415, 'validation', problem, {
            file: problem,
          });
        const db = load();
        const part: Part = {
          id: uid('part'),
          source: 'upload',
          filename: file.name,
          sizeBytes: file.size,
          createdAt: new Date(now()).toISOString(),
        };
        db.parts.push(part);
        save(db);
        return part;
      }),

    partFromSample: (sampleId) =>
      respond(() => {
        const sample = sampleById(sampleId);
        if (!sample) throw err(404, 'not_found', 'Такой детали нет в примерах.');
        const db = load();
        const part: Part = {
          id: uid('part'),
          source: 'sample',
          filename: `${sampleId}.step`,
          sizeBytes: Math.round(sample.stepMb * 1024 * 1024),
          sampleId,
          createdAt: new Date(now()).toISOString(),
        };
        db.parts.push(part);
        save(db);
        return part;
      }),

    listDrawings: () =>
      respond(() => {
        const db = load();
        const changed = db.drawings.map((d) => advance(d)).some(Boolean);
        if (changed) save(db);
        return db.drawings;
      }),

    getDrawing: (id) =>
      respond(() => {
        const db = load();
        const drawing = db.drawings.find((d) => d.id === id);
        if (!drawing) throw err(404, 'not_found', 'Чертёж не найден: возможно, его удалили.');
        if (advance(drawing)) save(db);
        return drawing;
      }),

    createDrawing: ({ partId, params }: CreateDrawingInput) =>
      respond(() => {
        const db = load();
        const part = db.parts.find((p) => p.id === partId);
        if (!part) throw err(404, 'not_found', 'Модель не найдена. Загрузите её заново.');
        checkParams(part, params);
        const created = new Date(now()).toISOString();
        const drawing: Drawing = {
          id: uid('drw'),
          part,
          params,
          jobs: [newJob(params)],
          createdAt: created,
          updatedAt: created,
        };
        db.drawings.push(drawing);
        save(db);
        return drawing;
      }),

    updateDrawing: ({ id, params }: UpdateDrawingInput) =>
      respond(() => {
        const db = load();
        const drawing = db.drawings.find((d) => d.id === id);
        if (!drawing) throw err(404, 'not_found', 'Чертёж не найден: возможно, его удалили.');
        checkParams(drawing.part, params);
        drawing.params = params;
        drawing.jobs.push(newJob(params));
        drawing.updatedAt = new Date(now()).toISOString();
        save(db);
        return drawing;
      }),

    deleteDrawing: (id) =>
      respond(() => {
        const db = load();
        const index = db.drawings.findIndex((d) => d.id === id);
        if (index < 0) throw err(404, 'not_found', 'Чертёж уже удалён.');
        db.drawings.splice(index, 1);
        save(db);
      }),

    getLayers: () =>
      respond(() => {
        throw err(404, 'not_found', 'Слои недоступны в мок-режиме.');
      }),

    fileUrl: (drawingId, name, jobId) =>
      `/api/drawings/${drawingId}/files/${name}${jobId ? `?jobId=${jobId}` : ''}`,

    wsUrl: () => null,

    reset: () => {
      storage.removeItem(DB_KEY);
    },
    setNetworkFailure: (on) => {
      if (on) storage.setItem(FAIL_KEY, '1');
      else storage.removeItem(FAIL_KEY);
    },
  };
}

export type MockApi = ReturnType<typeof createMockApi>;
