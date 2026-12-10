import type { FastifyInstance } from 'fastify';
import { SAMPLES } from '../domain/samples.js';

export function registerSampleRoutes(app: FastifyInstance): void {
  app.get('/api/samples', async () => SAMPLES);
}
