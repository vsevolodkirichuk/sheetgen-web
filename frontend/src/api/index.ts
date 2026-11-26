import { createMockApi } from './mockApi';

/** Единственный экземпляр API. На этапе 4 здесь появится HTTP-клиент с тем же интерфейсом. */
export const api = createMockApi();
