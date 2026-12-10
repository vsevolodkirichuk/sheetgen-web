import type { DatabaseSync } from 'node:sqlite';
import type { User } from '../domain/types.js';

export interface UserRow {
  id: string;
  email: string;
  password_hash: string;
  name: string;
  created_at: string;
}

export const mapUser = (row: UserRow): User => ({
  id: row.id,
  email: row.email,
  name: row.name,
  createdAt: row.created_at,
});

export class UserRepository {
  constructor(private readonly db: DatabaseSync) {}

  findByEmail(email: string): UserRow | undefined {
    return this.db
      .prepare('SELECT id, email, password_hash, name, created_at FROM users WHERE email = ?')
      .get(email) as UserRow | undefined;
  }

  findById(id: string): UserRow | undefined {
    return this.db
      .prepare('SELECT id, email, password_hash, name, created_at FROM users WHERE id = ?')
      .get(id) as UserRow | undefined;
  }

  create(user: UserRow): User {
    this.db
      .prepare(
        'INSERT INTO users (id, email, password_hash, name, created_at) VALUES (?, ?, ?, ?, ?)',
      )
      .run(user.id, user.email, user.password_hash, user.name, user.created_at);
    return mapUser(user);
  }
}
