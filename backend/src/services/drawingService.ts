import crypto from 'node:crypto';
import fs from 'node:fs';
import path from 'node:path';
import type { AppConfig } from '../config.js';
import type { Drawing, DrawingParams, LayersSummary, SheetResult } from '../domain/types.js';
import {
  createDrawingSchema,
  updateDrawingSchema,
  validateSampleStandard,
  zodFieldErrors,
} from '../domain/validation.js';
import { badValidation, conflict, notFound } from '../errors.js';
import type { DrawingRepository, JobRow } from '../repositories/drawingRepository.js';
import { mapPart, type PartRepository } from '../repositories/partRepository.js';
import { buildSampleOutcome, type JobRunner } from './jobRunner.js';

const uid = (prefix: string) => `${prefix}_${crypto.randomBytes(8).toString('hex')}`;

const ALLOWED_FILES: Record<string, { contentType: string; download: boolean }> = {
  'preview.png': { contentType: 'image/png', download: false },
  'sheet.png': { contentType: 'image/png', download: true },
  'sheet.pdf': { contentType: 'application/pdf', download: true },
  'sheet.svg': { contentType: 'image/svg+xml; charset=utf-8', download: true },
};

function hashParams(params: DrawingParams, mode: string): string {
  const canonical = JSON.stringify({
    mode,
    standard: params.standard,
    sheet: params.sheet,
    orientation: params.orientation,
    outputs: [...params.outputs].sort(),
    titleBlock: params.titleBlock,
  });
  return crypto.createHash('sha1').update(canonical).digest('hex');
}

function copyIfExists(srcDir: string | null, destDir: string): boolean {
  if (!srcDir || !fs.existsSync(srcDir)) return false;
  fs.mkdirSync(destDir, { recursive: true });
  for (const name of [...Object.keys(ALLOWED_FILES), 'layers.json', 'meta.json']) {
    const src = path.join(srcDir, name);
    if (fs.existsSync(src)) fs.copyFileSync(src, path.join(destDir, name));
  }
  return true;
}

export interface ListQuery {
  q?: string;
  standard?: string;
  status?: string;
  sort?: string;
}

export class DrawingService {
  constructor(
    private readonly drawings: DrawingRepository,
    private readonly parts: PartRepository,
    private readonly runner: JobRunner,
    private readonly config: AppConfig,
  ) {}

  list(userId: string, query: ListQuery = {}): Drawing[] {
    let items = this.drawings.listByUser(userId);
    const norm = (s: string) => s.toLowerCase().replace(/ё/g, 'е').trim();
    if (query.q && norm(query.q)) {
      const q = norm(query.q);
      items = items.filter((d) => {
        const tb = d.params.titleBlock;
        return [tb.name, tb.designation, d.part.filename].some((s) => norm(s).includes(q));
      });
    }
    if (query.standard && query.standard !== 'all') {
      items = items.filter((d) => d.params.standard === query.standard);
    }
    if (query.status && query.status !== 'all') {
      items = items.filter((d) => {
        const st = d.jobs[d.jobs.length - 1]?.status;
        if (query.status === 'ready') return st === 'ok';
        if (query.status === 'error') return st === 'error';
        if (query.status === 'in_progress') return st === 'queued' || st === 'running';
        return true;
      });
    }
    if (query.sort === 'oldest') {
      items = [...items].sort((a, b) => a.createdAt.localeCompare(b.createdAt));
    } else if (query.sort === 'name') {
      items = [...items].sort((a, b) =>
        a.params.titleBlock.name.localeCompare(b.params.titleBlock.name, 'ru'),
      );
    }
    return items;
  }

  getById(userId: string, id: string): Drawing {
    const found = this.drawings.findByIdForUser(id, userId);
    if (!found) throw notFound('Чертёж не найден: возможно, его удалили.');
    return found;
  }

  private buildJobRecord(
    drawingId: string,
    partSource: 'upload' | 'sample',
    partSha1: string,
    params: DrawingParams,
    nowIso: string,
  ): { job: JobRow; outDir: string; fromCache: boolean } {
    const jobId = uid('job');
    const outDir = path.join(this.config.storageDir, 'jobs', jobId);
    const paramsHash = hashParams(params, this.config.generatorMode);

    if (partSource === 'upload') {
      const cached = this.drawings.findCachedJob(partSha1, paramsHash);
      if (cached && cached.result_json && copyIfExists(cached.storage_dir, outDir)) {
        const prev = JSON.parse(cached.result_json) as SheetResult;
        const result: SheetResult = { ...prev, cached: true, totalSeconds: 0.01 };
        return {
          fromCache: true,
          outDir,
          job: {
            id: jobId,
            drawing_id: drawingId,
            part_sha1: partSha1,
            params_hash: paramsHash,
            params_json: JSON.stringify(params),
            status: 'ok',
            stage: 'render',
            attempt: 1,
            poly: cached.poly,
            result_json: JSON.stringify(result),
            error_json: null,
            storage_dir: outDir,
            created_at: nowIso,
            started_at: nowIso,
            finished_at: nowIso,
          },
        };
      }
    }

    return {
      fromCache: false,
      outDir,
      job: {
        id: jobId,
        drawing_id: drawingId,
        part_sha1: partSha1,
        params_hash: paramsHash,
        params_json: JSON.stringify(params),
        status: 'queued',
        stage: 'queued',
        attempt: 1,
        poly: 0,
        result_json: null,
        error_json: null,
        storage_dir: outDir,
        created_at: nowIso,
        started_at: null,
        finished_at: null,
      },
    };
  }

  create(userId: string, raw: unknown): Drawing {
    const parsed = createDrawingSchema.safeParse(raw);
    if (!parsed.success) {
      throw badValidation('Проверьте поля формы.', zodFieldErrors(parsed.error));
    }
    const { partId, params } = parsed.data;
    const partRow = this.parts.findByIdForUser(partId, userId);
    if (!partRow) throw notFound('Модель не найдена. Загрузите её заново.');

    const sampleErr = validateSampleStandard(partRow.source, partRow.sample_id ?? undefined, params);
    if (Object.keys(sampleErr).length > 0) {
      throw badValidation('Проверьте поля формы.', sampleErr);
    }

    const drawingId = uid('drw');
    const nowIso = new Date().toISOString();
    const { job, outDir, fromCache } = this.buildJobRecord(
      drawingId,
      partRow.source,
      partRow.sha1,
      params,
      nowIso,
    );
    this.drawings.createWithJob({
      id: drawingId,
      userId,
      partId: partRow.id,
      params,
      createdAt: nowIso,
      job,
    });
    if (!fromCache) {
      this.runner.enqueue({
        drawingId,
        jobId: job.id,
        part: mapPart(partRow),
        partStoragePath: partRow.storage_path,
        params,
        outDir,
      });
    }
    return this.getById(userId, drawingId);
  }

  update(userId: string, id: string, raw: unknown): Drawing {
    const existing = this.drawings.findByIdForUser(id, userId);
    if (!existing) throw notFound('Чертёж не найден: возможно, его удалили.');

    const parsed = updateDrawingSchema.safeParse(raw);
    if (!parsed.success) {
      throw badValidation('Проверьте поля формы.', zodFieldErrors(parsed.error));
    }
    const { params } = parsed.data;
    const sampleErr = validateSampleStandard(existing.part.source, existing.part.sampleId, params);
    if (Object.keys(sampleErr).length > 0) {
      throw badValidation('Проверьте поля формы.', sampleErr);
    }

    const partRow = this.parts.findByIdForUser(existing.part.id, userId);
    const nowIso = new Date().toISOString();
    const { job, outDir, fromCache } = this.buildJobRecord(
      id,
      existing.part.source,
      existing.part.sha1,
      params,
      nowIso,
    );
    this.drawings.updateWithJob(id, params, nowIso, job);
    if (!fromCache) {
      this.runner.enqueue({
        drawingId: id,
        jobId: job.id,
        part: existing.part,
        partStoragePath: partRow?.storage_path ?? null,
        params,
        outDir,
      });
    }
    return this.getById(userId, id);
  }

  remove(userId: string, id: string): void {
    const { deleted, jobDirs } = this.drawings.deleteForUser(id, userId);
    if (!deleted) throw notFound('Чертёж уже удалён.');
    for (const dir of jobDirs) {
      fs.rmSync(dir, { recursive: true, force: true });
    }
  }

  resolveFile(
    userId: string,
    drawingId: string,
    name: string,
    jobId?: string,
  ): { filePath: string; contentType: string; download: boolean } {
    const meta = ALLOWED_FILES[name];
    if (!meta) throw notFound('Запрошенный файл не найден.');
    this.getById(userId, drawingId);
    const job = this.drawings.findJobForDrawing(drawingId, jobId);
    if (!job || !job.storage_dir) throw notFound('Файлы построения ещё не готовы.');
    const filePath = path.join(job.storage_dir, name);
    if (!fs.existsSync(filePath)) throw notFound(`Файл ${name} недоступен для этого построения.`);
    return { filePath, contentType: meta.contentType, download: meta.download };
  }

  getLayers(userId: string, drawingId: string, jobId?: string): LayersSummary {
    this.getById(userId, drawingId);
    const job = this.drawings.findJobForDrawing(drawingId, jobId);
    if (!job || job.status === 'queued' || job.status === 'running') {
      throw conflict('Построение ещё выполняется: слои появятся после завершения.');
    }
    if (!job.storage_dir) throw notFound('Данные о слоях для этого чертежа отсутствуют.');
    const layersPath = path.join(job.storage_dir, 'layers.json');
    if (!fs.existsSync(layersPath)) throw notFound('Данные о слоях для этого чертежа отсутствуют.');
    return JSON.parse(fs.readFileSync(layersPath, 'utf-8')) as LayersSummary;
  }

  seedForUser(userId: string): void {
    const now = Date.now();
    const day = 24 * 3600 * 1000;
    const baseTitle = { material: 'steel45' as const, developer: 'Киричук', organization: 'МФТИ' };
    const items: { sampleId: string; sizeBytes: number; params: DrawingParams; ageMs: number }[] = [
      {
        sampleId: 'flange-demo',
        sizeBytes: 52_428,
        ageMs: 2 * day,
        params: {
          standard: 'GOST',
          sheet: 'auto',
          orientation: 'auto',
          outputs: ['png', 'pdf', 'svg'],
          titleBlock: { ...baseTitle, name: 'Фланец', designation: 'SGW.01.001' },
        },
      },
      {
        sampleId: 's8_r904_1_56',
        sizeBytes: 1_751_122,
        ageMs: 1.2 * day,
        params: {
          standard: 'ISO',
          sheet: 'A2',
          orientation: 'auto',
          outputs: ['png', 'pdf'],
          titleBlock: { ...baseTitle, name: 'Втулка', designation: 'SGW.02.004' },
        },
      },
      {
        sampleId: 's2_r904_2_159',
        sizeBytes: 1_625_293,
        ageMs: 0.3 * day,
        params: {
          standard: 'GOST',
          sheet: 'auto',
          orientation: 'auto',
          outputs: ['pdf'],
          titleBlock: { ...baseTitle, name: 'Корпус редуктора', designation: 'SGW.03.010' },
        },
      },
    ];

    for (const item of items) {
      const createdAt = new Date(now - item.ageMs).toISOString();
      const partId = uid('part');
      const drawingId = uid('drw');
      const jobId = uid('job');
      const outDir = path.join(this.config.storageDir, 'jobs', jobId);
      const outcome = buildSampleOutcome(item.sampleId, item.params, outDir);
      this.parts.create({
        id: partId,
        user_id: userId,
        source: 'sample',
        filename: `${item.sampleId}.step`,
        size_bytes: item.sizeBytes,
        sha1: `sample:${item.sampleId}`,
        sample_id: item.sampleId,
        storage_path: null,
        created_at: createdAt,
      });
      this.drawings.createWithJob({
        id: drawingId,
        userId,
        partId,
        params: item.params,
        createdAt,
        job: {
          id: jobId,
          drawing_id: drawingId,
          part_sha1: `sample:${item.sampleId}`,
          params_hash: hashParams(item.params, this.config.generatorMode),
          params_json: JSON.stringify(item.params),
          status: outcome.ok ? 'ok' : 'error',
          stage: outcome.ok ? 'render' : 'dimensions',
          attempt: 1,
          poly: 0,
          result_json: outcome.ok ? JSON.stringify(outcome.result) : null,
          error_json: outcome.ok ? null : JSON.stringify(outcome.error),
          storage_dir: outDir,
          created_at: createdAt,
          started_at: createdAt,
          finished_at: createdAt,
        },
      });
    }
  }
}
