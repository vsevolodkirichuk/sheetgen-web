import type { DatabaseSync } from 'node:sqlite';
import type {
  Drawing,
  DrawingParams,
  GenerationJob,
  JobError,
  JobStage,
  JobStatus,
  PartSource,
  SheetResult,
} from '../domain/types.js';
import { mapPart } from './partRepository.js';

interface DrawingJoinRow {
  d_id: string;
  d_user_id: string;
  d_params_json: string;
  d_created_at: string;
  d_updated_at: string;
  p_id: string;
  p_user_id: string;
  p_source: PartSource;
  p_filename: string;
  p_size_bytes: number;
  p_sha1: string;
  p_sample_id: string | null;
  p_storage_path: string | null;
  p_created_at: string;
}

export interface JobRow {
  id: string;
  drawing_id: string;
  part_sha1: string;
  params_hash: string;
  params_json: string;
  status: JobStatus;
  stage: JobStage;
  attempt: number;
  poly: number;
  result_json: string | null;
  error_json: string | null;
  storage_dir: string | null;
  created_at: string;
  started_at: string | null;
  finished_at: string | null;
}

const mapJob = (row: JobRow): GenerationJob => ({
  id: row.id,
  status: row.status,
  stage: row.stage,
  attempt: row.attempt,
  poly: Boolean(row.poly),
  createdAt: row.created_at,
  ...(row.started_at ? { startedAt: row.started_at } : {}),
  ...(row.finished_at ? { finishedAt: row.finished_at } : {}),
  params: JSON.parse(row.params_json) as DrawingParams,
  ...(row.result_json ? { result: JSON.parse(row.result_json) as SheetResult } : {}),
  ...(row.error_json ? { error: JSON.parse(row.error_json) as JobError } : {}),
});

const SELECT_DRAWING_SQL = `
  SELECT
    d.id AS d_id, d.user_id AS d_user_id, d.params_json AS d_params_json,
    d.created_at AS d_created_at, d.updated_at AS d_updated_at,
    p.id AS p_id, p.user_id AS p_user_id, p.source AS p_source,
    p.filename AS p_filename, p.size_bytes AS p_size_bytes, p.sha1 AS p_sha1,
    p.sample_id AS p_sample_id, p.storage_path AS p_storage_path, p.created_at AS p_created_at
  FROM drawings d
  JOIN parts p ON p.id = d.part_id
`;

export class DrawingRepository {
  constructor(private readonly db: DatabaseSync) {}

  private hydrate(rows: DrawingJoinRow[]): Drawing[] {
    if (rows.length === 0) return [];
    const ids = rows.map((r) => r.d_id);
    const placeholders = ids.map(() => '?').join(',');
    const jobRows = this.db
      .prepare(
        `SELECT * FROM generation_jobs WHERE drawing_id IN (${placeholders}) ORDER BY rowid ASC`,
      )
      .all(...ids) as unknown as JobRow[];

    const byDrawing = new Map<string, GenerationJob[]>();
    for (const jr of jobRows) {
      const list = byDrawing.get(jr.drawing_id) ?? [];
      list.push(mapJob(jr));
      byDrawing.set(jr.drawing_id, list);
    }

    return rows.map((r) => ({
      id: r.d_id,
      part: mapPart({
        id: r.p_id,
        user_id: r.p_user_id,
        source: r.p_source,
        filename: r.p_filename,
        size_bytes: r.p_size_bytes,
        sha1: r.p_sha1,
        sample_id: r.p_sample_id,
        storage_path: r.p_storage_path,
        created_at: r.p_created_at,
      }),
      params: JSON.parse(r.d_params_json) as DrawingParams,
      jobs: byDrawing.get(r.d_id) ?? [],
      createdAt: r.d_created_at,
      updatedAt: r.d_updated_at,
    }));
  }

  listByUser(userId: string): Drawing[] {
    const rows = this.db
      .prepare(`${SELECT_DRAWING_SQL} WHERE d.user_id = ? ORDER BY d.created_at DESC`)
      .all(userId) as unknown as DrawingJoinRow[];
    return this.hydrate(rows);
  }

  findByIdForUser(id: string, userId: string): Drawing | undefined {
    const row = this.db
      .prepare(`${SELECT_DRAWING_SQL} WHERE d.id = ? AND d.user_id = ?`)
      .get(id, userId) as unknown as DrawingJoinRow | undefined;
    return row ? this.hydrate([row])[0] : undefined;
  }

  findById(id: string): { drawing: Drawing; userId: string; partStoragePath: string | null } | undefined {
    const row = this.db
      .prepare(`${SELECT_DRAWING_SQL} WHERE d.id = ?`)
      .get(id) as unknown as DrawingJoinRow | undefined;
    if (!row) return undefined;
    return {
      drawing: this.hydrate([row])[0],
      userId: row.d_user_id,
      partStoragePath: row.p_storage_path,
    };
  }

  createWithJob(input: {
    id: string;
    userId: string;
    partId: string;
    params: DrawingParams;
    createdAt: string;
    job: JobRow;
  }): void {
    this.db.exec('BEGIN');
    try {
      this.db
        .prepare(
          `INSERT INTO drawings (id, user_id, part_id, params_json, created_at, updated_at)
           VALUES (?, ?, ?, ?, ?, ?)`,
        )
        .run(
          input.id,
          input.userId,
          input.partId,
          JSON.stringify(input.params),
          input.createdAt,
          input.createdAt,
        );
      this.insertJob(input.job);
      this.db.exec('COMMIT');
    } catch (e) {
      this.db.exec('ROLLBACK');
      throw e;
    }
  }

  updateWithJob(id: string, params: DrawingParams, updatedAt: string, job: JobRow): void {
    this.db.exec('BEGIN');
    try {
      this.db
        .prepare('UPDATE drawings SET params_json = ?, updated_at = ? WHERE id = ?')
        .run(JSON.stringify(params), updatedAt, id);
      this.insertJob(job);
      this.db.exec('COMMIT');
    } catch (e) {
      this.db.exec('ROLLBACK');
      throw e;
    }
  }

  insertJob(job: JobRow): void {
    this.db
      .prepare(
        `INSERT INTO generation_jobs
         (id, drawing_id, part_sha1, params_hash, params_json, status, stage, attempt, poly, result_json, error_json, storage_dir, created_at, started_at, finished_at)
         VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)`,
      )
      .run(
        job.id,
        job.drawing_id,
        job.part_sha1,
        job.params_hash,
        job.params_json,
        job.status,
        job.stage,
        job.attempt,
        job.poly,
        job.result_json,
        job.error_json,
        job.storage_dir,
        job.created_at,
        job.started_at,
        job.finished_at,
      );
  }

  updateJobState(
    jobId: string,
    drawingId: string,
    patch: {
      status: JobStatus;
      stage: JobStage;
      attempt?: number;
      poly?: boolean;
      result?: SheetResult;
      error?: JobError;
      startedAt?: string;
      finishedAt?: string;
    },
  ): boolean {
    const existing = this.db.prepare('SELECT id FROM generation_jobs WHERE id = ?').get(jobId);
    if (!existing) return false;
    this.db
      .prepare(
        `UPDATE generation_jobs
         SET status = ?,
             stage = ?,
             attempt = COALESCE(?, attempt),
             poly = COALESCE(?, poly),
             result_json = COALESCE(?, result_json),
             error_json = COALESCE(?, error_json),
             started_at = COALESCE(?, started_at),
             finished_at = COALESCE(?, finished_at)
         WHERE id = ?`,
      )
      .run(
        patch.status,
        patch.stage,
        patch.attempt ?? null,
        patch.poly === undefined ? null : patch.poly ? 1 : 0,
        patch.result ? JSON.stringify(patch.result) : null,
        patch.error ? JSON.stringify(patch.error) : null,
        patch.startedAt ?? null,
        patch.finishedAt ?? null,
        jobId,
      );
    if (patch.finishedAt) {
      this.db
        .prepare('UPDATE drawings SET updated_at = ? WHERE id = ?')
        .run(patch.finishedAt, drawingId);
    }
    return true;
  }

  findJobForDrawing(drawingId: string, jobId?: string): JobRow | undefined {
    if (jobId) {
      return this.db
        .prepare('SELECT * FROM generation_jobs WHERE id = ? AND drawing_id = ?')
        .get(jobId, drawingId) as unknown as JobRow | undefined;
    }
    return this.db
      .prepare('SELECT * FROM generation_jobs WHERE drawing_id = ? ORDER BY rowid DESC LIMIT 1')
      .get(drawingId) as unknown as JobRow | undefined;
  }

  findCachedJob(partSha1: string, paramsHash: string): JobRow | undefined {
    return this.db
      .prepare(
        `SELECT * FROM generation_jobs
         WHERE part_sha1 = ? AND params_hash = ? AND status = 'ok' AND result_json IS NOT NULL
         ORDER BY rowid DESC LIMIT 1`,
      )
      .get(partSha1, paramsHash) as unknown as JobRow | undefined;
  }

  deleteForUser(id: string, userId: string): { deleted: boolean; jobDirs: string[] } {
    const row = this.db
      .prepare('SELECT id FROM drawings WHERE id = ? AND user_id = ?')
      .get(id, userId);
    if (!row) return { deleted: false, jobDirs: [] };
    const jobs = this.db
      .prepare('SELECT storage_dir FROM generation_jobs WHERE drawing_id = ? AND storage_dir IS NOT NULL')
      .all(id) as unknown as { storage_dir: string }[];
    this.db.prepare('DELETE FROM drawings WHERE id = ? AND user_id = ?').run(id, userId);
    return { deleted: true, jobDirs: jobs.map((j) => j.storage_dir) };
  }
}
