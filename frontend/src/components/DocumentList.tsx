import { useCallback, useEffect, useState } from 'react';

import { apiFetch } from '../auth/api';

interface DocumentItem {
  id: number;
  original_filename: string;
  content_type: string;
  file_size: number;
  status: string;
  job_state?: string | null;
  used_ocr: boolean;
  error_message: string | null;
}

interface DocumentListResponse {
  items: DocumentItem[];
  total: number;
}

function DocumentList() {
  const [offset, setOffset] = useState(0);
  const [total, setTotal] = useState(0);
  const [error, setError] = useState<string | null>(null);
  const [documents, setDocuments] = useState<DocumentItem[]>([]);
  const [loading, setLoading] = useState(true);

  const fetchDocuments = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const response = await apiFetch(`/documents?limit=50&offset=${offset}`);
      if (!response.ok) throw new Error('Failed to load documents');
      const data = (await response.json()) as DocumentListResponse;
      setDocuments(data.items);
      setTotal(data.total);
    } catch (error) {
      setError(error instanceof Error ? error.message : 'Could not load documents.');
    } finally {
      setLoading(false);
    }
  }, [offset]);

  useEffect(() => {
    void fetchDocuments();
    const refresh = () => void fetchDocuments();
    window.addEventListener('document-uploaded', refresh);
    return () => window.removeEventListener('document-uploaded', refresh);
  }, [fetchDocuments]);

  const handleDelete = async (id: number) => {
    try {
      const response = await apiFetch(`/documents/${id}`, { method: 'DELETE' });
      if (response.ok) await fetchDocuments();
    } catch (error) { setError(error instanceof Error ? error.message : 'Delete failed.'); }
  };

  return (
    <section className="max-w-4xl mx-auto pt-10 animate-in fade-in duration-500">
      <div className="flex items-center justify-between mb-8">
        <div>
          <h2 className="text-2xl font-semibold tracking-tight text-white mb-1">Knowledge Base</h2>
          <p className="text-[14px] text-white/50">Manage the documents embedded in your semantic index.</p>
        </div>
        <div className="flex items-center gap-2">
          <span className="text-xs font-semibold tracking-widest text-white/30 uppercase">{total} Files</span>
        </div>
      </div>

      {error && <p role="alert" className="text-red-400 mb-4">{error}</p>}
      <div className="bg-white/[0.02] backdrop-blur-2xl border border-white/[0.06] rounded-3xl overflow-hidden shadow-[0_8px_32px_rgba(0,0,0,0.4)] relative z-10">
        {loading ? (
          <div className="flex items-center justify-center p-20">
            <div className="flex items-center gap-3 text-white/40">
              <div className="w-4 h-4 border-2 border-white/20 border-t-white/80 rounded-full animate-spin"></div>
              <span className="text-sm font-medium tracking-wide">Syncing index...</span>
            </div>
          </div>
        ) : documents.length === 0 ? (
          <div className="flex flex-col items-center justify-center p-20 text-center">
            <div className="w-12 h-12 rounded-2xl bg-white/[0.03] flex items-center justify-center mb-4">
              <svg className="w-6 h-6 text-white/20" fill="none" viewBox="0 0 24 24" stroke="currentColor"><path strokeLinecap="round" strokeLinejoin="round" strokeWidth={1.5} d="M19 11H5m14 0a2 2 0 012 2v6a2 2 0 01-2 2H5a2 2 0 01-2-2v-6a2 2 0 012-2m14 0V9a2 2 0 00-2-2M5 11V9a2 2 0 012-2m0 0V5a2 2 0 012-2h6a2 2 0 012 2v2M7 7h10" /></svg>
            </div>
            <p className="text-white/60 font-medium">No documents found</p>
            <p className="text-sm text-white/40 mt-1">Upload a document to build your semantic index.</p>
          </div>
        ) : (
          <div className="divide-y divide-white/[0.06]">
            {documents.map((document) => (
              <article key={document.id} className="flex items-center justify-between p-5 hover:bg-white/[0.02] transition-colors group">
                <div className="flex items-center gap-4">
                  <div className="w-10 h-10 rounded-xl bg-white/[0.04] border border-white/[0.05] flex items-center justify-center">
                    <svg className="w-5 h-5 text-white/50" fill="none" viewBox="0 0 24 24" stroke="currentColor">
                      <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={1.5} d="M9 12h6m-6 4h6m2 5H7a2 2 0 01-2-2V5a2 2 0 012-2h5.586a1 1 0 01.707.293l5.414 5.414a1 1 0 01.293.707V19a2 2 0 01-2 2z" />
                    </svg>
                  </div>
                  <div>
                    <p className="font-medium text-[15px] text-white/90 truncate max-w-sm sm:max-w-md">{document.original_filename}</p>
                    <div className="flex items-center gap-2 mt-1">
                      <p className="text-[12px] text-white/40 font-mono tracking-tight">{(document.file_size / 1024).toFixed(1)} KB</p>
                      <span className="w-1 h-1 rounded-full bg-white/20"></span>
                      <span className={`text-[11px] font-semibold tracking-wider uppercase ${document.status === 'completed' ? 'text-emerald-400/80' : 'text-blue-400/80'}`}>
                        {document.job_state || document.status}
                      </span>
                      {document.used_ocr && (
                        <>
                          <span className="w-1 h-1 rounded-full bg-white/20"></span>
                          <span className="text-[10px] uppercase font-bold tracking-widest text-amber-500/70 bg-amber-500/10 px-1.5 py-0.5 rounded">OCR</span>
                        </>
                      )}
                      {document.error_message && (
                        <>
                          <span className="w-1 h-1 rounded-full bg-white/20"></span>
                          <span className="text-[11px] text-red-400 max-w-[150px] truncate" title={document.error_message}>Error</span>
                        </>
                      )}
                    </div>
                  </div>
                </div>
                <button
                  className="opacity-0 group-hover:opacity-100 rounded-lg p-2 text-white/40 hover:text-red-400 hover:bg-red-500/10 transition-all border border-transparent"
                  onClick={() => void handleDelete(document.id)}
                  title="Delete Document"
                >
                  <svg className="w-4 h-4" fill="none" viewBox="0 0 24 24" stroke="currentColor">
                    <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M19 7l-.867 12.142A2 2 0 0116.138 21H7.862a2 2 0 01-1.995-1.858L5 7m5 4v6m4-6v6m1-10V4a1 1 0 00-1-1h-4a1 1 0 00-1 1v3M4 7h16" />
                  </svg>
                </button>
              </article>
            ))}
          </div>
        )}
      </div>
      {(offset > 0 || offset + 50 < total) && <div className="flex justify-between mt-4 text-white/70">
        <button disabled={offset === 0} onClick={() => setOffset(Math.max(0, offset - 50))}>Previous</button>
        <button disabled={offset + 50 >= total} onClick={() => setOffset(offset + 50)}>Next</button>
      </div>}
    </section>
  );
}

export default DocumentList;
