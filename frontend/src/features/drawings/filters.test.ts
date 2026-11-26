import { describe, expect, it } from 'vitest';
import { makeDrawing } from '../../test/utils';
import reducer, {
  initialFilters,
  matchesStatus,
  resetFilters,
  setQuery,
  setSort,
  setStandard,
  setStatus,
} from './filtersSlice';
import { filterDrawings, matchesQuery } from './selectors';

describe('filtersSlice', () => {
  it('меняет каждое поле и сбрасывается целиком', () => {
    let state = reducer(initialFilters, setQuery('вал'));
    state = reducer(state, setStandard('ISO'));
    state = reducer(state, setStatus('error'));
    state = reducer(state, setSort('name'));
    expect(state).toEqual({ query: 'вал', standard: 'ISO', status: 'error', sort: 'name' });
    expect(reducer(state, resetFilters())).toEqual(initialFilters);
  });

  it('matchesStatus: «строятся» — это очередь и построение', () => {
    expect(matchesStatus('in_progress', 'queued')).toBe(true);
    expect(matchesStatus('in_progress', 'running')).toBe(true);
    expect(matchesStatus('in_progress', 'ok')).toBe(false);
    expect(matchesStatus('ready', 'ok')).toBe(true);
  });
});

describe('filterDrawings', () => {
  const flange = makeDrawing({ id: 'f', name: 'Фланец', createdAt: '2026-11-01T00:00:00Z' });
  const shaft = makeDrawing({
    id: 's',
    name: 'Вал ведущий',
    createdAt: '2026-11-03T00:00:00Z',
    params: {
      ...flange.params,
      standard: 'ISO',
      titleBlock: { ...flange.params.titleBlock, designation: 'ВЛ.04.002' },
    },
  });
  const broken = makeDrawing({
    id: 'b',
    name: 'Ёмкость',
    status: 'error',
    createdAt: '2026-11-02T00:00:00Z',
  });
  const all = [flange, shaft, broken];

  it('ищет по наименованию и обозначению без учёта регистра и ё', () => {
    expect(matchesQuery(broken, 'емкость')).toBe(true);
    expect(filterDrawings(all, { ...initialFilters, query: 'вл.04' }).map((d) => d.id)).toEqual([
      's',
    ]);
  });

  it('фильтрует по стандарту и статусу', () => {
    expect(filterDrawings(all, { ...initialFilters, standard: 'ISO' }).map((d) => d.id)).toEqual([
      's',
    ]);
    expect(filterDrawings(all, { ...initialFilters, status: 'error' }).map((d) => d.id)).toEqual([
      'b',
    ]);
  });

  it('сортирует по дате и по наименованию', () => {
    expect(filterDrawings(all, initialFilters).map((d) => d.id)).toEqual(['s', 'b', 'f']);
    expect(filterDrawings(all, { ...initialFilters, sort: 'oldest' }).map((d) => d.id)).toEqual([
      'f',
      'b',
      's',
    ]);
    expect(filterDrawings(all, { ...initialFilters, sort: 'name' }).map((d) => d.id)).toEqual([
      's',
      'b',
      'f',
    ]);
  });
});
