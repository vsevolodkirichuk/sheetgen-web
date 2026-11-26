import { createSelector } from '@reduxjs/toolkit';
import type { RootState } from '../../app/store';
import { latestJob, type Drawing } from '../../domain/types';
import { drawingsAdapter } from './drawingsSlice';
import { initialFilters, matchesStatus, type FiltersState } from './filtersSlice';

const adapterSelectors = drawingsAdapter.getSelectors<RootState>((state) => state.drawings);

export const selectAllDrawings = adapterSelectors.selectAll;
export const selectDrawingById = adapterSelectors.selectById;
export const selectDrawingsTotal = adapterSelectors.selectTotal;

export const selectListStatus = (state: RootState) => state.drawings.list;
export const selectDetailStatus = (state: RootState, id: string) => state.drawings.detail[id];
export const selectSaveState = (state: RootState) => state.drawings.save;
export const selectRemoveState = (state: RootState) => state.drawings.remove;
export const selectFilters = (state: RootState) => state.filters;

/** Поиск по наименованию, обозначению и имени файла; без учёта регистра и ё/е. */
export function matchesQuery(drawing: Drawing, query: string): boolean {
  const norm = (s: string) => s.toLowerCase().replace(/ё/g, 'е').trim();
  const q = norm(query);
  if (!q) return true;
  const tb = drawing.params.titleBlock;
  return [tb.name, tb.designation, drawing.part.filename].some((s) => norm(s).includes(q));
}

/** Чистая функция фильтрации и сортировки — её же проверяют unit-тесты. */
export function filterDrawings(drawings: Drawing[], filters: FiltersState): Drawing[] {
  const result = drawings.filter(
    (d) =>
      matchesQuery(d, filters.query) &&
      (filters.standard === 'all' || d.params.standard === filters.standard) &&
      matchesStatus(filters.status, latestJob(d)?.status),
  );
  const byName = (a: Drawing, b: Drawing) =>
    a.params.titleBlock.name.localeCompare(b.params.titleBlock.name, 'ru');
  const byDate = (a: Drawing, b: Drawing) => b.createdAt.localeCompare(a.createdAt);
  if (filters.sort === 'name') return result.sort(byName);
  if (filters.sort === 'oldest') return result.sort((a, b) => -byDate(a, b));
  return result.sort(byDate);
}

export const selectVisibleDrawings = createSelector(
  [selectAllDrawings, selectFilters],
  filterDrawings,
);

export const selectFiltersActive = createSelector(
  [selectFilters],
  (f) =>
    f.query.trim() !== initialFilters.query ||
    f.standard !== initialFilters.standard ||
    f.status !== initialFilters.status,
);

export const selectHasActiveJobs = createSelector([selectAllDrawings], (drawings) =>
  drawings.some((d) => {
    const s = latestJob(d)?.status;
    return s === 'queued' || s === 'running';
  }),
);
