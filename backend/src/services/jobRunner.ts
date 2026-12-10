import { spawn, type ChildProcess } from 'node:child_process';
import fs from 'node:fs';
import path from 'node:path';
import type { AppConfig } from '../config.js';
import { buildSimplePdf, writeMockArtifacts } from '../domain/mockFiles.js';
import {
  FLANGE_VOLUME_CM3,
  massKg,
  materialById,
  ORIENTATION_LABEL,
  SHEET_ORDER,
} from '../domain/reference.js';
import { sampleById } from '../domain/samples.js';
import type {
  DrawingParams,
  JobError,
  JobStage,
  Part,
  SheetResult,
} from '../domain/types.js';
import type { DrawingRepository } from '../repositories/drawingRepository.js';
import type { JobEvents } from './jobEvents.js';

interface WorkerDone {
  ok: boolean;
  result?: SheetResult;
  error?: JobError;
}

const VALID_STAGES: readonly JobStage[] = ['queued', 'views', 'dimensions', 'layout', 'render'];
const sleep = (ms: number) => new Promise((resolve) => setTimeout(resolve, ms));

export function buildSampleOutcome(
  sampleId: string,
  params: DrawingParams,
  outDir: string,
): { ok: true; result: SheetResult } | { ok: false; error: JobError } {
  const sample = sampleById(sampleId);
  if (!sample) {
    return { ok: false, error: { code: 'load', message: 'Такой детали нет в примерах.' } };
  }
  if (sample.failure) {
    return {
      ok: false,
      error: { code: 'geometry', message: sample.failure.message, detail: sample.failure.detail },
    };
  }
  const notes: string[] = [];
  if (params.sheet !== 'auto' && params.sheet !== sample.sheet) {
    const wanted = SHEET_ORDER.indexOf(params.sheet);
    const got = SHEET_ORDER.indexOf(sample.sheet);
    notes.push(
      got > wanted
        ? `На ${params.sheet} виды с размерами не помещаются — лист построен на ${sample.sheet}.`
        : `Деталь поместилась на меньший формат — лист построен на ${sample.sheet}.`,
    );
  }
  if (params.orientation !== 'auto' && params.orientation !== sample.orientation) {
    notes.push(`Ориентация выбрана по раскладке видов: ${ORIENTATION_LABEL[sample.orientation]}.`);
  }
  if (sample.kind === 'raster') {
    notes.push(
      'Основная надпись на этом листе — исходная из архива; свои STEP-модели и фланец получают штамп из формы.',
    );
  }

  const mass =
    sample.kind === 'vector'
      ? massKg(FLANGE_VOLUME_CM3, materialById(params.titleBlock.material).density)
      : null;

  if (sample.kind === 'vector') {
    fs.mkdirSync(outDir, { recursive: true });
    fs.writeFileSync(
      path.join(outDir, 'sheet.pdf'),
      buildSimplePdf([
        `Sheetgen Web - ${params.titleBlock.name}`,
        `Designation: ${params.titleBlock.designation || '-'}`,
        `Standard: ${params.standard} | Sheet: ${sample.sheet} | Scale: ${sample.scale}`,
        `Material: ${materialById(params.titleBlock.material).label} | Mass: ${mass ?? '-'} kg`,
        `Developer: ${params.titleBlock.developer || '-'} | Organization: ${params.titleBlock.organization || '-'}`,
      ]),
    );
  }

  return {
    ok: true,
    result: {
      kind: sample.kind,
      sampleId: sample.id,
      sheet: sample.sheet,
      orientation: sample.orientation,
      scale: sample.scale,
      views: sample.views,
      dimensions: sample.dimensions,
      massKg: mass,
      totalSeconds: sample.seconds,
      availableFormats: sample.kind === 'vector' ? ['png', 'pdf', 'svg'] : ['png'],
      hasLayers: sample.kind === 'vector',
      notes,
    },
  };
}

export class JobRunner {
  private readonly activeChildren = new Set<ChildProcess>();
  private readonly pendingTasks = new Set<Promise<void>>();
  private closed = false;

  constructor(
    private readonly drawings: DrawingRepository,
    private readonly events: JobEvents,
    private readonly config: AppConfig,
  ) {}

  enqueue(input: {
    drawingId: string;
    jobId: string;
    part: Part;
    partStoragePath: string | null;
    params: DrawingParams;
    outDir: string;
  }): void {
    if (this.closed) return;
    const task = this.run(input)
      .catch(() => {
        /* Ошибка уже зафиксирована в БД внутри run() */
      })
      .finally(() => {
        this.pendingTasks.delete(task);
      });
    this.pendingTasks.add(task);
  }

  async shutdown(): Promise<void> {
    this.closed = true;
    for (const child of this.activeChildren) {
      child.kill('SIGKILL');
    }
    this.activeChildren.clear();
    await Promise.allSettled(this.pendingTasks);
  }

  private emitDrawing(drawingId: string): void {
    const found = this.drawings.findById(drawingId);
    if (found) this.events.publish(found.drawing);
  }

  private async advanceStage(drawingId: string, jobId: string, stage: JobStage, attempt?: number, poly?: boolean): Promise<boolean> {
    if (this.closed) return false;
    const updated = this.drawings.updateJobState(jobId, drawingId, {
      status: stage === 'queued' ? 'queued' : 'running',
      stage,
      attempt,
      poly,
      ...(stage === 'views' ? { startedAt: new Date().toISOString() } : {}),
    });
    if (updated) this.emitDrawing(drawingId);
    return updated;
  }

  private async finish(drawingId: string, jobId: string, outcome: WorkerDone, finalStage: JobStage, attempt: number, poly: boolean): Promise<void> {
    if (this.closed) return;
    const finishedAt = new Date().toISOString();
    const updated = outcome.ok && outcome.result
      ? this.drawings.updateJobState(jobId, drawingId, {
          status: 'ok',
          stage: 'render',
          attempt,
          poly,
          result: outcome.result,
          finishedAt,
        })
      : this.drawings.updateJobState(jobId, drawingId, {
          status: 'error',
          stage: finalStage,
          attempt,
          poly,
          error: outcome.error ?? { code: 'geometry', message: 'Не удалось построить чертёж.' },
          finishedAt,
        });
    if (updated) this.emitDrawing(drawingId);
  }

  private async run(input: {
    drawingId: string;
    jobId: string;
    part: Part;
    partStoragePath: string | null;
    params: DrawingParams;
    outDir: string;
  }): Promise<void> {
    const { drawingId, jobId, part, partStoragePath, params, outDir } = input;
    const stepMs = this.config.jobStepMs;

    if (part.source === 'sample' && part.sampleId) {
      const outcome = buildSampleOutcome(part.sampleId, params, outDir);
      const stages: JobStage[] = outcome.ok
        ? ['views', 'dimensions', 'layout', 'render']
        : ['views', 'dimensions'];
      for (const stage of stages) {
        if (stepMs > 0) await sleep(stepMs);
        if (!(await this.advanceStage(drawingId, jobId, stage, 1, false))) return;
      }
      if (stepMs > 0) await sleep(stepMs);
      await this.finish(drawingId, jobId, outcome, outcome.ok ? 'render' : 'dimensions', 1, false);
      return;
    }

    if (this.config.generatorMode === 'python' && partStoragePath && fs.existsSync(partStoragePath)) {
      await this.advanceStage(drawingId, jobId, 'views', 1, false);
      const first = await this.runPythonWorker(partStoragePath, outDir, params, false, (stage) => {
        void this.advanceStage(drawingId, jobId, stage, 1, false);
      });
      if (first.ok || first.error?.code === 'load' || this.closed) {
        await this.finish(drawingId, jobId, first, 'dimensions', 1, false);
        return;
      }
      // Автоматический повтор в упрощённом полигональном режиме (как заявлено на защите идеи)
      fs.rmSync(outDir, { recursive: true, force: true });
      await this.advanceStage(drawingId, jobId, 'views', 2, true);
      const retry = await this.runPythonWorker(partStoragePath, outDir, params, true, (stage) => {
        void this.advanceStage(drawingId, jobId, stage, 2, true);
      });
      await this.finish(drawingId, jobId, retry, 'dimensions', 2, true);
      return;
    }

    // Mock-режим для лёгких CI-прогонов и окружений без OpenCASCADE
    const failsAssembly = part.filename.toLowerCase().includes('fail_assembly');
    const stages: JobStage[] = failsAssembly
      ? ['views']
      : ['views', 'dimensions', 'layout', 'render'];
    for (const stage of stages) {
      if (stepMs > 0) await sleep(stepMs);
      if (!(await this.advanceStage(drawingId, jobId, stage, 1, false))) return;
    }
    if (stepMs > 0) await sleep(stepMs);
    if (failsAssembly) {
      await this.finish(
        drawingId,
        jobId,
        {
          ok: false,
          error: {
            code: 'load',
            message: 'Загрузите одну деталь, а не сборку: в файле обнаружено несколько твёрдых тел.',
            detail: 'LoadError: тел в файле: 3, нужно ровно одно',
          },
        },
        'views',
        1,
        false,
      );
      return;
    }
    const sheet = params.sheet === 'auto' ? 'A3' : params.sheet;
    const orientation = params.orientation === 'auto' ? 'landscape' : params.orientation;
    const mass = massKg(FLANGE_VOLUME_CM3, materialById(params.titleBlock.material).density);
    writeMockArtifacts(outDir, part.filename, params, mass, sheet);
    await this.finish(
      drawingId,
      jobId,
      {
        ok: true,
        result: {
          kind: 'generated',
          profile: params.standard === 'GOST' ? 'gost_kompas' : params.standard === 'ISO' ? 'iso_inventor' : 'asme_inventor_mm',
          sheet,
          orientation,
          scale: '1:1',
          views: 2,
          dimensions: 8,
          massKg: mass,
          totalSeconds: 0.4,
          availableFormats: ['png', 'pdf', 'svg'],
          hasLayers: true,
          notes: ['Сервер запущен в режиме GENERATOR_MODE=mock (без OpenCASCADE).'],
        },
      },
      'render',
      1,
      false,
    );
  }

  private runPythonWorker(
    stepPath: string,
    outDir: string,
    params: DrawingParams,
    poly: boolean,
    onStage: (stage: JobStage) => void,
  ): Promise<WorkerDone> {
    return new Promise((resolve) => {
      const args = [
        this.config.workerScript,
        '--step',
        stepPath,
        '--out',
        outDir,
        '--params-json',
        JSON.stringify(params),
        ...(poly ? ['--poly'] : []),
      ];
      const child = spawn(this.config.pythonBin, args, {
        stdio: ['ignore', 'pipe', 'pipe'],
        env: { ...process.env, PYTHONIOENCODING: 'utf-8' },
      });
      this.activeChildren.add(child);

      let stdoutBuf = '';
      let stderrBuf = '';
      let donePayload: WorkerDone | null = null;
      let timedOut = false;

      const timer = setTimeout(() => {
        timedOut = true;
        child.kill('SIGKILL');
      }, this.config.sheetgenTimeoutMs);

      child.stdout.setEncoding('utf-8');
      child.stdout.on('data', (chunk: string) => {
        stdoutBuf += chunk;
        const lines = stdoutBuf.split('\n');
        stdoutBuf = lines.pop() ?? '';
        for (const line of lines) {
          const trimmed = line.trim();
          if (!trimmed.startsWith('{')) continue;
          try {
            const msg = JSON.parse(trimmed) as {
              event?: string;
              stage?: JobStage;
              ok?: boolean;
              result?: SheetResult;
              error?: JobError;
            };
            if (msg.event === 'stage' && msg.stage && VALID_STAGES.includes(msg.stage)) {
              onStage(msg.stage);
            } else if (msg.event === 'done') {
              donePayload = { ok: Boolean(msg.ok), result: msg.result, error: msg.error };
            }
          } catch {
            /* пропускаем служебный вывод OpenCASCADE */
          }
        }
      });

      child.stderr.setEncoding('utf-8');
      child.stderr.on('data', (chunk: string) => {
        stderrBuf = (stderrBuf + chunk).slice(-1500);
      });

      child.on('error', (err) => {
        clearTimeout(timer);
        this.activeChildren.delete(child);
        resolve({
          ok: false,
          error: {
            code: 'geometry',
            message: 'Не удалось запустить воркер генерации чертежей.',
            detail: err.message,
          },
        });
      });

      child.on('close', (code) => {
        clearTimeout(timer);
        this.activeChildren.delete(child);
        if (timedOut) {
          resolve({
            ok: false,
            error: {
              code: 'timeout',
              message: 'Деталь слишком сложная: построение превысило лимит времени.',
              detail: `Worker timeout after ${this.config.sheetgenTimeoutMs} ms`,
            },
          });
          return;
        }
        if (donePayload) {
          resolve(donePayload);
          return;
        }
        resolve({
          ok: false,
          error: {
            code: 'geometry',
            message: 'Генератор завершился неожиданно. Попробуйте другую деталь.',
            detail: stderrBuf.trim() || `Exit code ${code ?? 'null'}`,
          },
        });
      });
    });
  }
}
