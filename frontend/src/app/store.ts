import { combineReducers, configureStore } from '@reduxjs/toolkit';
import type { DrawingsApi } from '../api/types';
import auth from '../features/auth/authSlice';
import catalog from '../features/catalog/catalogSlice';
import drawings from '../features/drawings/drawingsSlice';
import filters from '../features/drawings/filtersSlice';

export const rootReducer = combineReducers({ auth, drawings, filters, catalog });

export type RootState = ReturnType<typeof rootReducer>;

export function createAppStore(api: DrawingsApi, preloadedState?: Partial<RootState>) {
  return configureStore({
    reducer: rootReducer,
    preloadedState,
    middleware: (getDefault) =>
      getDefault({
        thunk: { extraArgument: { api } },
        // File в аргументе загрузки модели не сериализуется — это ожидаемо
        serializableCheck: { ignoredActionPaths: ['meta.arg.source.file'] },
      }),
  });
}

export type AppStore = ReturnType<typeof createAppStore>;
export type AppDispatch = AppStore['dispatch'];
