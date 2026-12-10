import type { DatabaseSync } from 'node:sqlite';
import type { Part, PartSource } from '../domain/types.js';

export interface PartRow {
  id: string;
  user_id: string;
  source: PartSource;
  filename: string;
  size_bytes: number;
  sha1: string;
  sample_id: string | null;
  storage_path: string | null;
  created_at: string;
}

export const mapPart = (row: PartRow): Part => ({
  id: row.id,
  source: row.source,
  filename: row.filename,
  sizeBytes: row.size_bytes,
  sha1: row.sha1,
  ...(row.sample_id ? { sampleId: row.sample_id } : {}),
  createdAt: row.created_at,
});

export class PartRepository {
  constructor(private readonly db: DatabaseSync) {}

  findByIdForUser(id: string, userId: string): PartRow | undefined {
    return this.db
      .prepare(
        `SELECT id, user_id, source, filename, size_bytes, sha1, sample_id, storage_path, created_at
         FROM parts WHERE id = ? AND user_id = ?`,
      )
      .get(id, userId) as PartRow | undefined;
  }

  findUploadBySha1(userId: string, sha1: string): PartRow | undefined {
    return this.db
      .prepare(
        `SELECT id, user_id, source, filename, size_bytes, sha1, sample_id, storage_path, created_at
         FROM parts WHERE user_id = ? AND source = 'upload' AND sha1 = ?
         ORDER BY created_at DESC LIMIT 1`,
      )
      .get(userId, sha1) as PartRow | undefined;
  }

  create(row: PartRow): PartRow {
    this.db
      .prepare(
        `INSERT INTO parts (id, user_id, source, filename, size_bytes, sha1, sample_id, storage_path, created_at)
         VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)`,
      )
      .run(
        row.id,
        row.user_id,
        row.source,
        row.filename,
        row.size_bytes,
        row.sha1,
        row.sample_id,
        row.storage_path,
        row.created_at,
      );
    return row;
  }
}
