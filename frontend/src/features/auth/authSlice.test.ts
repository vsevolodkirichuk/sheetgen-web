import { describe, expect, it, vi } from 'vitest';
import { createMockApi } from '../../api/mockApi';
import { createAppStore } from '../../app/store';
import { memoryStorage } from '../../test/utils';
import reducer, {
  clearAuthError,
  fetchMe,
  initialAuthState,
  loginUser,
  logoutUser,
  registerUser,
} from './authSlice';

const user = {
  id: 'usr_1',
  email: 'u@example.com',
  name: 'Иван',
  createdAt: '2026-12-10T10:00:00Z',
};

describe('authSlice', () => {
  it('обрабатывает fetchMe: authenticated и anonymous', async () => {
    const base = createMockApi({ latency: 0, seed: false, storage: memoryStorage() });
    const okStore = createAppStore({ ...base, getMe: vi.fn().mockResolvedValue(user) });
    await okStore.dispatch(fetchMe());
    expect(okStore.getState().auth).toMatchObject({ status: 'authenticated', user });

    const anonStore = createAppStore({
      ...base,
      getMe: vi.fn().mockRejectedValue({ status: 401, code: 'unauthorized', message: 'Войдите' }),
    });
    await anonStore.dispatch(fetchMe());
    expect(anonStore.getState().auth).toMatchObject({ status: 'anonymous', user: null });
  });

  it('сохраняет ошибку при неудачном входе и сбрасывает через clearAuthError', () => {
    const failed = reducer(initialAuthState, {
      type: loginUser.rejected.type,
      payload: { status: 401, code: 'unauthorized', message: 'Неверный пароль' },
    });
    expect(failed.submitStatus).toBe('failed');
    expect(failed.error?.message).toBe('Неверный пароль');
    expect(reducer(failed, clearAuthError())).toMatchObject({ submitStatus: 'idle', error: null });
  });

  it('registerUser авторизует пользователя, а logoutUser завершает сессию', async () => {
    const base = createMockApi({ latency: 0, seed: false, storage: memoryStorage() });
    const store = createAppStore({
      ...base,
      register: vi.fn().mockResolvedValue(user),
      logout: vi.fn().mockResolvedValue(undefined),
    });
    await store.dispatch(registerUser({ name: 'Иван', email: 'u@example.com', password: 'secret' }));
    expect(store.getState().auth.status).toBe('authenticated');
    await store.dispatch(logoutUser());
    expect(store.getState().auth.status).toBe('anonymous');
    expect(store.getState().auth.user).toBeNull();
  });
});
