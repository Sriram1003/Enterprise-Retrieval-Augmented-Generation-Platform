import { useCallback, useEffect, useState } from 'react';

const API_BASE = '/api';

interface DocumentItem {
  id: number;
  original_filename: string;
  content_type: string;
  file_size: number;
  status: string;
  used_ocr: boolean;
  error_message: string | null;
}

interface DocumentListResponse {
  items: DocumentItem[];
}

function DocumentList() {
  const [documents, setDocuments] = useState<DocumentItem[]>([]);
  const [loading, setLoading] = useState(true);

  const fetchDocuments = useCallback(async () => {
    setLoading(true);
    try {
      const response = await fetch(`${API_BASE}/documents`);
      if (!response.ok) throw new Error('Failed to load documents');
      const data = (await response.json()) as DocumentListResponse;
      setDocuments(data.items);
    } catch (error) {
      console.error(error);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void fetchDocuments();
    const refresh = () => void fetchDocuments();
    window.addEventListener('document-uploaded', refresh);
    return () => window.removeEventListener('document-uploaded', refresh);
  }, [fetchDocuments]);

  const handleDelete = async (id: number) => {
    const response = await fetch(`${API_BASE}/documents/${id}`, { method: 'DELETE' });
    if (response.ok) await fetchDocuments();
  };

  return (
    <section className="rounded-lg bg-white p-6 shadow">
      <h2 className="mb-4 text-lg font-semibold">Uploaded Documents</h2>
      {loading ? (
        <p className="text-gray-500">Loading documents...</p>
      ) : documents.length === 0 ? (
        <p className="text-gray-500">No documents uploaded yet.</p>
      ) : (
        <div className="space-y-2">
          {documents.map((document) => (
            <article key={document.id} className="flex items-center justify-between rounded border border-gray-200 p-3">
              <div>
                <p className="font-medium text-gray-900">{document.original_filename}</p>
                <p className="text-xs text-gray-500">
                  {document.content_type} · {(document.file_size / 1024).toFixed(1)} KB · {document.status}
                  {document.used_ocr ? ' · OCR' : ''}
                  {document.error_message ? ` · ${document.error_message}` : ''}
                </p>
              </div>
              <button
                className="rounded px-2 py-1 text-xs text-red-600 hover:bg-red-50"
                onClick={() => void handleDelete(document.id)}
              >
                Delete
              </button>
            </article>
          ))}
        </div>
      )}
    </section>
  );
}

export default DocumentList;
