import fs from 'node:fs';
import type { FastifyInstance, preHandlerHookHandler } from 'fastify';
import type { DrawingService, ListQuery } from '../services/drawingService.js';

export function registerDrawingRoutes(
  app: FastifyInstance,
  drawingService: DrawingService,
  requireAuth: preHandlerHookHandler,
): void {
  app.get<{ Querystring: ListQuery }>(
    '/api/drawings',
    { preHandler: [requireAuth] },
    async (request) => {
      return drawingService.list(request.currentUser!.id, request.query);
    },
  );

  app.post('/api/drawings', { preHandler: [requireAuth] }, async (request, reply) => {
    const drawing = drawingService.create(request.currentUser!.id, request.body);
    return reply.code(202).send(drawing);
  });

  app.get<{ Params: { id: string } }>(
    '/api/drawings/:id',
    { preHandler: [requireAuth] },
    async (request) => {
      return drawingService.getById(request.currentUser!.id, request.params.id);
    },
  );

  app.patch<{ Params: { id: string } }>(
    '/api/drawings/:id',
    { preHandler: [requireAuth] },
    async (request, reply) => {
      const drawing = drawingService.update(request.currentUser!.id, request.params.id, request.body);
      return reply.code(202).send(drawing);
    },
  );

  app.delete<{ Params: { id: string } }>(
    '/api/drawings/:id',
    { preHandler: [requireAuth] },
    async (request, reply) => {
      drawingService.remove(request.currentUser!.id, request.params.id);
      return reply.code(204).send();
    },
  );

  app.get<{ Params: { id: string; name: string }; Querystring: { jobId?: string; download?: string } }>(
    '/api/drawings/:id/files/:name',
    { preHandler: [requireAuth] },
    async (request, reply) => {
      const { filePath, contentType, download } = drawingService.resolveFile(
        request.currentUser!.id,
        request.params.id,
        request.params.name,
        request.query.jobId,
      );
      reply.type(contentType);
      reply.header('Cache-Control', 'private, max-age=3600');
      if (download || request.query.download === '1') {
        reply.header('Content-Disposition', `attachment; filename="${request.params.name}"`);
      }
      return reply.send(fs.createReadStream(filePath));
    },
  );

  app.get<{ Params: { id: string }; Querystring: { jobId?: string } }>(
    '/api/drawings/:id/layers',
    { preHandler: [requireAuth] },
    async (request) => {
      return drawingService.getLayers(request.currentUser!.id, request.params.id, request.query.jobId);
    },
  );
}
