import crypto from 'node:crypto';
import fs from 'node:fs';
import path from 'node:path';
import type { AppConfig } from '../config.js';
import { sampleById } from '../domain/samples.js';
import type { Part } from '../domain/types.js';
import { fileExtension, samplePartSchema, validateUploadedFile } from '../domain/validation.js';
import { badValidation, notFound } from '../errors.js';
import { mapPart, type PartRepository } from '../repositories/partRepository.js';

const uid = (prefix: string) => `${prefix}_${crypto.randomBytes(8).toString('hex')}`;

export class PartService {
  constructor(
    private readonly parts: PartRepository,
    private readonly config: AppConfig,
  ) {}

  saveUpload(userId: string, filename: string, content: Buffer): Part {
    const safeBase = path.basename(filename || 'model');
    const problem = validateUploadedFile(safeBase, content.length, this.config.maxUploadBytes);
    if (problem) {
      throw badValidation(problem.message, { file: problem.message }, problem.status);
    }
    const sha1 = crypto.createHash('sha1').update(content).digest('hex');
    const ext = fileExtension(safeBase);
    const partsDir = path.join(this.config.storageDir, 'parts');
    fs.mkdirSync(partsDir, { recursive: true });
    const storagePath = path.join(partsDir, `${sha1}.${ext}`);
    if (!fs.existsSync(storagePath)) {
      fs.writeFileSync(storagePath, content);
    }

    const row = this.parts.create({
      id: uid('part'),
      user_id: userId,
      source: 'upload',
      filename: safeBase,
      size_bytes: content.length,
      sha1,
      sample_id: null,
      storage_path: storagePath,
      created_at: new Date().toISOString(),
    });
    return mapPart(row);
  }

  createFromSample(userId: string, raw: unknown): Part {
    const parsed = samplePartSchema.safeParse(raw);
    if (!parsed.success) {
      throw badValidation('Выберите деталь из примеров.', { sample: 'Выберите деталь из примеров.' });
    }
    const sample = sampleById(parsed.data.sampleId);
    if (!sample) throw notFound('Такой детали нет в примерах.');
    const row = this.parts.create({
      id: uid('part'),
      user_id: userId,
      source: 'sample',
      filename: `${sample.id}.step`,
      size_bytes: Math.round(sample.stepMb * 1024 * 1024),
      sha1: `sample:${sample.id}`,
      sample_id: sample.id,
      storage_path: null,
      created_at: new Date().toISOString(),
    });
    return mapPart(row);
  }
}
