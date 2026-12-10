import type { ApiError, ApiErrorCode, FieldErrors } from './domain/types.js';

export class AppError extends Error {
  readonly status: number;
  readonly code: ApiErrorCode;
  readonly fieldErrors?: FieldErrors;

  constructor(status: number, code: ApiErrorCode, message: string, fieldErrors?: FieldErrors) {
    super(message);
    this.name = 'AppError';
    this.status = status;
    this.code = code;
    this.fieldErrors = fieldErrors;
  }

  toJSON(): ApiError {
    return {
      status: this.status,
      code: this.code,
      message: this.message,
      ...(this.fieldErrors ? { fieldErrors: this.fieldErrors } : {}),
    };
  }
}

export const badValidation = (message: string, fieldErrors?: FieldErrors, status = 422) =>
  new AppError(status, 'validation', message, fieldErrors);

export const notFound = (message: string) => new AppError(404, 'not_found', message);

export const unauthorized = (message = 'Требуется вход в аккаунт.') =>
  new AppError(401, 'unauthorized', message);

export const conflict = (message: string, fieldErrors?: FieldErrors) =>
  new AppError(409, 'conflict', message, fieldErrors);
