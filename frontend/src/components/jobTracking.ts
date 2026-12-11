export type JobStatus = { state: string; error_code: string | null };

export function watchJob(
  fetchJob: (signal: AbortSignal) => Promise<JobStatus>,
  onStatus: (job: JobStatus) => void,
  onError: (error: unknown) => void,
): () => void {
  let active = true;
  let delay = 2000;
  let timer: ReturnType<typeof setTimeout> | undefined;
  let controller: AbortController | undefined;
  async function poll() {
    if (!active) return;
    controller = new AbortController();
    try {
      const job = await fetchJob(controller.signal);
      if (!active) return;
      onStatus(job);
      if (['completed', 'failed', 'recovery_required'].includes(job.state)) {
        active = false;
        return;
      }
      delay = Math.min(10000, Math.ceil(delay * 1.5));
    } catch (error) {
      if (!active) return;
      onError(error);
      delay = Math.min(10000, delay * 2);
    }
    if (active) timer = setTimeout(() => void poll(), delay);
  }
  void poll();
  return () => {
    active = false;
    if (timer) clearTimeout(timer);
    controller?.abort();
  };
}
