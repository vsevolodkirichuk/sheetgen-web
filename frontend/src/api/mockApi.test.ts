import { describe, expect, it } from 'vitest';
import { TOTAL_MS } from '../domain/job';
import { memoryStorage, PARAMS } from '../test/utils';
import { createMockApi } from './mockApi';

function setup(seed = false) {
  let now = Date.parse('2026-11-26T10:00:00Z');
  const api = createMockApi({ latency: 0, seed, storage: memoryStorage(), now: () => now });
  return { api, tick: (ms: number) => (now += ms) };
}

describe('mockApi', () => {
  it('создаёт чертёж и доводит построение до готового листа', async () => {
    const { api, tick } = setup();
    const part = await api.partFromSample('flange-demo');
    const drawing = await api.createDrawing({ partId: part.id, params: PARAMS });
    expect(drawing.jobs[0].status).toBe('queued');

    tick(2000);
    expect((await api.getDrawing(drawing.id)).jobs[0].status).toBe('running');

    tick(TOTAL_MS);
    const done = await api.getDrawing(drawing.id);
    expect(done.jobs[0].status).toBe('ok');
    expect(done.jobs[0].result?.massKg).toBe(1.44);
  });

  it('изменение параметров запускает новое построение и сохраняет историю', async () => {
    const { api, tick } = setup();
    const part = await api.partFromSample('flange-demo');
    const drawing = await api.createDrawing({ partId: part.id, params: PARAMS });
    tick(TOTAL_MS + 1);
    const updated = await api.updateDrawing({
      id: drawing.id,
      params: { ...PARAMS, standard: 'ASME' },
    });
    expect(updated.jobs).toHaveLength(2);
    expect(updated.jobs[1]).toMatchObject({ status: 'queued', params: { standard: 'ASME' } });
  });

  it('проверяет параметры на «сервере» и отвечает 422 с ошибками полей', async () => {
    const { api } = setup();
    const part = await api.partFromSample('s8_r904_1_56');
    await expect(
      api.createDrawing({
        partId: part.id,
        params: { ...PARAMS, standard: 'GOST', titleBlock: { ...PARAMS.titleBlock, name: '' } },
      }),
    ).rejects.toMatchObject({
      status: 422,
      code: 'validation',
      fieldErrors: { name: expect.any(String), standard: expect.any(String) },
    });
  });

  it('отклоняет неподходящий файл модели', async () => {
    const { api } = setup();
    const file = new File(['solid'], 'part.stl');
    await expect(api.uploadPart(file)).rejects.toMatchObject({ status: 415, code: 'validation' });
  });

  it('отвечает 404 на несуществующий и удалённый чертёж', async () => {
    const { api } = setup(true);
    const [first] = await api.listDrawings();
    await api.deleteDrawing(first.id);
    await expect(api.getDrawing(first.id)).rejects.toMatchObject({
      status: 404,
      code: 'not_found',
    });
    await expect(api.deleteDrawing('nope')).rejects.toMatchObject({ status: 404 });
  });

  it('имитирует сбой сети', async () => {
    const { api } = setup(true);
    api.setNetworkFailure(true);
    await expect(api.listDrawings()).rejects.toMatchObject({ code: 'network' });
    api.setNetworkFailure(false);
    await expect(api.listDrawings()).resolves.toHaveLength(3);
  });
});
