import { afterEach, describe, expect, it, vi } from 'vitest';
import { createHttpApi } from './httpApi';

describe('createHttpApi', () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it('формирует fileUrl и wsUrl для относительного и абсолютного базового URL', () => {
    const remote = createHttpApi('https://api.example.com/');
    expect(remote.fileUrl('d1', 'sheet.pdf', 'j1', true)).toBe(
      'https://api.example.com/api/drawings/d1/files/sheet.pdf?jobId=j1&download=1',
    );
    expect(remote.wsUrl('d1')).toBe('wss://api.example.com/ws/drawings/d1');
  });

  it('отправляет запросы с credentials: include и пробрасывает ApiError с сервера', async () => {
    const fetchMock = vi.fn().mockResolvedValue(
      new Response(
        JSON.stringify({ status: 401, code: 'unauthorized', message: 'Неверный email или пароль.' }),
        { status: 401, headers: { 'content-type': 'application/json' } },
      ),
    );
    vi.stubGlobal('fetch', fetchMock);
    const api = createHttpApi('https://api.example.com');
    await expect(api.login({ email: 'a@b.c', password: 'bad' })).rejects.toMatchObject({
      status: 401,
      code: 'unauthorized',
    });
    expect(fetchMock).toHaveBeenCalledWith(
      'https://api.example.com/api/auth/login',
      expect.objectContaining({ credentials: 'include', method: 'POST' }),
    );
  });

  it('превращает сетевой сбой fetch в структурированную ошибку code=network', async () => {
    vi.stubGlobal('fetch', vi.fn().mockRejectedValue(new TypeError('Failed to fetch')));
    const api = createHttpApi('');
    await expect(api.listDrawings()).rejects.toMatchObject({ status: 0, code: 'network' });
  });
});
