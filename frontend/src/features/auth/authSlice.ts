import { createSlice } from '@reduxjs/toolkit';
import { toApiError } from '../../api/types';
import type { RootState } from '../../app/store';
import { createAppAsyncThunk } from '../../app/thunk';
import type { ApiError, LoginInput, RegisterInput, User } from '../../domain/types';

export interface AuthState {
  user: User | null;
  status: 'idle' | 'loading' | 'authenticated' | 'anonymous';
  submitStatus: 'idle' | 'loading' | 'failed';
  error: ApiError | null;
}

export const initialAuthState: AuthState = {
  user: null,
  status: 'idle',
  submitStatus: 'idle',
  error: null,
};

export const fetchMe = createAppAsyncThunk(
  'auth/fetchMe',
  async (_: void, { extra, rejectWithValue }) => {
    try {
      return await extra.api.getMe();
    } catch (e) {
      return rejectWithValue(toApiError(e));
    }
  },
);

export const registerUser = createAppAsyncThunk(
  'auth/register',
  async (input: RegisterInput, { extra, rejectWithValue }) => {
    try {
      return await extra.api.register(input);
    } catch (e) {
      return rejectWithValue(toApiError(e));
    }
  },
);

export const loginUser = createAppAsyncThunk(
  'auth/login',
  async (input: LoginInput, { extra, rejectWithValue }) => {
    try {
      return await extra.api.login(input);
    } catch (e) {
      return rejectWithValue(toApiError(e));
    }
  },
);

export const logoutUser = createAppAsyncThunk(
  'auth/logout',
  async (_: void, { extra, rejectWithValue }) => {
    try {
      await extra.api.logout();
    } catch (e) {
      return rejectWithValue(toApiError(e));
    }
  },
);

const authSlice = createSlice({
  name: 'auth',
  initialState: initialAuthState,
  reducers: {
    clearAuthError(state) {
      state.submitStatus = 'idle';
      state.error = null;
    },
  },
  extraReducers: (builder) => {
    builder
      .addCase(fetchMe.pending, (state) => {
        state.status = 'loading';
      })
      .addCase(fetchMe.fulfilled, (state, action) => {
        state.status = 'authenticated';
        state.user = action.payload;
        state.error = null;
      })
      .addCase(fetchMe.rejected, (state) => {
        state.status = 'anonymous';
        state.user = null;
      })
      .addCase(registerUser.pending, (state) => {
        state.submitStatus = 'loading';
        state.error = null;
      })
      .addCase(registerUser.fulfilled, (state, action) => {
        state.submitStatus = 'idle';
        state.status = 'authenticated';
        state.user = action.payload;
        state.error = null;
      })
      .addCase(registerUser.rejected, (state, action) => {
        state.submitStatus = 'failed';
        state.error = action.payload ?? toApiError(action.error);
      })
      .addCase(loginUser.pending, (state) => {
        state.submitStatus = 'loading';
        state.error = null;
      })
      .addCase(loginUser.fulfilled, (state, action) => {
        state.submitStatus = 'idle';
        state.status = 'authenticated';
        state.user = action.payload;
        state.error = null;
      })
      .addCase(loginUser.rejected, (state, action) => {
        state.submitStatus = 'failed';
        state.error = action.payload ?? toApiError(action.error);
      })
      .addCase(logoutUser.fulfilled, (state) => {
        state.status = 'anonymous';
        state.user = null;
        state.submitStatus = 'idle';
        state.error = null;
      });
  },
});

export const { clearAuthError } = authSlice.actions;
export const selectAuth = (state: RootState) => state.auth;
export const selectUser = (state: RootState) => state.auth.user;
export default authSlice.reducer;
