import type { FastifyInstance, preHandlerHookHandler } from 'fastify';
import { badValidation } from '../errors.js';
import type { PartService } from '../services/partService.js';

export function registerPartRoutes(
  app: FastifyInstance,
  partService: PartService,
  requireAuth: preHandlerHookHandler,
): void {
  app.post('/api/parts', { preHandler: [requireAuth] }, async (request, reply) => {
    const userId = request.currentUser!.id;
    if (request.isMultipart()) {
      const file = await request.file();
      if (!file) throw badValidation('Выберите файл модели.', { file: 'Выберите файл модели.' });
      const buffer = await file.toBuffer();
      const part = partService.saveUpload(userId, file.filename, buffer);
      return reply.code(201).send(part);
    }
    const part = partService.createFromSample(userId, request.body);
    return reply.code(201).send(part);
  });

  app.post('/api/parts/sample', { preHandler: [requireAuth] }, async (request, reply) => {
    const part = partService.createFromSample(request.currentUser!.id, request.body);
    return reply.code(201).send(part);
  });
}
