import { useEffect, useState, type ReactNode } from 'react';

export default function BackendConnection({ children }: { children: ReactNode }) {
  const [state, setState] = useState<'checking' | 'ready' | 'offline'>('checking');
  const [attempt, setAttempt] = useState(0);
  useEffect(() => {
    const controller = new AbortController();
    let active = true;
    const timeout = window.setTimeout(() => controller.abort(), 10000);
    setState('checking');
    const api = (import.meta.env.VITE_API_URL || '/api').replace(/\/$/, '');
    const health = api.replace(/\/api$/, '') + '/health';
    fetch(health, { signal: controller.signal, cache: 'no-store' })
      .then(async response => {
        if (!response.ok) throw new Error('Backend unavailable');
        const data = await response.json();
        if (data.status !== 'healthy') throw new Error('Backend not ready');
        if (active) setState('ready');
      })
      .catch(() => { if (active) setState('offline'); })
      .finally(() => window.clearTimeout(timeout));
    return () => { active = false; controller.abort(); window.clearTimeout(timeout); };
  }, [attempt]);

  if (state === 'ready') return <>{children}</>;
  return <main className="min-h-screen flex items-center justify-center p-6 bg-[#101411] text-white">
    <section className="max-w-xl w-full rounded-2xl border border-white/15 p-8 bg-white/5">
      <p className="text-xs tracking-widest uppercase text-green-200 mb-5">RAG · Local Docker + Ollama</p>
      <h1 className="text-3xl font-semibold mb-4">{state === 'checking' ? 'Connecting to the demo…' : 'The live demo is offline'}</h1>
      <p role="status" className="text-white/70 leading-relaxed">{state === 'checking' ? 'Checking whether the document service is available.' : 'This application runs on the owner’s computer. Uploads and answers are available when the computer, Docker, and its secure connection are online.'}</p>
      {state === 'offline' && <button onClick={() => setAttempt(value => value + 1)} className="mt-6 bg-green-200 text-black font-medium rounded-lg px-5 py-3">Try connecting again</button>}
      <a className="block mt-6 text-green-200 underline" href="?view=showcase">View the project and saved example</a>
    </section>
  </main>;
}
