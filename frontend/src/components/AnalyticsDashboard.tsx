import { useEffect, useState } from 'react';

const API_BASE = '/api';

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

  if (loading) return <div className="rounded-lg bg-white p-6 shadow">Loading analytics...</div>;
  if (error) return <div className="rounded-lg border border-red-200 bg-red-50 p-4 text-red-700">{error}</div>;
  if (!data) return null;

  const cards = [
    ['Total Documents', data.total_documents],
    ['Total Chunks', data.total_chunks],
    ['Total Searches', data.total_searches],
    ['Avg Retrieval Time', `${data.average_retrieval_time_ms.toFixed(1)}ms`],
    ['Avg Similarity Score', data.average_similarity_score.toFixed(4)],
    ['OCR Success Rate', `${data.ocr_success_rate.toFixed(1)}%`],
    ['Failed Ingestions', data.failed_ingestions],
  ];

  return (
    <section className="rounded-lg bg-white p-6 shadow">
      <div className="mb-4 flex items-center justify-between">
        <h2 className="text-lg font-semibold">Analytics Dashboard</h2>
        <button className="rounded bg-gray-100 px-3 py-1 text-sm hover:bg-gray-200" onClick={() => void fetchAnalytics()}>
          Refresh
        </button>
      </div>
      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-3">
        {cards.map(([label, value]) => (
          <div key={label} className="rounded border border-gray-200 p-4">
            <p className="text-sm text-gray-500">{label}</p>
            <p className="mt-1 text-2xl font-bold text-gray-900">{value}</p>
          </div>
        ))}
      </div>
    </section>
  );
}

export default AnalyticsDashboard;
