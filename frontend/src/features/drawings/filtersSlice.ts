import { createSlice, type PayloadAction } from '@reduxjs/toolkit';
import type { JobStatus, Standard } from '../../domain/types';

export type SortOrder = 'newest' | 'oldest' | 'name';
export type StatusFilter = 'all' | 'ready' | 'in_progress' | 'error';

export interface FiltersState {
  query: string;
  standard: Standard | 'all';
  status: StatusFilter;
  sort: SortOrder;
}

export const initialFilters: FiltersState = {
  query: '',
  standard: 'all',
  status: 'all',
  sort: 'newest',
};

export const matchesStatus = (filter: StatusFilter, status: JobStatus | undefined): boolean => {
  if (filter === 'all') return true;
  if (filter === 'ready') return status === 'ok';
  if (filter === 'error') return status === 'error';
  return status === 'queued' || status === 'running';
};

const filtersSlice = createSlice({
  name: 'filters',
  initialState: initialFilters,
  reducers: {
    setQuery(state, action: PayloadAction<string>) {
      state.query = action.payload;
    },
    setStandard(state, action: PayloadAction<FiltersState['standard']>) {
      state.standard = action.payload;
    },
    setStatus(state, action: PayloadAction<StatusFilter>) {
      state.status = action.payload;
    },
    setSort(state, action: PayloadAction<SortOrder>) {
      state.sort = action.payload;
    },
    resetFilters() {
      return initialFilters;
    },
  },
});

export const { setQuery, setStandard, setStatus, setSort, resetFilters } = filtersSlice.actions;
export default filtersSlice.reducer;
