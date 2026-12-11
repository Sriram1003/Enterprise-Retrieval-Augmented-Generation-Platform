import { authManager } from './client';

const API_BASE = (import.meta.env.VITE_API_URL || '/api').replace(/\/$/, '');
export class ApiProblem extends Error {
  constructor(public readonly kind: 'backend-unavailable' | 'missing-scope' | 'workspace-denied' | 'workspace-load-failed', message: string) {
    super(message);
  }
}
export function workspaceLoadFeedback(failure: unknown): { message: string; retryable: boolean } {
  if (failure instanceof ApiProblem) return {
    message: failure.message,
    retryable: failure.kind === 'backend-unavailable' || failure.kind === 'workspace-load-failed',
  };
  return { message: 'Could not load workspaces. Please retry.', retryable: true };
}
let workspace: number | null = null;
let generation = 0;
export function selectWorkspace(id: number | null) { workspace = id; generation++; window.dispatchEvent(new Event('rag-workspace-changed')); }
export function currentWorkspace() { return workspace; }

export async function apiFetch(path: string, init: RequestInit = {}, scoped = true): Promise<Response> {
  if (!path.startsWith('/') || path.startsWith('//') || path.includes('..')) throw new Error('Invalid API path');
  const user = await authManager?.getUser();
  if (!user || user.expired || !user.access_token) {
    window.dispatchEvent(new Event('rag-session-expired'));
    throw new Error('Please sign in to continue.');
  }
  if (scoped && workspace === null) throw new Error('Select a workspace.');
  const requestGeneration = generation;
  const headers = new Headers(init.headers);
  headers.set('Authorization', `Bearer ${user.access_token}`);
  if (scoped) headers.set('X-Workspace-ID', String(workspace));
  let response: Response;
  try {
    response = await fetch(API_BASE + path, { ...init, headers, credentials: 'omit', redirect: 'error' });
  } catch {
    throw new ApiProblem('backend-unavailable', 'The document service is unavailable. Try again when it is online.');
  }
  if (response.status === 401) {
    await authManager?.removeUser();
    window.dispatchEvent(new Event('rag-session-expired'));
    throw new Error('Your session expired. Please sign in again.');
  }
  if (response.status === 403) {
    const body = await response.json().catch(() => ({}));
    if (body?.detail === 'Insufficient scope') {
      window.dispatchEvent(new Event('rag-missing-scope'));
      throw new ApiProblem('missing-scope', 'Your sign-in lacks the required API permission. Sign out and sign in again.');
    }
    window.dispatchEvent(new Event('rag-access-denied'));
    throw new ApiProblem('workspace-denied', 'You do not have access to this workspace or operation.');
  }
  if (scoped && requestGeneration !== generation) throw new Error('Workspace changed; request discarded.');
  if (!response.ok) {
    const fallback: Record<number, string> = {
      400: 'Invalid upload or request.', 409: 'Workspace quota is full. Delete documents before uploading.',
      413: 'The file or request is too large.', 415: 'Unsupported or invalid document format.',
      422: 'The document or request could not be processed.', 429: 'Too many requests. Please wait and retry.',
      502: 'The answer provider is unavailable. Please retry later.', 503: 'The service is unavailable.',
      504: 'Processing timed out. Try a smaller document or request.',
    };
    const data = await response.json().catch(() => ({}));
    let message = typeof data.detail === 'string' ? data.detail : fallback[response.status] || 'The request failed.';
    const retry = Number(response.headers.get('Retry-After'));
    if (response.status === 429 && Number.isFinite(retry) && retry > 0) message += ` Retry in ${Math.ceil(retry)} seconds.`;
    const id = response.headers.get('X-Request-ID');
    if (id && /^[a-f0-9]{32}$/.test(id)) message += ` Reference: ${id}.`;
    throw new Error(message);
  }
  return response;
}
