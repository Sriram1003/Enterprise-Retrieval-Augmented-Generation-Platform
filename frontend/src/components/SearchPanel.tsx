import { useState, useRef, useEffect } from 'react';

const API_BASE = '/api';

interface Source {
  document_id: number;
  document_name: string;
  chunk_id: number;
  chunk_position: number;
  similarity_score: number;
}

interface RetrievedChunk extends Source {
  text: string;
  keyword_score: number;
}

interface SearchResult {
  answer: string;
  sources: Source[];
  retrieved_chunks: RetrievedChunk[];
  latency_ms: number;
}

interface ChatMessage {
  role: 'user' | 'assistant';
  content: string;
  result?: SearchResult;
}

function SearchPanel() {
  const [query, setQuery] = useState('');
  const [topK, setTopK] = useState(5);
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  
  const endRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    endRef.current?.scrollIntoView({ behavior: 'smooth' });
  }, [messages]);

  const handleSearch = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!query.trim()) return;

    const currentQuery = query.trim();
    setQuery('');
    
    // Build chat_history for API
    const chatHistory = messages.map(m => ({ role: m.role, content: m.content }));
    
    const newMessages = [...messages, { role: 'user' as const, content: currentQuery }];
    setMessages(newMessages);
    setLoading(true);
    setError(null);

    try {
      const res = await fetch(`${API_BASE}/search`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ query: currentQuery, top_k: topK, chat_history: chatHistory }),
      });
      if (!res.ok) {
        const err = await res.json();
        throw new Error(err.detail || 'Search failed');
      }
      const data: SearchResult = await res.json();
      setMessages([...newMessages, { role: 'assistant', content: data.answer, result: data }]);
    } catch (err: any) {
      setError(err.message);
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="flex flex-col h-[80vh]">
      <div className="bg-white rounded-t-lg shadow p-4 border-b">
        <div className="flex items-center justify-between">
          <h2 className="text-lg font-semibold">Semantic Chat</h2>
          <div className="flex items-center gap-2">
            <label htmlFor="topK" className="text-sm font-medium text-gray-700">
              Retrieval K:
            </label>
            <select
              id="topK"
              value={topK}
              onChange={(e) => setTopK(Number(e.target.value))}
              className="px-2 py-1 border border-gray-300 rounded text-sm focus:ring-blue-500"
            >
              {[1, 3, 5, 10, 15, 20].map((n) => (
                <option key={n} value={n}>{n}</option>
              ))}
            </select>
          </div>
        </div>
      </div>

      <div className="flex-1 bg-gray-50 p-4 overflow-y-auto space-y-4">
        {messages.length === 0 && (
          <div className="text-center text-gray-500 mt-10">
            Ask a question based on your uploaded documents. I will remember our conversation context!
          </div>
        )}
        
        {messages.map((msg, idx) => (
          <div key={idx} className={`flex ${msg.role === 'user' ? 'justify-end' : 'justify-start'}`}>
            <div className={`max-w-[80%] rounded-lg p-4 shadow ${msg.role === 'user' ? 'bg-blue-600 text-white' : 'bg-white text-gray-800'}`}>
              <p className="whitespace-pre-wrap">{msg.content}</p>
              
              {msg.result && msg.result.sources.length > 0 && (
                <div className="mt-4 pt-3 border-t border-gray-100">
                  <p className="text-xs font-semibold text-gray-500 mb-2">SOURCES ({msg.result.latency_ms.toFixed(0)}ms)</p>
                  <ul className="space-y-1 text-xs text-gray-500">
                    {msg.result.sources.map((src, i) => (
                      <li key={i}>
                        [{i + 1}] {src.document_name} (Chunk {src.chunk_position}, RRF Score: {src.similarity_score.toFixed(4)})
                      </li>
                    ))}
                  </ul>
                </div>
              )}
            </div>
          </div>
        ))}
        {loading && (
          <div className="flex justify-start">
            <div className="bg-white text-gray-500 rounded-lg p-4 shadow text-sm flex items-center gap-2">
              <span className="animate-pulse">Thinking...</span>
            </div>
          </div>
        )}
        {error && (
          <div className="bg-red-50 text-red-700 p-3 rounded-lg text-sm text-center">
            {error}
          </div>
        )}
        <div ref={endRef} />
      </div>

      <div className="bg-white rounded-b-lg shadow p-4 border-t">
        <form onSubmit={handleSearch} className="flex gap-4">
          <input
            type="text"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            className="flex-1 px-4 py-2 border border-gray-300 rounded-lg focus:ring-2 focus:ring-blue-500"
            placeholder="Type your message..."
            disabled={loading}
          />
          <button
            type="submit"
            disabled={loading || !query.trim()}
            className="px-6 py-2 bg-blue-600 text-white font-medium rounded-lg hover:bg-blue-700 disabled:opacity-50 transition-colors"
          >
            Send
          </button>
        </form>
      </div>
    </div>
  );
}

export default SearchPanel;
