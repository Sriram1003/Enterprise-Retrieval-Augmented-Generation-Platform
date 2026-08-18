import { useEffect, useState } from 'react';

const API_BASE = import.meta.env.VITE_API_URL || '/api';

interface Analytics {
  total_documents: number;
  total_chunks: number;
  total_searches: number;
  average_retrieval_time_ms: number;
  average_similarity_score: number;
  ocr_success_rate: number;
  failed_ingestions: number;
}

function AnalyticsDashboard() {
  const [data, setData] = useState<Analytics | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const fetchAnalytics = async () => {
    setLoading(true);
    setError(null);
    try {
      const response = await fetch(`${API_BASE}/analytics`);
      if (!response.ok) throw new Error('Failed to load analytics');
      setData((await response.json()) as Analytics);
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : 'Failed to load analytics');
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    void fetchAnalytics();
  }, []);

  if (loading) return (
    <div className="max-w-4xl mx-auto pt-10">
      <div className="flex items-center gap-3 text-white/40">
        <div className="w-4 h-4 border-2 border-white/20 border-t-white/80 rounded-full animate-spin"></div>
        <span className="text-sm font-medium tracking-wide">Connecting to telemetry...</span>
      </div>
    </div>
  );
  
  if (error) return (
    <div className="max-w-4xl mx-auto pt-10">
      <div className="rounded-xl border border-red-500/20 bg-red-500/10 p-5 text-red-400 backdrop-blur-md">
        {error}
      </div>
    </div>
  );
  
  if (!data) return null;

  const cards = [
    ['Total Documents', data.total_documents],
    ['Total Chunks', data.total_chunks],
    ['Total Searches', data.total_searches],
    ['Avg Retrieval Time', `${data.average_retrieval_time_ms.toFixed(1)}ms`],
    ['Avg Similarity', data.average_similarity_score.toFixed(4)],
    ['OCR Success Rate', `${data.ocr_success_rate.toFixed(1)}%`],
    ['Failed Ingestions', data.failed_ingestions],
  ];

  return (
    <section className="max-w-4xl mx-auto pt-10 animate-in fade-in duration-500">
      <div className="flex items-center justify-between mb-10">
        <div>
          <h2 className="text-2xl font-semibold tracking-tight text-white mb-1">System Telemetry</h2>
          <p className="text-[14px] text-white/50">Real-time metrics for your semantic intelligence layer.</p>
        </div>
        <button 
          className="rounded-full bg-white/5 border border-white/[0.06] px-4 py-2 text-xs font-semibold uppercase tracking-widest text-white/70 hover:bg-white/10 hover:text-white transition-all shadow-lg flex items-center gap-2" 
          onClick={() => void fetchAnalytics()}
        >
          <svg className="w-3.5 h-3.5" fill="none" viewBox="0 0 24 24" stroke="currentColor"><path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M4 4v5h.582m15.356 2A8.001 8.001 0 004.582 9m0 0H9m11 11v-5h-.581m0 0a8.003 8.003 0 01-15.357-2m15.357 2H15" /></svg>
          Refresh
        </button>
      </div>
      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-4">
        {cards.map(([label, value], i) => (
          <div key={label} className={`rounded-3xl border border-white/[0.06] bg-white/[0.02] p-6 backdrop-blur-2xl shadow-[0_8px_32px_rgba(0,0,0,0.3)] ${i === 0 ? 'lg:col-span-2' : ''} ${i === 1 ? 'lg:col-span-2' : ''}`}>
            <p className="text-[11px] text-white/40 font-semibold tracking-[0.1em] uppercase mb-4">{label}</p>
            <p className="text-4xl font-semibold tracking-tight text-white/90">{value}</p>
          </div>
        ))}
      </div>
    </section>
  );
}

export default AnalyticsDashboard;
