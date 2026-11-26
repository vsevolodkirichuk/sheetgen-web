import { useEffect, useRef } from 'react';

/**
 * Вызывает callback каждые intervalMs, пока enabled = true. На этапе 4 опрос заменит WebSocket,
 * интерфейс компонента от этого не изменится.
 */
export function usePolling(callback: () => void, intervalMs: number, enabled: boolean) {
  const saved = useRef(callback);
  useEffect(() => {
    saved.current = callback;
  }, [callback]);

  useEffect(() => {
    if (!enabled) return undefined;
    const id = window.setInterval(() => saved.current(), intervalMs);
    return () => window.clearInterval(id);
  }, [enabled, intervalMs]);
}
