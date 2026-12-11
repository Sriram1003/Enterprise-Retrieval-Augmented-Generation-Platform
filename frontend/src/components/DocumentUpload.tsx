import { useEffect, useRef, useState } from 'react';

import { apiFetch, currentWorkspace } from '../auth/api';
import { uploadProblem } from './uploadRules';
import { watchJob } from './jobTracking';

function DocumentUpload() {
  const pendingKey = useRef<string | null>(null);
  const [trackingJob, setTrackingJob] = useState<string | null>(() => {
    const workspace = currentWorkspace();
    return workspace === null ? null : localStorage.getItem(`rag-upload-job-${workspace}`);
  });
  const [maxBytes, setMaxBytes] = useState<number | null>(null);
  useEffect(() => {
    let active = true;
    apiFetch('/documents/limits').then(res => res.json()).then(data => {
      if (active) setMaxBytes(data.max_upload_bytes);
    }).catch(error => { if (active) setMessage(`Error: ${error.message}`); });
    return () => { active = false; };
  }, []);
  const [uploading, setUploading] = useState(false);
  const [message, setMessage] = useState<string | null>(null);

  useEffect(() => {
    if (!trackingJob) return;
    const workspace = currentWorkspace();
    const stopTracking = watchJob(
      async signal => {
        const response = await apiFetch(`/documents/jobs/${trackingJob}`, { signal });
        return response.json();
      },
      job => {
        const labels: Record<string, string> = {
          queued: 'Queued for processing.', processing: 'Processing document.',
          indexing: 'Indexing document.', verifying: 'Verifying index.',
        };
        if (job.state === 'completed') {
          setMessage('Document uploaded and ingested successfully.');
          if (workspace !== null) localStorage.removeItem(`rag-upload-job-${workspace}`);
          setTrackingJob(null);
          window.dispatchEvent(new CustomEvent('document-uploaded'));
          return;
        }
        if (job.state === 'failed' || job.state === 'recovery_required') {
          setMessage(job.state === 'failed' ? 'Error: Document processing failed. Review the document and retry.' :
            'Error: Document needs operator recovery before it can be searched.');
          if (workspace !== null) localStorage.removeItem(`rag-upload-job-${workspace}`);
          setTrackingJob(null);
          window.dispatchEvent(new CustomEvent('document-uploaded'));
          return;
        }
        setMessage(labels[job.state] || 'Waiting for processing.');
        window.dispatchEvent(new CustomEvent('document-uploaded'));
      },
      error => {
        if (error instanceof Error && error.message.includes('Job not found')) {
          if (workspace !== null) localStorage.removeItem(`rag-upload-job-${workspace}`);
          setTrackingJob(null);
          setMessage('Error: The saved processing job is no longer available. Check Documents.');
          return;
        }
        setMessage(`Error: ${error instanceof Error ? error.message : 'Could not check processing status.'}`);
      },
    );
    const stop = () => stopTracking();
    window.addEventListener('rag-workspace-changed', stop);
    window.addEventListener('rag-session-expired', stop);
    return () => {
      stop();
      window.removeEventListener('rag-workspace-changed', stop);
      window.removeEventListener('rag-session-expired', stop);
    };
  }, [trackingJob]);

  const handleUpload = async (e: React.FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    const form = e.currentTarget;
    const fileInput = form.elements.namedItem('file') as HTMLInputElement;
    const file = fileInput?.files?.[0];
    if (!file || maxBytes === null) return;
    const problem = uploadProblem(file, maxBytes);
    if (problem) { setMessage(`Error: ${problem}`); return; }

    setUploading(true);
    setMessage(null);
    const formData = new FormData();
    formData.append('file', file);

    try {
      pendingKey.current ??= crypto.randomUUID();
      const res = await apiFetch(`/documents/upload`, { method: 'POST', body: formData,
        headers: { 'Idempotency-Key': pendingKey.current } });
      if (!res.ok) {
        const err = await res.json();
        throw new Error(err.detail || 'Upload failed');
      }
      const result = await res.json();
      if (res.status !== 202 || !/^[0-9a-f-]{36}$/.test(result.id)) throw new Error('Upload was not accepted.');
      setMessage('Queued for processing.');
      const workspace = currentWorkspace();
      if (workspace !== null) localStorage.setItem(`rag-upload-job-${workspace}`, result.id);
      setTrackingJob(result.id);
      pendingKey.current = null;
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
              onChange={() => { pendingKey.current = null; }}
              accept=".pdf,.docx,.txt"
              className="absolute inset-0 w-full h-full opacity-0 cursor-pointer z-10"
            />
            <svg className="w-10 h-10 text-white/30 mb-4 group-hover:text-white/50 transition-colors" fill="none" viewBox="0 0 24 24" stroke="currentColor">
              <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={1.5} d="M7 16a4 4 0 01-.88-7.903A5 5 0 1115.9 6L16 6a5 5 0 011 9.9M15 13l-3-3m0 0l-3 3m3-3v12" />
            </svg>
            <p className="text-[13px] font-medium text-white/70">Click to upload or drag and drop</p>
            <p className="text-[11px] text-white/40 mt-1">PDF, DOCX, or TXT · {maxBytes === null ? 'Checking size limit…' : `up to ${maxBytes / 1048576} MiB`}</p>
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
              disabled={uploading || trackingJob !== null || maxBytes === null}
              className="px-6 py-2.5 bg-white text-black text-[13px] font-medium rounded-full hover:bg-gray-200 disabled:opacity-50 transition-all shadow-lg flex items-center gap-2"
            >
              {uploading ? (
                <>
                  <div className="w-3.5 h-3.5 border-2 border-black/30 border-t-black rounded-full animate-spin"></div>
                  Uploading...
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
