import { beforeEach, expect, test, vi } from 'vitest';

const mocks = vi.hoisted(() => ({ getUser: vi.fn(), removeUser: vi.fn() }));
vi.mock('./client', () => ({ authManager: mocks }));
import { ApiProblem, apiFetch, selectWorkspace, workspaceLoadFeedback } from './api';

beforeEach(() => {
  vi.stubGlobal('window', new EventTarget());
  vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response('{}')));
  mocks.getUser.mockResolvedValue({ access_token: 'signed-test-token', expired: false });
  mocks.removeUser.mockReset();
  selectWorkspace(7);
});

test('adds bearer and workspace without overriding multipart content type', async () => {
  await apiFetch('/documents/upload', { method: 'POST', body: new FormData() });
  const [url, init] = vi.mocked(fetch).mock.calls[0];
  expect(url).toBe('/api/documents/upload');
  const headers = new Headers(init?.headers);
  expect(headers.get('Authorization')).toBe('Bearer signed-test-token');
  expect(headers.get('X-Workspace-ID')).toBe('7');
  expect(headers.has('Content-Type')).toBe(false);
  expect(init?.redirect).toBe('error');
  expect(init?.credentials).toBe('omit');
});

test('rejects expired sessions before sending a request', async () => {
  mocks.getUser.mockResolvedValue({ expired: true });
  const event = vi.fn(); window.addEventListener('rag-session-expired', event);
  await expect(apiFetch('/documents')).rejects.toThrow('sign in');
  expect(fetch).not.toHaveBeenCalled(); expect(event).toHaveBeenCalledOnce();
});

test('rejects missing workspace but permits authenticated workspace discovery', async () => {
  selectWorkspace(null);
  await expect(apiFetch('/documents')).rejects.toThrow('workspace');
  await apiFetch('/workspaces', {}, false);
  expect(new Headers(vi.mocked(fetch).mock.calls[0][1]?.headers).has('X-Workspace-ID')).toBe(false);
});

test('401 clears session and signals the gate', async () => {
  vi.mocked(fetch).mockResolvedValue(new Response('', { status: 401 }));
  const event = vi.fn(); window.addEventListener('rag-session-expired', event);
  await expect(apiFetch('/documents')).rejects.toThrow('expired');
  expect(mocks.removeUser).toHaveBeenCalledOnce(); expect(event).toHaveBeenCalledOnce();
});

test('403 clears workspace access through the gate event', async () => {
  vi.mocked(fetch).mockResolvedValue(new Response('', { status: 403 }));
  const event = vi.fn(); window.addEventListener('rag-access-denied', event);
  await expect(apiFetch('/documents')).rejects.toThrow('access');
  expect(event).toHaveBeenCalledOnce();
});

test('missing API scope is distinguished from workspace denial', async () => {
  vi.mocked(fetch).mockResolvedValue(new Response(JSON.stringify({ detail: 'Insufficient scope' }), { status: 403 }));
  const scopeEvent = vi.fn(); const deniedEvent = vi.fn();
  window.addEventListener('rag-missing-scope', scopeEvent);
  window.addEventListener('rag-access-denied', deniedEvent);
  await expect(apiFetch('/workspaces', {}, false)).rejects.toMatchObject({ kind: 'missing-scope' });
  expect(scopeEvent).toHaveBeenCalledOnce(); expect(deniedEvent).not.toHaveBeenCalled();
});

test('network failure is identified without exposing transport details', async () => {
  vi.mocked(fetch).mockRejectedValue(new Error('private network detail'));
  await expect(apiFetch('/workspaces', {}, false)).rejects.toMatchObject({ kind: 'backend-unavailable' });
  await expect(apiFetch('/workspaces', {}, false)).rejects.not.toThrow('private network detail');
});

test('workspace retry is available for outages but not permission failures', () => {
  expect(workspaceLoadFeedback(new ApiProblem('backend-unavailable', 'Offline')).retryable).toBe(true);
  expect(workspaceLoadFeedback(new ApiProblem('workspace-load-failed', 'Retry')).retryable).toBe(true);
  expect(workspaceLoadFeedback(new ApiProblem('missing-scope', 'Sign in again')).retryable).toBe(false);
  expect(workspaceLoadFeedback(new ApiProblem('workspace-denied', 'Denied')).retryable).toBe(false);
  expect(workspaceLoadFeedback(new Error('private server detail')).message).not.toContain('private server detail');
});

test('discards a response when the workspace changes in flight', async () => {
  vi.mocked(fetch).mockImplementation(async () => { selectWorkspace(8); return new Response('{}'); });
  await expect(apiFetch('/documents')).rejects.toThrow('discarded');
});

test.each(['https://attacker.invalid', '//attacker.invalid', '/../other'])('does not send credentials to %s', async path => {
  await expect(apiFetch(path)).rejects.toThrow('Invalid API path');
  expect(fetch).not.toHaveBeenCalled();
});

test.each([409, 413, 415, 422, 502, 503, 504])('surfaces HTTP %s as a failed operation', async status => {
  vi.mocked(fetch).mockResolvedValue(new Response(JSON.stringify({ detail: 'Safe actionable failure' }), { status }));
  await expect(apiFetch('/search')).rejects.toThrow('Safe actionable failure');
});

test('rate limit feedback includes retry time and correlation reference', async () => {
  vi.mocked(fetch).mockResolvedValue(new Response('{}', { status: 429, headers: { 'Retry-After': '23', 'X-Request-ID': 'a'.repeat(32) } }));
  await expect(apiFetch('/documents/upload')).rejects.toThrow('Retry in 23 seconds. Reference:');
});

test('non-JSON upstream errors use a safe fallback', async () => {
  vi.mocked(fetch).mockResolvedValue(new Response('<html>proxy failure</html>', { status: 502 }));
  await expect(apiFetch('/search')).rejects.toThrow('answer provider is unavailable');
});
