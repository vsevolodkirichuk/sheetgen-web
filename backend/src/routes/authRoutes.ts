import type { FastifyInstance, preHandlerHookHandler } from 'fastify';
import type { AppConfig } from '../config.js';
import { clearAuthCookie, setAuthCookie } from '../middleware/auth.js';
import type { AuthService } from '../services/authService.js';

export function registerAuthRoutes(
  app: FastifyInstance,
  authService: AuthService,
  requireAuth: preHandlerHookHandler,
  config: AppConfig,
): void {
  app.post('/api/auth/register', async (request, reply) => {
    const user = authService.register(request.body);
    const token = app.jwt.sign({ sub: user.id, email: user.email }, { expiresIn: '7d' });
    setAuthCookie(reply, token, config);
    return reply.code(201).send({ user });
  });

  app.post('/api/auth/login', async (request, reply) => {
    const user = authService.login(request.body);
    const token = app.jwt.sign({ sub: user.id, email: user.email }, { expiresIn: '7d' });
    setAuthCookie(reply, token, config);
    return reply.code(200).send({ user });
  });

  app.post('/api/auth/logout', async (_request, reply) => {
    clearAuthCookie(reply, config);
    return reply.code(200).send({ ok: true });
  });

  app.get('/api/auth/me', { preHandler: [requireAuth] }, async (request) => {
    return { user: request.currentUser! };
  });
}
