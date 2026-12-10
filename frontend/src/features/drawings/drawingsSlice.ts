import { createEntityAdapter, createSlice, type PayloadAction } from '@reduxjs/toolkit';
import { createAppAsyncThunk } from '../../app/thunk';
import { toApiError } from '../../api/types';
import { logoutUser } from '../auth/authSlice';
import type {
  ApiError,
  CreateDrawingInput,
  Drawing,
  DrawingParams,
  Part,
  UpdateDrawingInput,
} from '../../domain/types';

export type RequestStatus = 'idle' | 'loading' | 'succeeded' | 'failed';

export const drawingsAdapter = createEntityAdapter<Drawing>({
  sortComparer: (a, b) => b.createdAt.localeCompare(a.createdAt),
});

interface MutationState {
  status: RequestStatus;
  error: ApiError | null;
}

export interface DrawingsState extends ReturnType<typeof drawingsAdapter.getInitialState> {
  list: { status: RequestStatus; error: ApiError | null };
  /** Загрузка отдельного чертежа по id. */
  detail: Record<string, { status: RequestStatus; error: ApiError | null }>;
  save: MutationState;
  remove: MutationState;
}

const idle = (): MutationState => ({ status: 'idle', error: null });

export const initialState: DrawingsState = drawingsAdapter.getInitialState({
  list: { status: 'idle', error: null },
  detail: {},
  save: idle(),
  remove: idle(),
});

/* ---------- Асинхронные операции ---------- */

export const fetchDrawings = createAppAsyncThunk(
  'drawings/fetchAll',
  async (_: void, { extra, rejectWithValue }) => {
    try {
      return await extra.api.listDrawings();
    } catch (e) {
      return rejectWithValue(toApiError(e));
    }
  },
);

/** Тихое обновление списка (опрос, пока идут построения): не трогает статус загрузки. */
export const refreshDrawings = createAppAsyncThunk(
  'drawings/refresh',
  async (_: void, { extra, rejectWithValue }) => {
    try {
      return await extra.api.listDrawings();
    } catch (e) {
      return rejectWithValue(toApiError(e));
    }
  },
);

export const fetchDrawing = createAppAsyncThunk(
  'drawings/fetchOne',
  async (id: string, { extra, rejectWithValue }) => {
    try {
      return await extra.api.getDrawing(id);
    } catch (e) {
      return rejectWithValue(toApiError(e));
    }
  },
);

export type PartSourceInput = { kind: 'upload'; file: File } | { kind: 'sample'; sampleId: string };

/** Создание чертежа: сначала модель (POST /api/parts), затем чертёж (POST /api/drawings). */
export const createDrawing = createAppAsyncThunk(
  'drawings/create',
  async (
    { source, params }: { source: PartSourceInput; params: DrawingParams },
    { extra, rejectWithValue },
  ) => {
    try {
      const part: Part =
        source.kind === 'upload'
          ? await extra.api.uploadPart(source.file)
          : await extra.api.partFromSample(source.sampleId);
      const input: CreateDrawingInput = { partId: part.id, params };
      return await extra.api.createDrawing(input);
    } catch (e) {
      return rejectWithValue(toApiError(e));
    }
  },
);

export const updateDrawing = createAppAsyncThunk(
  'drawings/update',
  async (input: UpdateDrawingInput, { extra, rejectWithValue }) => {
    try {
      return await extra.api.updateDrawing(input);
    } catch (e) {
      return rejectWithValue(toApiError(e));
    }
  },
);

export const deleteDrawing = createAppAsyncThunk(
  'drawings/delete',
  async (id: string, { extra, rejectWithValue }) => {
    try {
      await extra.api.deleteDrawing(id);
      return id;
    } catch (e) {
      return rejectWithValue(toApiError(e));
    }
  },
);

/* ---------- Слайс ---------- */

const drawingsSlice = createSlice({
  name: 'drawings',
  initialState,
  reducers: {
    resetSaveState(state) {
      state.save = idle();
    },
    resetRemoveState(state) {
      state.remove = idle();
    },
    drawingPushed(state, action: PayloadAction<Drawing>) {
      state.detail[action.payload.id] = { status: 'succeeded', error: null };
      drawingsAdapter.upsertOne(state, action.payload);
    },
  },
  extraReducers: (builder) => {
    builder
      .addCase(fetchDrawings.pending, (state) => {
        state.list.status = 'loading';
        state.list.error = null;
      })
      .addCase(fetchDrawings.fulfilled, (state, action) => {
        state.list.status = 'succeeded';
        drawingsAdapter.setAll(state, action.payload);
      })
      .addCase(fetchDrawings.rejected, (state, action) => {
        state.list.status = 'failed';
        state.list.error = action.payload ?? toApiError(action.error);
      })

      .addCase(refreshDrawings.fulfilled, (state, action) => {
        drawingsAdapter.setAll(state, action.payload);
      })

      .addCase(fetchDrawing.pending, (state, action) => {
        const id = action.meta.arg;
        state.detail[id] = { status: 'loading', error: null };
      })
      .addCase(fetchDrawing.fulfilled, (state, action) => {
        state.detail[action.payload.id] = { status: 'succeeded', error: null };
        drawingsAdapter.upsertOne(state, action.payload);
      })
      .addCase(fetchDrawing.rejected, (state, action) => {
        const id = action.meta.arg;
        const error = action.payload ?? toApiError(action.error);
        state.detail[id] = { status: 'failed', error };
        if (error.code === 'not_found') drawingsAdapter.removeOne(state, id);
      })

      .addCase(createDrawing.pending, (state) => {
        state.save = { status: 'loading', error: null };
      })
      .addCase(createDrawing.fulfilled, (state, action) => {
        state.save = { status: 'succeeded', error: null };
        drawingsAdapter.addOne(state, action.payload);
      })
      .addCase(createDrawing.rejected, (state, action) => {
        state.save = { status: 'failed', error: action.payload ?? toApiError(action.error) };
      })

      .addCase(updateDrawing.pending, (state) => {
        state.save = { status: 'loading', error: null };
      })
      .addCase(updateDrawing.fulfilled, (state, action) => {
        state.save = { status: 'succeeded', error: null };
        drawingsAdapter.upsertOne(state, action.payload);
      })
      .addCase(updateDrawing.rejected, (state, action) => {
        state.save = { status: 'failed', error: action.payload ?? toApiError(action.error) };
      })

      .addCase(deleteDrawing.pending, (state) => {
        state.remove = { status: 'loading', error: null };
      })
      .addCase(deleteDrawing.fulfilled, (state, action) => {
        state.remove = { status: 'succeeded', error: null };
        drawingsAdapter.removeOne(state, action.payload);
        delete state.detail[action.payload];
      })
      .addCase(deleteDrawing.rejected, (state, action) => {
        state.remove = { status: 'failed', error: action.payload ?? toApiError(action.error) };
      })
      .addCase(logoutUser.fulfilled, (state) => {
        drawingsAdapter.removeAll(state);
        state.list = idle();
        state.detail = {};
        state.save = idle();
        state.remove = idle();
      });
  },
});

export const { resetSaveState, resetRemoveState, drawingPushed } = drawingsSlice.actions;
export default drawingsSlice.reducer;
