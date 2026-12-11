import { useEffect, useState, type ReactNode } from 'react';
import { authConfigured, authManager, initializeAuth, signOut } from './client';
import { ApiProblem, apiFetch, selectWorkspace, workspaceLoadFeedback } from './api';

type Workspace = { id: number; name: string };

export default function AuthGate({ children }: { children: ReactNode }) {
  const [signedIn, setSignedIn] = useState(false);
  const [ready, setReady] = useState(false);
  const [workspaces, setWorkspaces] = useState<Workspace[]>([]);
  const [selected, setSelected] = useState<number | null>(null);
  const [error, setError] = useState('');
  const [retryable, setRetryable] = useState(false);
  const [busy, setBusy] = useState(false);

  function choose(id: number | null) { selectWorkspace(id); setSelected(id); }
  async function loadWorkspaces(isActive: () => boolean = () => true) {
    setBusy(true); setError(''); setRetryable(false);
    try {
      const response = await apiFetch('/workspaces', {}, false);
      if (!response.ok) throw new ApiProblem('workspace-load-failed', 'Could not load workspaces. Please retry.');
      const items: Workspace[] = await response.json();
      if (isActive()) { setWorkspaces(items); choose(items[0]?.id ?? null); }
    } catch (failure) {
      if (isActive()) {
        const feedback = workspaceLoadFeedback(failure);
        setError(feedback.message);
        setRetryable(feedback.retryable);
      }
    } finally { if (isActive()) setBusy(false); }
  }
  useEffect(() => {
    let active = true;
    const expire = () => { choose(null); setSignedIn(false); setWorkspaces([]); setRetryable(false); setError('Your session expired. Please sign in again.'); };
    const deny = () => { choose(null); setWorkspaces([]); setRetryable(false); setError('Workspace access denied. Sign out and sign in again if your access changed.'); };
    const missingScope = () => { choose(null); setWorkspaces([]); setRetryable(false); setError('Your sign-in lacks the required API permission. Sign out and sign in again.'); };
    window.addEventListener('rag-session-expired', expire);
    window.addEventListener('rag-access-denied', deny);
    window.addEventListener('rag-missing-scope', missingScope);
    authManager?.events.addAccessTokenExpired(expire);
    const params = new URLSearchParams(window.location.search);
    const wasCallback = params.has('code') || params.has('error');
    initializeAuth().then(async () => {
      const user = await authManager?.getUser();
      if (!active || !user || user.expired) return;
      setSignedIn(true);
      await loadWorkspaces(() => active);
    }).catch(() => { if (active) setError(wasCallback ? 'The sign-in callback could not be completed. Please try signing in again.' : 'Could not check your sign-in session. Please try signing in again.'); })
      .finally(() => { if (active) setReady(true); });
    return () => {
      active = false;
      window.removeEventListener('rag-session-expired', expire);
      window.removeEventListener('rag-access-denied', deny);
      window.removeEventListener('rag-missing-scope', missingScope);
      authManager?.events.removeAccessTokenExpired(expire);
    };
  }, []);

  async function createWorkspace() {
    setBusy(true); setError('');
    try {
      const response = await apiFetch('/workspaces', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ name: 'My workspace' }) }, false);
      if (!response.ok) throw new Error('Could not create workspace.');
      const item: Workspace = await response.json();
      setWorkspaces(items => [...items, item]); choose(item.id);
    } catch (e) { setError(e instanceof Error ? e.message : 'Request failed.'); }
    finally { setBusy(false); }
  }

  if (signedIn && selected !== null) return <>
    <div className="flex items-center justify-end gap-3 p-3 bg-[#101411] text-white border-b border-white/15">
      <label>Workspace <select aria-label="Workspace" className="bg-[#101411] border rounded p-1" value={selected} onChange={e => choose(Number(e.target.value))}>
        {workspaces.map(w => <option value={w.id} key={w.id}>{w.name}</option>)}
      </select></label>
      <button onClick={() => { choose(null); setSignedIn(false); void signOut(); }}>Sign out</button>
    </div>
    <div key={selected}>{children}</div>
  </>;

  return <main className="min-h-screen flex items-center justify-center p-6 bg-[#101411] text-white">
    <section className="max-w-xl w-full rounded-2xl border border-white/15 p-8 bg-white/5">
      <h1 className="text-3xl font-semibold mb-4">Enterprise RAG workspace</h1>
      <p role="status" className="text-white/70 mb-4">{!authConfigured ? 'Secure sign-in is not configured yet. The project showcase remains available.' : !ready ? 'Checking your session…' : signedIn ? 'Create a private workspace to upload and search your documents.' : 'Sign in to access your documents and answers.'}</p>
      {error && <p role="alert" className="mb-4">{error}</p>}
      {authConfigured && ready && (!signedIn ? <button className="bg-green-200 text-black rounded-lg px-5 py-3" onClick={() => { void authManager?.signinRedirect().catch(() => setError('Could not start Cognito sign-in. Please try again.')); }}>Sign in</button> : <>
        {retryable ? <button disabled={busy} className="bg-green-200 text-black rounded-lg px-5 py-3" onClick={() => void loadWorkspaces()}>Retry workspace connection</button> : !error && <button disabled={busy} className="bg-green-200 text-black rounded-lg px-5 py-3" onClick={() => void createWorkspace()}>Create my workspace</button>}
        <button className="ml-4" onClick={() => { choose(null); setSignedIn(false); void signOut(); }}>Sign out</button>
      </>)}
      <a href="?view=showcase" className="block mt-6 text-green-200 underline">View the project showcase</a>
    </section>
  </main>;
}
