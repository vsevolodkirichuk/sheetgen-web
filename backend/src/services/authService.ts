import crypto from 'node:crypto';
import type { User } from '../domain/types.js';
import { loginSchema, registerSchema, zodFieldErrors } from '../domain/validation.js';
import { badValidation, conflict, unauthorized } from '../errors.js';
import { mapUser, type UserRepository } from '../repositories/userRepository.js';

const uid = (prefix: string) => `${prefix}_${crypto.randomBytes(8).toString('hex')}`;

export function hashPassword(password: string): string {
  const salt = crypto.randomBytes(16).toString('hex');
  const derived = crypto.scryptSync(password, salt, 64).toString('hex');
  return `${salt}:${derived}`;
}

export function verifyPassword(password: string, stored: string): boolean {
  const [salt, keyHex] = stored.split(':');
  if (!salt || !keyHex) return false;
  const expected = Buffer.from(keyHex, 'hex');
  const actual = crypto.scryptSync(password, salt, expected.length);
  return crypto.timingSafeEqual(expected, actual);
}

export class AuthService {
  constructor(private readonly users: UserRepository) {}

  register(raw: unknown): User {
    const parsed = registerSchema.safeParse(raw);
    if (!parsed.success) {
      throw badValidation('Проверьте поля регистрации.', zodFieldErrors(parsed.error));
    }
    const { name, email, password } = parsed.data;
    if (this.users.findByEmail(email)) {
      throw conflict('Пользователь с таким email уже зарегистрирован.', {
        email: 'Этот email уже занят.',
      });
    }
    return this.users.create({
      id: uid('usr'),
      email,
      password_hash: hashPassword(password),
      name,
      created_at: new Date().toISOString(),
    });
  }

  login(raw: unknown): User {
    const parsed = loginSchema.safeParse(raw);
    if (!parsed.success) {
      throw badValidation('Проверьте email и пароль.', zodFieldErrors(parsed.error));
    }
    const row = this.users.findByEmail(parsed.data.email);
    if (!row || !verifyPassword(parsed.data.password, row.password_hash)) {
      throw unauthorized('Неверный email или пароль.');
    }
    return mapUser(row);
  }

  getById(id: string): User | undefined {
    const row = this.users.findById(id);
    return row ? mapUser(row) : undefined;
  }

  ensureDemoUser(email: string, password: string, name: string): { user: User; created: boolean } {
    const existing = this.users.findByEmail(email);
    if (existing) return { user: mapUser(existing), created: false };
    const user = this.users.create({
      id: uid('usr'),
      email,
      password_hash: hashPassword(password),
      name,
      created_at: new Date().toISOString(),
    });
    return { user, created: true };
  }
}
