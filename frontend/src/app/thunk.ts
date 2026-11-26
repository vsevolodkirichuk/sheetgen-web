import { createAsyncThunk } from '@reduxjs/toolkit';
import type { DrawingsApi } from '../api/types';
import type { ApiError } from '../domain/types';
import type { AppDispatch, RootState } from './store';

/** API передаётся в thunk-и через extraArgument: в тестах его легко подменить. */
export interface ThunkExtra {
  api: DrawingsApi;
}

export const createAppAsyncThunk = createAsyncThunk.withTypes<{
  state: RootState;
  dispatch: AppDispatch;
  extra: ThunkExtra;
  rejectValue: ApiError;
}>();
