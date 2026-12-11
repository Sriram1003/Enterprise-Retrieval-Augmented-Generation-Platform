import { afterEach, expect, test, vi } from 'vitest';
import { watchJob } from './jobTracking';

afterEach(() => { vi.useRealTimers(); });

test('polls with bounded backoff and stops at completion', async () => {
  vi.useFakeTimers();
  const fetch = vi.fn().mockResolvedValueOnce({ state: 'queued', error_code: null })
    .mockResolvedValueOnce({ state: 'processing', error_code: null })
    .mockResolvedValueOnce({ state: 'completed', error_code: null });
  const statuses: string[] = [];
  watchJob(fetch, job => statuses.push(job.state), () => { throw new Error('unexpected'); });
  await vi.waitFor(() => expect(statuses).toEqual(['queued']));
  await vi.advanceTimersByTimeAsync(3000);
  expect(statuses).toEqual(['queued', 'processing']);
  await vi.advanceTimersByTimeAsync(4500);
  expect(statuses).toEqual(['queued', 'processing', 'completed']);
  await vi.advanceTimersByTimeAsync(20000);
  expect(fetch).toHaveBeenCalledTimes(3);
});

test('stop aborts an active status request and prevents further polling', async () => {
  vi.useFakeTimers();
  const fetch = vi.fn((_signal: AbortSignal) => new Promise<{state:string;error_code:null}>(() => {}));
  const onStatus = vi.fn();
  const stop = watchJob(fetch, onStatus, vi.fn());
  const signal = fetch.mock.calls[0][0];
  stop();
  expect(signal.aborted).toBe(true);
  await vi.advanceTimersByTimeAsync(20000);
  expect(fetch).toHaveBeenCalledTimes(1);
  expect(onStatus).not.toHaveBeenCalled();
});
