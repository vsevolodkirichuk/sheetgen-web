import type { FastifyInstance } from 'fastify';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { afterEach, describe, expect, it } from 'vitest';
import WebSocket from 'ws';
import { buildApp, DEMO_CREDENTIALS } from './app.js';
import type { AppConfig } from './config.js';
import type { Drawing, DrawingParams, LayersSummary, Part, User } from './domain/types.js';

const PARAMS: DrawingParams = {
  standard: 'GOST',
  sheet: 'A3',
  orientation: 'landscape',
  outputs: ['png', 'pdf', 'svg'],
  titleBlock: {
    name: 'Фланец нажимной',
    designation: 'SGW.01.001',
    material: 'steel45',
    developer: 'Киричук',
    organization: 'МФТИ',
  },
};

function multipartFile(filename: string, content: Buffer, field = 'file') {
  const boundary = '----sgwTestBoundary7MA4YWxkTrZu0gW';
  const head = Buffer.from(
    `--${boundary}\r\nContent-Disposition: form-data; name="${field}"; filename="${filename}"\r\nContent-Type: application/octet-stream\r\n\r\n`,
    'utf-8',
  );
  const tail = Buffer.from(`\r\n--${boundary}--\r\n`, 'utf-8');
  return {
    payload: Buffer.concat([head, content, tail]),
    headers: { 'content-type': `multipart/form-data; boundary=${boundary}` },
  };
}

function cookieHeader(res: { headers: Record<string, unknown> }): string {
  const raw = res.headers['set-cookie'];
  const list = Array.isArray(raw) ? raw : raw ? [String(raw)] : [];
  return list.map((c) => String(c).split(';')[0]).join('; ');
}

async function waitForFinal(app: FastifyInstance, id: string, cookie: string): Promise<Drawing> {
  for (let i = 0; i < 60; i += 1) {
    const res = await app.inject({ method: 'GET', url: `/api/drawings/${id}`, headers: { cookie } });
    const drawing = res.json<Drawing>();
    const last = drawing.jobs[drawing.jobs.length - 1];
    if (last && (last.status === 'ok' || last.status === 'error')) return drawing;
    await new Promise((r) => setTimeout(r, 20));
  }
  throw new Error('Timed out waiting for job to finish');
}

const tempDirs: string[] = [];
const apps: FastifyInstance[] = [];

function makeConfig(overrides: Partial<AppConfig> = {}): AppConfig {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'sgw-api-test-'));
  tempDirs.push(dir);
  return {
    host: '127.0.0.1',
    port: 0,
    databasePath: path.join(dir, 'test.db'),
    storageDir: path.join(dir, 'storage'),
    jwtSecret: 'test-secret-key-123456',
    cookieName: 'sgw_token',
    cookieSameSite: 'lax',
    cookieSecure: false,
    corsOrigins: ['http://localhost:5173'],
    generatorMode: 'mock',
    pythonBin: 'python3',
    workerScript: path.join(dir, 'unused.py'),
    sheetgenTimeoutMs: 5000,
    jobStepMs: 10,
    maxUploadBytes: 1024 * 1024,
    seedDemo: false,
    serveStatic: false,
    frontendDistDir: path.join(dir, 'dist'),
    landingDir: path.join(dir, 'landing'),
    docsDir: path.join(dir, 'docs'),
    ...overrides,
  };
}

async function createTestApp(overrides: Partial<AppConfig> = {}) {
  const config = makeConfig(overrides);
  const app = await buildApp(config);
  apps.push(app);
  return { app, config };
}

async function registerUser(app: FastifyInstance, email: string, password = 'secret123', name = 'Тест') {
  const res = await app.inject({
    method: 'POST',
    url: '/api/auth/register',
    payload: { email, password, name },
  });
  return { res, cookie: cookieHeader(res), user: res.json<{ user: User }>().user };
}

afterEach(async () => {
  while (apps.length > 0) {
    await apps.pop()!.close();
  }
  while (tempDirs.length > 0) {
    fs.rmSync(tempDirs.pop()!, { recursive: true, force: true });
  }
});

describe('API integration tests', () => {
  it('отдаёт healthcheck и каталог примеров без авторизации', async () => {
    const { app } = await createTestApp();
    const health = await app.inject({ method: 'GET', url: '/api/health' });
    expect(health.statusCode).toBe(200);
    expect(health.json()).toMatchObject({ status: 'ok', generatorMode: 'mock', db: 'ok' });

    const samples = await app.inject({ method: 'GET', url: '/api/samples' });
    expect(samples.statusCode).toBe(200);
    expect(samples.json()).toHaveLength(13);
  });

  it('авторизация: register (httpOnly cookie), 409 на дубль, me, logout и login (401/200)', async () => {
    const { app } = await createTestApp();

    const unauth = await app.inject({ method: 'GET', url: '/api/drawings' });
    expect(unauth.statusCode).toBe(401);

    const reg = await registerUser(app, 'alice@example.com', 'pass1234', 'Алиса');
    expect(reg.res.statusCode).toBe(201);
    expect(String(reg.res.headers['set-cookie'])).toContain('HttpOnly');
    expect(reg.user.email).toBe('alice@example.com');

    const dup = await app.inject({
      method: 'POST',
      url: '/api/auth/register',
      payload: { email: 'ALICE@example.com', password: 'otherpassword', name: 'Дубль' },
    });
    expect(dup.statusCode).toBe(409);

    const me = await app.inject({ method: 'GET', url: '/api/auth/me', headers: { cookie: reg.cookie } });
    expect(me.statusCode).toBe(200);
    expect(me.json<{ user: User }>().user.name).toBe('Алиса');

    const logout = await app.inject({ method: 'POST', url: '/api/auth/logout', headers: { cookie: reg.cookie } });
    expect(logout.statusCode).toBe(200);
    const cleared = cookieHeader(logout);
    const meAfter = await app.inject({ method: 'GET', url: '/api/auth/me', headers: { cookie: cleared } });
    expect(meAfter.statusCode).toBe(401);

    const badLogin = await app.inject({
      method: 'POST',
      url: '/api/auth/login',
      payload: { email: 'alice@example.com', password: 'wrong' },
    });
    expect(badLogin.statusCode).toBe(401);
    expect(badLogin.json()).toMatchObject({
      status: 401,
      code: 'unauthorized',
      message: 'Неверный email или пароль.',
    });

    const okLogin = await app.inject({
      method: 'POST',
      url: '/api/auth/login',
      payload: { email: 'alice@example.com', password: 'pass1234' },
    });
    expect(okLogin.statusCode).toBe(200);
  });

  it('полный CRUD-цикл с загрузкой STEP, файлами, слоями, историей и удалением артефактов', async () => {
    const { app, config } = await createTestApp();
    const { cookie } = await registerUser(app, 'crud@example.com');

    const mp = multipartFile('flange.step', Buffer.from('ISO-10303-21;STEP-DATA;END-ISO-10303-21;'));
    const up = await app.inject({
      method: 'POST',
      url: '/api/parts',
      headers: { ...mp.headers, cookie },
      payload: mp.payload,
    });
    expect(up.statusCode).toBe(201);
    const part = up.json<Part>();
    expect(part.filename).toBe('flange.step');
    expect(part.sha1).toHaveLength(40);

    const created = await app.inject({
      method: 'POST',
      url: '/api/drawings',
      headers: { cookie },
      payload: { partId: part.id, params: PARAMS },
    });
    expect(created.statusCode).toBe(202);
    const drw = await waitForFinal(app, created.json<Drawing>().id, cookie);
    expect(drw.jobs[0].status).toBe('ok');
    expect(drw.jobs[0].result?.kind).toBe('generated');

    const list = await app.inject({
      method: 'GET',
      url: '/api/drawings?standard=GOST&q=%D1%84%D0%BB%D0%B0%D0%BD%D0%B5%D1%86',
      headers: { cookie },
    });
    expect(list.statusCode).toBe(200);
    expect(list.json<Drawing>()).toHaveLength(1);

    const pdf = await app.inject({
      method: 'GET',
      url: `/api/drawings/${drw.id}/files/sheet.pdf`,
      headers: { cookie },
    });
    expect(pdf.statusCode).toBe(200);
    expect(pdf.headers['content-type']).toContain('application/pdf');
    expect(pdf.body.startsWith('%PDF-1.4')).toBe(true);

    const svg = await app.inject({
      method: 'GET',
      url: `/api/drawings/${drw.id}/files/sheet.svg`,
      headers: { cookie },
    });
    expect(svg.statusCode).toBe(200);
    expect(svg.body).toContain('Фланец нажимной');

    const layers = await app.inject({
      method: 'GET',
      url: `/api/drawings/${drw.id}/layers`,
      headers: { cookie },
    });
    expect(layers.statusCode).toBe(200);
    expect(layers.json<LayersSummary>().totalPrimitives).toBeGreaterThan(0);

    const updated = await app.inject({
      method: 'PATCH',
      url: `/api/drawings/${drw.id}`,
      headers: { cookie },
      payload: { params: { ...PARAMS, standard: 'ISO' } },
    });
    expect(updated.statusCode).toBe(202);
    const drw2 = await waitForFinal(app, drw.id, cookie);
    expect(drw2.jobs).toHaveLength(2);
    expect(drw2.params.standard).toBe('ISO');

    const jobDir = path.join(config.storageDir, 'jobs', drw2.jobs[0].id);
    expect(fs.existsSync(jobDir)).toBe(true);

    const del = await app.inject({
      method: 'DELETE',
      url: `/api/drawings/${drw.id}`,
      headers: { cookie },
    });
    expect(del.statusCode).toBe(204);
    expect(fs.existsSync(jobDir)).toBe(false);

    const after = await app.inject({
      method: 'GET',
      url: `/api/drawings/${drw.id}`,
      headers: { cookie },
    });
    expect(after.statusCode).toBe(404);
  });

  it('изолирует чертежи разных пользователей', async () => {
    const { app } = await createTestApp();
    const alice = await registerUser(app, 'a@example.com');
    const bob = await registerUser(app, 'b@example.com');

    const partRes = await app.inject({
      method: 'POST',
      url: '/api/parts',
      headers: { cookie: alice.cookie },
      payload: { sampleId: 'flange-demo' },
    });
    const drwRes = await app.inject({
      method: 'POST',
      url: '/api/drawings',
      headers: { cookie: alice.cookie },
      payload: { partId: partRes.json<Part>().id, params: PARAMS },
    });
    const id = drwRes.json<Drawing>().id;

    expect((await app.inject({ method: 'GET', url: `/api/drawings/${id}`, headers: { cookie: bob.cookie } })).statusCode).toBe(404);
    expect((await app.inject({ method: 'DELETE', url: `/api/drawings/${id}`, headers: { cookie: bob.cookie } })).statusCode).toBe(404);
    expect((await app.inject({ method: 'GET', url: '/api/drawings', headers: { cookie: bob.cookie } })).json()).toEqual([]);
  });

  it('возвращает корректные коды ошибок валидации (415, 422, 413) и 404', async () => {
    const { app } = await createTestApp({ maxUploadBytes: 64 });
    const { cookie } = await registerUser(app, 'val@example.com');

    const badExt = multipartFile('mesh.stl', Buffer.from('solid'));
    const r415 = await app.inject({ method: 'POST', url: '/api/parts', headers: { ...badExt.headers, cookie }, payload: badExt.payload });
    expect(r415.statusCode).toBe(415);

    const empty = multipartFile('empty.step', Buffer.alloc(0));
    const rEmpty = await app.inject({ method: 'POST', url: '/api/parts', headers: { ...empty.headers, cookie }, payload: empty.payload });
    expect(rEmpty.statusCode).toBe(422);

    const huge = multipartFile('huge.step', Buffer.alloc(128, 65));
    const r413 = await app.inject({ method: 'POST', url: '/api/parts', headers: { ...huge.headers, cookie }, payload: huge.payload });
    expect(r413.statusCode).toBe(413);

    const sampleRes = await app.inject({
      method: 'POST',
      url: '/api/parts',
      headers: { cookie },
      payload: { sampleId: 's8_r904_1_56' },
    });
    const partId = sampleRes.json<Part>().id;
    const r422 = await app.inject({
      method: 'POST',
      url: '/api/drawings',
      headers: { cookie },
      payload: {
        partId,
        params: { ...PARAMS, outputs: [], titleBlock: { ...PARAMS.titleBlock, name: '' } },
      },
    });
    expect(r422.statusCode).toBe(422);
    expect(r422.json().fieldErrors).toMatchObject({ outputs: expect.any(String), name: expect.any(String) });

    const wrongStd = await app.inject({
      method: 'POST',
      url: '/api/drawings',
      headers: { cookie },
      payload: { partId, params: { ...PARAMS, standard: 'GOST' } },
    });
    expect(wrongStd.statusCode).toBe(422);
    expect(wrongStd.json().fieldErrors.standard).toContain('ISO');

    const r404 = await app.inject({ method: 'GET', url: '/api/drawings/nonexistent', headers: { cookie } });
    expect(r404.statusCode).toBe(404);
  });

  it('кэширует повторное построение по (sha1, params) и сохраняет данные после перезапуска БД', async () => {
    const config = makeConfig({ seedDemo: true });
    const app1 = await buildApp(config);

    const login = await app1.inject({
      method: 'POST',
      url: '/api/auth/login',
      payload: { email: DEMO_CREDENTIALS.email, password: DEMO_CREDENTIALS.password },
    });
    expect(login.statusCode).toBe(200);
    const cookie = cookieHeader(login);
    const seeded = await app1.inject({ method: 'GET', url: '/api/drawings', headers: { cookie } });
    expect(seeded.json<Drawing[]>()).toHaveLength(3);

    const body = Buffer.from('ISO-10303-21;CACHE-TEST;END-ISO-10303-21;');
    const mp1 = multipartFile('part.step', body);
    const p1 = (await app1.inject({ method: 'POST', url: '/api/parts', headers: { ...mp1.headers, cookie }, payload: mp1.payload })).json<Part>();
    const d1Res = await app1.inject({ method: 'POST', url: '/api/drawings', headers: { cookie }, payload: { partId: p1.id, params: PARAMS } });
    await waitForFinal(app1, d1Res.json<Drawing>().id, cookie);

    const mp2 = multipartFile('part-copy.step', body);
    const p2 = (await app1.inject({ method: 'POST', url: '/api/parts', headers: { ...mp2.headers, cookie }, payload: mp2.payload })).json<Part>();
    expect(p2.sha1).toBe(p1.sha1);
    const d2 = (await app1.inject({ method: 'POST', url: '/api/drawings', headers: { cookie }, payload: { partId: p2.id, params: PARAMS } })).json<Drawing>();
    expect(d2.jobs[0].status).toBe('ok');
    expect(d2.jobs[0].result?.cached).toBe(true);

    await app1.close();

    // Перезапускаем приложение с тем же файлом SQLite
    const app2 = await buildApp(config);
    apps.push(app2);
    const afterRestart = await app2.inject({ method: 'GET', url: '/api/drawings', headers: { cookie } });
    expect(afterRestart.statusCode).toBe(200);
    expect(afterRestart.json<Drawing[]>()).toHaveLength(5);
  });

  it('отправляет обновления прогресса через WebSocket /ws/drawings/:id', async () => {
    const { app } = await createTestApp({ jobStepMs: 35 });
    const address = await app.listen({ host: '127.0.0.1', port: 0 });
    const wsBase = address.replace('http://', 'ws://');

    const { cookie } = await registerUser(app, 'ws@example.com');
    const mp = multipartFile('ws.step', Buffer.from('ISO-10303-21;WS;END-ISO-10303-21;'));
    const part = (await app.inject({ method: 'POST', url: '/api/parts', headers: { ...mp.headers, cookie }, payload: mp.payload })).json<Part>();
    const drw = (await app.inject({ method: 'POST', url: '/api/drawings', headers: { cookie }, payload: { partId: part.id, params: PARAMS } })).json<Drawing>();

    const statuses: string[] = [];
    await new Promise<void>((resolve, reject) => {
      const ws = new WebSocket(`${wsBase}/ws/drawings/${drw.id}`, { headers: { cookie } });
      const timer = setTimeout(() => reject(new Error('WS timeout')), 5000);
      ws.on('message', (raw) => {
        const msg = JSON.parse(raw.toString()) as { type: string; drawing: Drawing };
        const st = msg.drawing.jobs[0]?.status;
        if (st) statuses.push(st);
        if (st === 'ok') {
          clearTimeout(timer);
          ws.close();
          resolve();
        }
      });
      ws.on('error', reject);
    });
    expect(statuses[statuses.length - 1]).toBe('ok');

    // Неавторизованное подключение отклоняется
    const closeCode = await new Promise<number>((resolve) => {
      const ws = new WebSocket(`${wsBase}/ws/drawings/${drw.id}`);
      ws.on('close', (code) => resolve(code));
    });
    expect(closeCode).toBe(4401);
  });
});
