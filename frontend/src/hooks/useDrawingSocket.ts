import { useEffect, useState } from 'react';
import { api } from '../api';
import { useAppDispatch } from '../app/hooks';
import type { Drawing } from '../domain/types';
import { drawingPushed, fetchDrawing } from '../features/drawings/drawingsSlice';
import { usePolling } from './usePolling';

/**
 * Подписывается на обновления задачи через WebSocket /ws/drawings/:id.
 * Если WebSocket недоступен или оборвался, автоматически включает резервный polling.
 */
export function useDrawingSocket(drawingId: string, enabled: boolean) {
  const dispatch = useAppDispatch();
  const [fallbackPolling, setFallbackPolling] = useState(false);

  useEffect(() => {
    if (!enabled || !drawingId) {
      setFallbackPolling(false);
      return undefined;
    }
    const wsUrl = api.wsUrl(drawingId);
    if (!wsUrl || typeof WebSocket === 'undefined') {
      setFallbackPolling(true);
      return undefined;
    }

    let closedByClient = false;
    let opened = false;
    const ws = new WebSocket(wsUrl);

    ws.onopen = () => {
      opened = true;
      setFallbackPolling(false);
    };
    ws.onmessage = (event) => {
      try {
        const msg = JSON.parse(String(event.data)) as { type?: string; drawing?: Drawing };
        if (msg.type === 'drawing' && msg.drawing) {
          dispatch(drawingPushed(msg.drawing));
        }
      } catch {
        /* игнорируем некорректный кадр */
      }
    };
    ws.onerror = () => {
      if (!closedByClient) setFallbackPolling(true);
    };
    ws.onclose = () => {
      if (!closedByClient && (!opened || enabled)) {
        setFallbackPolling(true);
      }
    };

    return () => {
      closedByClient = true;
      ws.close();
    };
  }, [dispatch, drawingId, enabled]);

  usePolling(() => void dispatch(fetchDrawing(drawingId)), 1500, enabled && fallbackPolling);
}
