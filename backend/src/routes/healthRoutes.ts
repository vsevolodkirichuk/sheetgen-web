import type { FastifyInstance } from 'fastify';
import type { AppConfig } from '../config.js';

export function registerHealthRoutes(app: FastifyInstance, config: AppConfig): void {
  app.get('/api/health', async () => ({
    status: 'ok',
    generatorMode: config.generatorMode,
    db: 'ok',
    timestamp: new Date().toISOString(),
  }));
}
