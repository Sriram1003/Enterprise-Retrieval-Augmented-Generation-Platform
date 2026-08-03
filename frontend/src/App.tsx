import { useState } from 'react';
import DocumentUpload from './components/DocumentUpload';
import SearchPanel from './components/SearchPanel';
import AnalyticsDashboard from './components/AnalyticsDashboard';
import DocumentList from './components/DocumentList';

type Tab = 'search' | 'upload' | 'analytics';

function App() {
  const [activeTab, setActiveTab] = useState<Tab>('search');
  const tabs = [
    { key: 'search' as Tab, label: 'Search' },
    { key: 'upload' as Tab, label: 'Upload' },
    { key: 'analytics' as Tab, label: 'Analytics' },
  ];

  return (
    <div className="min-h-screen bg-gray-50">
      <header className="bg-white shadow-sm border-b border-gray-200">
        <div className="max-w-7xl mx-auto px-4 py-4 sm:px-6 lg:px-8">
          <h1 className="text-2xl font-bold text-gray-900">RAG Platform</h1>
          <p className="text-sm text-gray-500 mt-1">
            AI-Powered Semantic Search & Retrieval-Augmented Generation
          </p>
        </div>
        <nav className="bg-white border-b border-gray-200">
          <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8">
            <div className="flex space-x-4">
              {tabs.map((tab) => (
                <button
                  key={tab.key}
                  onClick={() => setActiveTab(tab.key)}
                  className={`px-4 py-2 text-sm font-medium rounded-t-lg transition-colors ${activeTab === tab.key ? 'bg-blue-50 text-blue-700 border-b-2 border-blue-500' : 'text-gray-500 hover:text-gray-700'}`}
                >
                  {tab.label}
                </button>
              ))}
            </div>
          </div>
        </nav>
      </header>

      <main className="max-w-7xl mx-auto px-4 py-6 sm:px-6 lg:px-8">
        {activeTab === 'search' && <SearchPanel />}
        {activeTab === 'upload' && (
          <div className="space-y-6">
            <DocumentUpload />
            <DocumentList />
          </div>
        )}
        {activeTab === 'analytics' && <AnalyticsDashboard />}
      </main>
    </div>
  );
}

export default App;
