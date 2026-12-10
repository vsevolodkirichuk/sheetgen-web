import { describe, expect, it, vi } from 'vitest';
import type { DrawingsApi } from '../../api/types';
import { createAppStore } from '../../app/store';
import type { ApiError } from '../../domain/types';
import { makeDrawing, PARAMS } from '../../test/utils';
import reducer, {
  createDrawing,
  deleteDrawing,
  fetchDrawing,
  fetchDrawings,
  initialState,
  refreshDrawings,
} from './drawingsSlice';

const networkError: ApiError = { status: 0, code: 'network', message: 'Сервер не отвечает.' };

function fakeApi(overrides: Partial<DrawingsApi> = {}): DrawingsApi {
  const fail = () => Promise.reject(networkError);
  return {
    getHealth: fail,
    getMe: fail,
    register: fail,
    login: fail,
    logout: fail,
    listSamples: fail,
    uploadPart: fail,
    partFromSample: fail,
    listDrawings: fail,
    getDrawing: fail,
    createDrawing: fail,
    updateDrawing: fail,
    deleteDrawing: fail,
    getLayers: fail,
    fileUrl: (id, name) => `/api/drawings/${id}/files/${name}`,
    wsUrl: () => null,
    ...overrides,
  };
}

describe('drawingsSlice: редьюсер', () => {
  it('fetchDrawings: pending → loading, fulfilled → данные, rejected → ошибка', () => {
    const a = makeDrawing({ id: 'a', createdAt: '2026-11-01T00:00:00Z' });
    const b = makeDrawing({ id: 'b', createdAt: '2026-11-02T00:00:00Z' });

    const loading = reducer(initialState, { type: fetchDrawings.pending.type });
    expect(loading.list).toEqual({ status: 'loading', error: null });

    const loaded = reducer(loading, { type: fetchDrawings.fulfilled.type, payload: [a, b] });
    expect(loaded.list.status).toBe('succeeded');
    // адаптер сортирует от новых к старым
    expect(loaded.ids).toEqual(['b', 'a']);

    const failed = reducer(loading, { type: fetchDrawings.rejected.type, payload: networkError });
    expect(failed.list).toEqual({ status: 'failed', error: networkError });
  });

  it('refreshDrawings обновляет данные, не трогая статус загрузки', () => {
    const state = reducer(initialState, {
      type: refreshDrawings.fulfilled.type,
      payload: [makeDrawing({ id: 'x' })],
    });
    expect(state.ids).toEqual(['x']);
    expect(state.list.status).toBe('idle');
  });

  it('fetchDrawing с ошибкой not_found убирает чертёж из списка', () => {
    const withOne = reducer(initialState, {
      type: fetchDrawings.fulfilled.type,
      payload: [makeDrawing({ id: 'gone' })],
    });
    const state = reducer(withOne, {
      type: fetchDrawing.rejected.type,
      payload: { status: 404, code: 'not_found', message: 'Чертёж не найден' },
      meta: { arg: 'gone' },
    });
    expect(state.ids).toEqual([]);
    expect(state.detail.gone.status).toBe('failed');
  });

  it('deleteDrawing.fulfilled удаляет чертёж и его статус', () => {
    let state = reducer(initialState, {
      type: fetchDrawings.fulfilled.type,
      payload: [makeDrawing({ id: 'd' })],
    });
    state = reducer(state, {
      type: fetchDrawing.fulfilled.type,
      payload: makeDrawing({ id: 'd' }),
    });
    state = reducer(state, { type: deleteDrawing.fulfilled.type, payload: 'd' });
    expect(state.ids).toEqual([]);
    expect(state.detail.d).toBeUndefined();
    expect(state.remove.status).toBe('succeeded');
  });
});

describe('drawingsSlice: асинхронные операции со стором', () => {
  it('fetchDrawings кладёт ответ API в стор', async () => {
    const api = fakeApi({ listDrawings: vi.fn().mockResolvedValue([makeDrawing({ id: 'one' })]) });
    const store = createAppStore(api);
    await store.dispatch(fetchDrawings());
    expect(store.getState().drawings.ids).toEqual(['one']);
    expect(store.getState().drawings.list.status).toBe('succeeded');
  });

  it('fetchDrawings при сбое сети сохраняет понятную ошибку', async () => {
    const store = createAppStore(fakeApi());
    await store.dispatch(fetchDrawings());
    expect(store.getState().drawings.list).toEqual({ status: 'failed', error: networkError });
  });

  it('createDrawing из примера: сначала модель, потом чертёж', async () => {
    const created = makeDrawing({ id: 'new', status: 'queued' });
    const api = fakeApi({
      partFromSample: vi.fn().mockResolvedValue(created.part),
      createDrawing: vi.fn().mockResolvedValue(created),
    });
    const store = createAppStore(api);
    const result = await store.dispatch(
      createDrawing({ source: { kind: 'sample', sampleId: 'flange-demo' }, params: PARAMS }),
    );
    expect(createDrawing.fulfilled.match(result)).toBe(true);
    expect(api.createDrawing).toHaveBeenCalledWith({ partId: created.part.id, params: PARAMS });
    expect(store.getState().drawings.save.status).toBe('succeeded');
    expect(store.getState().drawings.entities.new).toBeDefined();
  });

  it('createDrawing отдаёт ошибки полей с сервера', async () => {
    const validation: ApiError = {
      status: 422,
      code: 'validation',
      message: 'Проверьте поля',
      fieldErrors: { name: 'Укажите наименование' },
    };
    const api = fakeApi({
      partFromSample: vi.fn().mockResolvedValue(makeDrawing().part),
      createDrawing: vi.fn().mockRejectedValue(validation),
    });
    const store = createAppStore(api);
    await store.dispatch(
      createDrawing({ source: { kind: 'sample', sampleId: 'flange-demo' }, params: PARAMS }),
    );
    expect(store.getState().drawings.save).toEqual({ status: 'failed', error: validation });
  });
});
