import { createHttpApi } from './httpApi';

/** Единственный экземпляр HTTP-клиента API (URL задаётся через VITE_API_URL). */
export const api = createHttpApi(import.meta.env.VITE_API_URL ?? '');
