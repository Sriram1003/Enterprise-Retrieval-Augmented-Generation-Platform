import { useState, useRef, useEffect } from 'react';

import { apiFetch } from '../auth/api';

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

  const handleSearch = async (submitQuery: string) => {
    if (!submitQuery.trim()) return;

    const currentQuery = submitQuery.trim();
    if (currentQuery.length > 2000) { setError('Queries are limited to 2,000 characters.'); return; }
    setQuery('');
    
    // Build chat_history for API
    const chatHistory = messages.slice(-10).map(m => ({ role: m.role, content: m.content.slice(0, 2000) }));
    
    const newMessages = [...messages, { role: 'user' as const, content: currentQuery }];
    setMessages(newMessages);
    setLoading(true);
    setError(null);

    try {
      const res = await apiFetch(`/search`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ query: currentQuery, top_k: topK, chat_history: chatHistory }),
        signal: AbortSignal.timeout(180000),
      });
      if (!res.ok) {
        const err = await res.json();
        throw new Error(err.detail || 'Search failed');
      }
      const data: SearchResult = await res.json();
      setMessages([...newMessages, { role: 'assistant', content: data.answer, result: data }]);
    } catch (err: any) {
      setError(err instanceof TypeError || err.name === 'TimeoutError'
        ? 'The local demo could not be reached or took too long. The owner’s computer, Docker, and secure connection must be online. Please try again later.'
        : err.message);
    } finally {
      setLoading(false);
    }
  };

  const onFormSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    void handleSearch(query);
  };

  return (
    <div className="flex flex-col h-full relative">
      {/* Chat Area */}
      <div className="flex-1 overflow-y-auto pb-40 space-y-10 scrollbar-hide pt-6">
        {messages.length === 0 && (
          <div className="flex flex-col items-center justify-center h-full pt-10 pb-20 animate-in fade-in duration-1000">
            <h2 className="text-3xl font-semibold tracking-tight text-white mb-3">Ask your knowledge.</h2>
            <p className="text-[15px] text-white/50 text-center max-w-sm leading-relaxed">
              Search across your connected documents using semantic retrieval and AI generation.
            </p>
          </div>
        )}
        
        {messages.map((msg, idx) => (
          <div key={idx} className="animate-in fade-in slide-in-from-bottom-2 duration-500">
            {msg.role === 'user' ? (
              <div className="flex justify-end">
                <div className="max-w-[75%]">
                  <p className="text-[11px] font-semibold tracking-widest text-white/30 uppercase mb-2 text-right">You</p>
                  <div className="rounded-2xl rounded-tr-sm bg-white/10 text-white p-4.5 px-5 shadow-[0_4px_24px_rgba(0,0,0,0.2)] backdrop-blur-xl border border-white/[0.08]">
                    <p className="text-[15px] whitespace-pre-wrap leading-relaxed">{msg.content}</p>
                  </div>
                </div>
              </div>
            ) : (
              <div className="flex justify-start">
                <div className="max-w-[90%]">
                  <p className="text-[11px] font-semibold tracking-widest text-blue-400 uppercase mb-2">Knowledge Base</p>
                  <div className="rounded-2xl rounded-tl-sm bg-black/40 text-white/90 p-6 shadow-[0_4px_30px_rgba(0,0,0,0.3)] backdrop-blur-xl border border-white/[0.06]">
                    <p className="text-[15px] whitespace-pre-wrap leading-relaxed">{msg.content}</p>
                    
                    {msg.result && msg.result.sources.length > 0 && (
                      <div className="mt-8 pt-5 border-t border-white/[0.04]">
                        <div className="flex flex-wrap items-center gap-4 text-[11px] font-semibold tracking-widest text-white/30 uppercase mb-3">
                          <span>Grounded in {msg.result.sources.length} sources</span>
                          <span className="w-1 h-1 rounded-full bg-white/20"></span>
                          <span>{msg.result.latency_ms.toFixed(0)}ms retrieval</span>
                        </div>
                        <div className="flex flex-wrap gap-2">
                          {msg.result.sources.map((src, i) => (
                            <div 
                              key={i} 
                              className="group relative flex items-center gap-2 px-3 py-1.5 rounded-md bg-white/[0.03] border border-white/[0.05] hover:bg-white/[0.06] transition-colors cursor-pointer"
                              title={`Chunk ${src.chunk_position} - RRF: ${src.similarity_score.toFixed(4)}`}
                            >
                              <span className="text-[10px] text-white/40 font-mono">[{i + 1}]</span>
                              <span className="text-xs text-white/70 font-medium truncate max-w-[200px] group-hover:text-white transition-colors">{src.document_name}</span>
                            </div>
                          ))}
                        </div>
                      </div>
                    )}
                  </div>
                </div>
              </div>
            )}
          </div>
        ))}

        {loading && (
          <div className="flex justify-start animate-in fade-in duration-300">
            <div className="max-w-[80%]">
              <p className="text-[11px] font-semibold tracking-widest text-blue-400 uppercase mb-2">System Telemetry</p>
              <div className="rounded-2xl rounded-tl-sm bg-black/30 border border-white/[0.04] p-5 shadow-xl backdrop-blur-md flex items-center gap-4">
                <div className="w-4 h-4 border-2 border-blue-500/30 border-t-blue-500 rounded-full animate-spin"></div>
                <div className="flex flex-col">
                  <span className="text-sm font-medium text-white/80">Searching semantic index...</span>
                  <span className="text-[11px] text-white/40 mt-0.5 tracking-wide">Retrieving top {topK} most relevant knowledge chunks</span>
                </div>
              </div>
            </div>
          </div>
        )}

        {error && (
          <div className="bg-red-500/10 text-red-400 border border-red-500/20 p-4 rounded-xl text-sm animate-in fade-in">
            {error}
          </div>
        )}
        <div ref={endRef} />
      </div>

      {/* Floating Command Composer */}
      <div className="absolute bottom-6 left-0 right-0 z-20">
        <form 
          onSubmit={onFormSubmit} 
          className="relative max-w-3xl mx-auto rounded-2xl bg-white/[0.045] border border-white/[0.09] shadow-[0_10px_40px_rgba(0,0,0,0.35)] backdrop-blur-2xl transition-all duration-300 focus-within:bg-white/[0.06] focus-within:border-white/[0.15] overflow-hidden"
        >
          <input
            type="text"
            value={query}
            maxLength={2000}
            onChange={(e) => setQuery(e.target.value)}
            className="w-full bg-transparent text-[15px] text-white placeholder-white/40 px-6 py-5 focus:outline-none"
            placeholder="Ask anything about your knowledge..."
            disabled={loading}
          />
          <div className="flex items-center justify-between px-4 pb-3">
            <div className="flex items-center gap-4 px-2">
              {messages.length > 0 && <button type="button" disabled={loading} className="text-xs text-white/50 hover:text-white" onClick={() => { setMessages([]); setError(null); }}>Clear chat</button>}
              <div className="flex items-center gap-1.5 text-white/40 group">
                <span className="text-[10px] font-semibold tracking-wider uppercase">Retrieval K</span>
                <div className="relative">
                  <select
                    id="topK"
                    value={topK}
                    onChange={(e) => setTopK(Number(e.target.value))}
                    className="appearance-none pl-2 pr-5 py-0.5 bg-transparent rounded text-xs font-medium text-white/70 hover:text-white/90 hover:bg-white/[0.08] focus:ring-1 focus:ring-white/20 focus:outline-none transition-all cursor-pointer [&>option]:bg-[#0a0a0a]"
                  >
                    {[1, 3, 5, 10, 15, 20].map((n) => (
                      <option key={n} value={n}>{n}</option>
                    ))}
                  </select>
                  <svg className="w-3 h-3 text-white/40 absolute right-1 top-1/2 -translate-y-1/2 pointer-events-none group-hover:text-white/70" fill="none" viewBox="0 0 24 24" stroke="currentColor">
                    <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M19 9l-7 7-7-7" />
                  </svg>
                </div>
              </div>
            </div>
            <button
              type="submit"
              disabled={loading || !query.trim()}
              className="w-8 h-8 rounded-full bg-white text-black flex items-center justify-center hover:bg-gray-200 disabled:opacity-30 disabled:hover:bg-white transition-all transform active:scale-95"
            >
              <svg className="w-4 h-4" fill="none" viewBox="0 0 24 24" stroke="currentColor">
                <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2.5} d="M5 10l7-7m0 0l7 7m-7-7v18" />
              </svg>
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}

export default SearchPanel;
