import type { FastifyReply, FastifyRequest } from 'fastify';
import type { AppConfig } from '../config.js';
import type { User } from '../domain/types.js';
import { unauthorized } from '../errors.js';
import type { AuthService } from '../services/authService.js';

declare module '@fastify/jwt' {
  interface FastifyJWT {
    payload: { sub: string; email: string };
    user: { sub: string; email: string };
  }
}

declare module 'fastify' {
  interface FastifyRequest {
    currentUser?: User;
  }
}

export function setAuthCookie(reply: FastifyReply, token: string, config: AppConfig): void {
  reply.setCookie(config.cookieName, token, {
    httpOnly: true,
    path: '/',
    sameSite: config.cookieSameSite,
    secure: config.cookieSecure,
    maxAge: 7 * 24 * 3600,
  });
}

export function clearAuthCookie(reply: FastifyReply, config: AppConfig): void {
  reply.clearCookie(config.cookieName, {
    httpOnly: true,
    path: '/',
    sameSite: config.cookieSameSite,
    secure: config.cookieSecure,
  });
}

export function makeRequireAuth(authService: AuthService) {
  return async function requireAuth(request: FastifyRequest): Promise<void> {
    try {
      const payload = await request.jwtVerify<{ sub: string; email: string }>();
      const user = authService.getById(payload.sub);
      if (!user) throw unauthorized('Сессия устарела. Войдите заново.');
      request.currentUser = user;
    } catch (e) {
      if (e instanceof Error && e.name === 'AppError') throw e;
      throw unauthorized();
    }
  };
}
