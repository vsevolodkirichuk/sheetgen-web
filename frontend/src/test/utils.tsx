import { render } from '@testing-library/react';
import type { ReactElement } from 'react';
import { Provider } from 'react-redux';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { createMockApi } from '../api/mockApi';
import type { DrawingsApi } from '../api/types';
import { createAppStore, type RootState } from '../app/store';
import type { Drawing, DrawingParams, Part } from '../domain/types';

interface Options {
  api?: DrawingsApi;
  route?: string;
  path?: string;
  preloadedState?: Partial<RootState>;
}

/** Рендер с Redux и роутером; API по умолчанию — мок без задержек в памяти. */
export function renderWithProviders(ui: ReactElement, opts: Options = {}) {
  const api = opts.api ?? createMockApi({ latency: 0, seed: false, storage: memoryStorage() });
  const store = createAppStore(api, opts.preloadedState);
  const result = render(
    <Provider store={store}>
      <MemoryRouter initialEntries={[opts.route ?? '/']}>
        <Routes>
          <Route path={opts.path ?? '*'} element={ui} />
        </Routes>
      </MemoryRouter>
    </Provider>,
  );
  return { ...result, store, api };
}

export function memoryStorage() {
  const map = new Map<string, string>();
  return {
    getItem: (k: string) => map.get(k) ?? null,
    setItem: (k: string, v: string) => void map.set(k, v),
    removeItem: (k: string) => void map.delete(k),
  };
}

export const PARAMS: DrawingParams = {
  standard: 'GOST',
  sheet: 'auto',
  orientation: 'auto',
  outputs: ['png'],
  titleBlock: {
    name: 'Фланец',
    designation: 'SGW.01.001',
    material: 'steel45',
    developer: 'Киричук',
    organization: 'МФТИ',
  },
};

const PART: Part = {
  id: 'part_1',
  source: 'sample',
  filename: 'flange-demo.step',
  sizeBytes: 1000,
  sampleId: 'flange-demo',
  createdAt: '2026-11-20T10:00:00.000Z',
};

/** Чертёж для тестов: по умолчанию готовый фланец по ГОСТ. */
export function makeDrawing(
  over: Partial<Drawing> & { name?: string; status?: 'queued' | 'running' | 'ok' | 'error' } = {},
): Drawing {
  const { name, status = 'ok', params: _params, ...rest } = over;
  const params = {
    ...PARAMS,
    ...(_params ?? {}),
    titleBlock: { ...PARAMS.titleBlock, ...(_params?.titleBlock ?? {}), ...(name ? { name } : {}) },
  };
  const createdAt = over.createdAt ?? '2026-11-20T10:00:00.000Z';
  return {
    id: over.id ?? `drw_${Math.random().toString(36).slice(2, 8)}`,
    part: PART,
    params,
    jobs: [
      {
        id: 'job_1',
        status,
        stage: status === 'ok' ? 'render' : 'views',
        createdAt,
        params,
        ...(status === 'ok'
          ? {
              result: {
                kind: 'vector' as const,
                sampleId: 'flange-demo',
                sheet: 'A4' as const,
                orientation: 'landscape' as const,
                scale: '1:1',
                views: 2,
                dimensions: 7,
                massKg: 1.44,
                totalSeconds: 1.2,
                notes: [],
              },
            }
          : {}),
      },
    ],
    createdAt,
    updatedAt: createdAt,
    ...rest,
  };
}
