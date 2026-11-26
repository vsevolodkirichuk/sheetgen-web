import { createSlice } from '@reduxjs/toolkit';
import { createAppAsyncThunk } from '../../app/thunk';
import { toApiError } from '../../api/types';
import type { SamplePart } from '../../domain/samples';
import type { ApiError } from '../../domain/types';
import type { RequestStatus } from '../drawings/drawingsSlice';

export interface CatalogState {
  items: SamplePart[];
  status: RequestStatus;
  error: ApiError | null;
}

const initialState: CatalogState = { items: [], status: 'idle', error: null };

export const fetchSamples = createAppAsyncThunk(
  'catalog/fetchSamples',
  async (_: void, { extra, rejectWithValue }) => {
    try {
      return await extra.api.listSamples();
    } catch (e) {
      return rejectWithValue(toApiError(e));
    }
  },
  {
    // каталог не меняется: не запрашиваем повторно, пока он загружен или грузится
    condition: (_, { getState }) => {
      const { status } = getState().catalog;
      return status !== 'loading' && status !== 'succeeded';
    },
  },
);

const catalogSlice = createSlice({
  name: 'catalog',
  initialState,
  reducers: {},
  extraReducers: (builder) => {
    builder
      .addCase(fetchSamples.pending, (state) => {
        state.status = 'loading';
        state.error = null;
      })
      .addCase(fetchSamples.fulfilled, (state, action) => {
        state.status = 'succeeded';
        state.items = action.payload;
      })
      .addCase(fetchSamples.rejected, (state, action) => {
        state.status = 'failed';
        state.error = action.payload ?? toApiError(action.error);
      });
  },
});

export default catalogSlice.reducer;
