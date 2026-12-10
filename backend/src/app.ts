import cookie from '@fastify/cookie';
import cors from '@fastify/cors';
import jwt from '@fastify/jwt';
import multipart from '@fastify/multipart';
import fastifyStatic from '@fastify/static';
import websocket from '@fastify/websocket';
import Fastify, { type FastifyError, type FastifyInstance } from 'fastify';
import fs from 'node:fs';
import path from 'node:path';
import type { AppConfig } from './config.js';
import { openDatabase } from './db/database.js';
import { AppError } from './errors.js';
import { makeRequireAuth } from './middleware/auth.js';
import { DrawingRepository } from './repositories/drawingRepository.js';
import { PartRepository } from './repositories/partRepository.js';
import { UserRepository } from './repositories/userRepository.js';
import { registerAuthRoutes } from './routes/authRoutes.js';
import { registerDrawingRoutes } from './routes/drawingRoutes.js';
import { registerHealthRoutes } from './routes/healthRoutes.js';
import { registerPartRoutes } from './routes/partRoutes.js';
import { registerSampleRoutes } from './routes/sampleRoutes.js';
import { registerWsRoutes } from './routes/wsRoutes.js';
import { AuthService } from './services/authService.js';
import { DrawingService } from './services/drawingService.js';
import { JobEvents } from './services/jobEvents.js';
import { JobRunner } from './services/jobRunner.js';
import { PartService } from './services/partService.js';

export const DEMO_CREDENTIALS = {
  email: 'demo@sheetgen.local',
  password: 'demo1234',
  name: 'Всеволод Киричук',
};

export async function buildApp(
  config: AppConfig,
  opts: { logger?: boolean } = {},
): Promise<FastifyInstance> {
  fs.mkdirSync(config.storageDir, { recursive: true });
  const db = openDatabase(config.databasePath);

  const userRepo = new UserRepository(db);
  const partRepo = new PartRepository(db);
  const drawingRepo = new DrawingRepository(db);
  const events = new JobEvents();
  const runner = new JobRunner(drawingRepo, events, config);

  const authService = new AuthService(userRepo);
  const partService = new PartService(partRepo, config);
  const drawingService = new DrawingService(drawingRepo, partRepo, runner, config);

  if (config.seedDemo) {
    const { user, created } = authService.ensureDemoUser(
      DEMO_CREDENTIALS.email,
      DEMO_CREDENTIALS.password,
      DEMO_CREDENTIALS.name,
    );
    if (created) {
      drawingService.seedForUser(user.id);
    }
  }

  const app = Fastify({ logger: opts.logger ?? false });

  await app.register(cors, {
    origin: (origin, cb) => {
      if (!origin || config.corsOrigins.includes('*') || config.corsOrigins.includes(origin)) {
        cb(null, true);
        return;
      }
      cb(null, false);
    },
    credentials: true,
    methods: ['GET', 'POST', 'PATCH', 'PUT', 'DELETE', 'OPTIONS'],
  });

  await app.register(cookie);
  await app.register(jwt, {
    secret: config.jwtSecret,
    cookie: { cookieName: config.cookieName, signed: false },
  });
  await app.register(multipart, {
    limits: { files: 1, fileSize: config.maxUploadBytes },
  });
  await app.register(websocket);

  app.setErrorHandler((error: FastifyError | AppError, _request, reply) => {
    if (error instanceof AppError) {
      return reply.code(error.status).send(error.toJSON());
    }
    if ('code' in error && error.code === 'FST_REQ_FILE_TOO_LARGE') {
      const msg = 'Файл больше 30 МБ. Загрузите модель одной детали.';
      return reply.code(413).send({
        status: 413,
        code: 'validation',
        message: msg,
        fieldErrors: { file: msg },
      });
    }
    if ('statusCode' in error && error.statusCode && error.statusCode < 500) {
      return reply.code(error.statusCode).send({
        status: error.statusCode,
        code: 'validation',
        message: error.message || 'Некорректный запрос.',
      });
    }
    app.log.error(error);
    return reply.code(500).send({
      status: 500,
      code: 'server',
      message: 'Внутренняя ошибка сервера. Попробуйте позже.',
    });
  });

  const requireAuth = makeRequireAuth(authService);

  registerHealthRoutes(app, config);
  registerAuthRoutes(app, authService, requireAuth, config);
  registerSampleRoutes(app);
  registerPartRoutes(app, partService, requireAuth);
  registerDrawingRoutes(app, drawingService, requireAuth);
  registerWsRoutes(app, authService, drawingService, events);

  if (config.serveStatic) {
    if (fs.existsSync(config.frontendDistDir)) {
      await app.register(fastifyStatic, {
        root: config.frontendDistDir,
        prefix: '/app/',
      });
      app.get('/app', async (_req, reply) => reply.redirect('/app/'));
    }
    if (fs.existsSync(config.docsDir)) {
      await app.register(fastifyStatic, {
        root: config.docsDir,
        prefix: '/docs/',
        decorateReply: false,
      });
    }
    if (fs.existsSync(config.landingDir)) {
      await app.register(fastifyStatic, {
        root: config.landingDir,
        prefix: '/',
        decorateReply: false,
      });
    }
  }

  app.setNotFoundHandler((request, reply) => {
    const urlPath = request.url.split('?')[0];
    if (
      config.serveStatic &&
      request.method === 'GET' &&
      (urlPath === '/app' || urlPath.startsWith('/app/')) &&
      fs.existsSync(path.join(config.frontendDistDir, 'index.html'))
    ) {
      reply.type('text/html; charset=utf-8');
      return reply.send(fs.readFileSync(path.join(config.frontendDistDir, 'index.html')));
    }
    return reply.code(404).send({
      status: 404,
      code: 'not_found',
      message: 'Маршрут не найден.',
    });
  });

  app.addHook('onClose', async () => {
    await runner.shutdown();
    db.close();
  });

  return app;
}
