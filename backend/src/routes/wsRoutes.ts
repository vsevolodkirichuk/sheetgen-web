import type { FastifyInstance } from 'fastify';
import type { AuthService } from '../services/authService.js';
import type { DrawingService } from '../services/drawingService.js';
import type { JobEvents } from '../services/jobEvents.js';

export function registerWsRoutes(
  app: FastifyInstance,
  authService: AuthService,
  drawingService: DrawingService,
  events: JobEvents,
): void {
  app.get<{ Params: { id: string } }>(
    '/ws/drawings/:id',
    { websocket: true },
    async (socket, request) => {
      let userId: string;
      try {
        const payload = await request.jwtVerify<{ sub: string; email: string }>();
        const user = authService.getById(payload.sub);
        if (!user) {
          socket.close(4401, 'Unauthorized');
          return;
        }
        userId = user.id;
      } catch {
        socket.close(4401, 'Unauthorized');
        return;
      }

      let current;
      try {
        current = drawingService.getById(userId, request.params.id);
      } catch {
        socket.close(4404, 'Not found');
        return;
      }

      const send = (payload: unknown) => {
        if (socket.readyState === 1) {
          socket.send(JSON.stringify(payload));
        }
      };

      const unsubscribe = events.subscribe(request.params.id, (updated) => {
        send({ type: 'drawing', drawing: updated });
      });

      socket.on('close', unsubscribe);
      socket.on('error', unsubscribe);

      send({ type: 'drawing', drawing: current });
    },
  );
}
