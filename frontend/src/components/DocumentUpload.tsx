import { useState } from 'react';

const API_BASE = import.meta.env.VITE_API_URL || '/api';

function DocumentUpload() {
  const [uploading, setUploading] = useState(false);
  const [message, setMessage] = useState<string | null>(null);

  const handleUpload = async (e: React.FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    const form = e.currentTarget;
    const fileInput = form.elements.namedItem('file') as HTMLInputElement;
    const file = fileInput?.files?.[0];
    if (!file) return;

    setUploading(true);
    setMessage(null);
    const formData = new FormData();
    formData.append('file', file);

    try {
      const res = await fetch(`${API_BASE}/documents/upload`, { method: 'POST', body: formData });
      if (!res.ok) {
        const err = await res.json();
        throw new Error(err.detail || 'Upload failed');
      }
      setMessage('Document uploaded and ingested successfully.');
      form.reset();
      window.dispatchEvent(new CustomEvent('document-uploaded'));
    } catch (err: any) {
      setMessage(`Error: ${err.message}`);
    } finally {
      setUploading(false);
    }
  };

  return (
    <div className="max-w-2xl mx-auto pt-10 animate-in fade-in duration-500">
      <div className="mb-8 text-center">
        <h2 className="text-2xl font-semibold tracking-tight text-white mb-2">Upload Knowledge</h2>
        <p className="text-[15px] text-white/50">Add new documents to the semantic index for retrieval.</p>
      </div>

      <div className="bg-white/[0.02] backdrop-blur-2xl border border-white/[0.06] rounded-3xl p-8 sm:p-10 shadow-[0_8px_32px_rgba(0,0,0,0.4)] relative z-10">
        <form onSubmit={handleUpload} className="space-y-8">
          <div className="flex flex-col items-center justify-center w-full h-48 border-2 border-dashed border-white/[0.08] rounded-2xl bg-white/[0.01] hover:bg-white/[0.03] transition-colors relative group">
            <input
              type="file"
              name="file"
              accept=".pdf,.docx,.txt"
              className="absolute inset-0 w-full h-full opacity-0 cursor-pointer z-10"
            />
            <svg className="w-10 h-10 text-white/30 mb-4 group-hover:text-white/50 transition-colors" fill="none" viewBox="0 0 24 24" stroke="currentColor">
              <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={1.5} d="M7 16a4 4 0 01-.88-7.903A5 5 0 1115.9 6L16 6a5 5 0 011 9.9M15 13l-3-3m0 0l-3 3m3-3v12" />
            </svg>
            <p className="text-[13px] font-medium text-white/70">Click to upload or drag and drop</p>
            <p className="text-[11px] text-white/40 mt-1">PDF, DOCX, or TXT up to 10MB</p>
          </div>
          
          <div className="flex items-center justify-between pt-2">
            <div className="flex-1">
              {message && (
                <p className={`text-[12px] font-medium tracking-wide flex items-center gap-2 ${message.startsWith('Error') ? 'text-red-400' : 'text-emerald-400'}`}>
                  {message.startsWith('Error') ? (
                    <svg className="w-4 h-4" fill="none" viewBox="0 0 24 24" stroke="currentColor"><path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M12 8v4m0 4h.01M21 12a9 9 0 11-18 0 9 9 0 0118 0z" /></svg>
                  ) : (
                    <svg className="w-4 h-4" fill="none" viewBox="0 0 24 24" stroke="currentColor"><path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M5 13l4 4L19 7" /></svg>
                  )}
                  {message}
                </p>
              )}
            </div>
            <button
              type="submit"
              disabled={uploading}
              className="px-6 py-2.5 bg-white text-black text-[13px] font-medium rounded-full hover:bg-gray-200 disabled:opacity-50 transition-all shadow-lg flex items-center gap-2"
            >
              {uploading ? (
                <>
                  <div className="w-3.5 h-3.5 border-2 border-black/30 border-t-black rounded-full animate-spin"></div>
                  Ingesting...
                </>
              ) : 'Process Document'}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}

export default DocumentUpload;
