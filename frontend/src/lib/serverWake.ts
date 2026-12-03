import { useEffect, useState } from 'react';
import { API_BASE } from '../api/client';

/**
 * Free hosting plans put the API to sleep when idle, and waking it can take a minute or more.
 * Sign-in screens call this on mount so the server starts waking while the person types.
 * The response is ignored; failures are harmless.
 */
export function useWakeApi(): void {
  useEffect(() => {
    const controller = new AbortController();
    fetch(`${API_BASE}/health`, { signal: controller.signal, cache: 'no-store' }).catch(() => undefined);
    return () => controller.abort();
  }, []);
}

/** True once `busy` has lasted longer than `delayMs`, so the page can explain the wait. */
export function useSlowNotice(busy: boolean, delayMs = 4000): boolean {
  const [slow, setSlow] = useState(false);
  useEffect(() => {
    if (!busy) {
      setSlow(false);
      return undefined;
    }
    const timer = window.setTimeout(() => setSlow(true), delayMs);
    return () => window.clearTimeout(timer);
  }, [busy, delayMs]);
  return slow;
}

export const SLOW_SERVER_MESSAGE =
  'The server is waking up after a quiet period. This can take a minute or two on the current hosting plan; keep this page open.';
