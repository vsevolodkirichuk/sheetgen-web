import { screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it, vi } from 'vitest';
import type { DrawingsApi } from '../api/types';
import { createMockApi } from '../api/mockApi';
import { makeDrawing, memoryStorage, renderWithProviders } from '../test/utils';
import { DrawingPage } from './DrawingPage';
import { DrawingsPage } from './DrawingsPage';

const networkError = { status: 0, code: 'network' as const, message: 'Сервер не отвечает.' };

function apiWith(listDrawings: DrawingsApi['listDrawings']): DrawingsApi {
  const base = createMockApi({ latency: 0, seed: false, storage: memoryStorage() });
  return { ...base, listDrawings };
}

describe('DrawingsPage', () => {
  it('показывает скелет, пока список грузится, и затем карточки', async () => {
    let resolve: (v: ReturnType<typeof makeDrawing>[]) => void = () => {};
    const api = apiWith(() => new Promise((r) => (resolve = r)));
    renderWithProviders(<DrawingsPage />, { api });
    expect(screen.getByLabelText('Загрузка чертежей')).toBeInTheDocument();

    resolve([makeDrawing({ name: 'Фланец' }), makeDrawing({ name: 'Вал', status: 'error' })]);
    expect(await screen.findByRole('link', { name: 'Фланец' })).toBeInTheDocument();
    expect(screen.getByText('Ошибка')).toBeInTheDocument();
    expect(screen.getByText('2 чертежа')).toBeInTheDocument();
  });

  it('пустой список — приглашение загрузить модель', async () => {
    renderWithProviders(<DrawingsPage />, { api: apiWith(async () => []) });
    expect(await screen.findByText('Чертежей пока нет')).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'Загрузить модель' })).toHaveAttribute('href', '/new');
  });

  it('ошибка загрузки — сообщение и повтор запроса', async () => {
    const list = vi
      .fn()
      .mockRejectedValueOnce(networkError)
      .mockResolvedValueOnce([makeDrawing({ name: 'Фланец' })]);
    renderWithProviders(<DrawingsPage />, { api: apiWith(list) });
    expect(await screen.findByText('Список чертежей не загрузился')).toBeInTheDocument();
    expect(screen.getByText('Сервер не отвечает.')).toBeInTheDocument();

    await userEvent.click(screen.getByRole('button', { name: 'Повторить' }));
    expect(await screen.findByRole('link', { name: 'Фланец' })).toBeInTheDocument();
    expect(list).toHaveBeenCalledTimes(2);
  });

  it('фильтр без совпадений показывает отдельное пустое состояние', async () => {
    renderWithProviders(<DrawingsPage />, {
      api: apiWith(async () => [makeDrawing({ name: 'Фланец' })]),
    });
    await screen.findByRole('link', { name: 'Фланец' });
    await userEvent.type(screen.getByRole('searchbox'), 'шестерня');
    expect(screen.getByText('Ничего не найдено')).toBeInTheDocument();
    await userEvent.click(screen.getAllByRole('button', { name: 'Сбросить фильтры' })[0]);
    expect(screen.getByRole('link', { name: 'Фланец' })).toBeInTheDocument();
  });
});

describe('DrawingPage', () => {
  it('готовый векторный лист: характеристики и слои', async () => {
    const base = makeDrawing({ id: 'd1', name: 'Фланец' });
    const drawing = makeDrawing({
      id: 'd1',
      name: 'Фланец',
      params: { ...base.params, outputs: ['png', 'pdf'] },
    });
    const api = {
      ...createMockApi({ latency: 0, seed: false, storage: memoryStorage() }),
      getDrawing: async () => drawing,
    };
    renderWithProviders(<DrawingPage />, { api, route: '/drawings/d1', path: '/drawings/:id' });
    expect(await screen.findByRole('heading', { level: 1, name: 'Фланец' })).toBeInTheDocument();
    expect(screen.getByText('1,44 кг')).toBeInTheDocument();
    const dims = screen.getByLabelText('Размеры');
    await userEvent.click(dims);
    expect(dims).not.toBeChecked();
    expect(screen.getByRole('button', { name: 'PDF' })).toBeDisabled();
  });

  it('несуществующий чертёж — понятное сообщение', async () => {
    const api = {
      ...createMockApi({ latency: 0, seed: false, storage: memoryStorage() }),
      getDrawing: () =>
        Promise.reject({
          status: 404,
          code: 'not_found',
          message: 'Чертёж не найден: возможно, его удалили.',
        }),
    };
    renderWithProviders(<DrawingPage />, { api, route: '/drawings/nope', path: '/drawings/:id' });
    expect(await screen.findByText('Чертёж не найден')).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'К списку чертежей' })).toBeInTheDocument();
  });
});
