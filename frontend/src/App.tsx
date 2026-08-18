import { useState, useEffect } from 'react';
import DocumentUpload from './components/DocumentUpload';
import SearchPanel from './components/SearchPanel';
import AnalyticsDashboard from './components/AnalyticsDashboard';
import DocumentList from './components/DocumentList';
import RagBackground from './components/RagBackground';

type View = 'search' | 'documents' | 'upload' | 'analytics';

function App() {
  const [activeView, setActiveView] = useState<View>('search');
  const [isSidebarOpen, setIsSidebarOpen] = useState(false);

  // Close sidebar on mobile when view changes
  useEffect(() => {
    setIsSidebarOpen(false);
  }, [activeView]);

  return (
    <div className="relative min-h-screen font-sans selection:bg-white/20 selection:text-white bg-[#050505] overflow-hidden flex flex-col">
      <RagBackground />
      
      {/* Top Header Shell */}
      <header className="relative z-30 h-14 bg-black/40 backdrop-blur-2xl border-b border-white/[0.06] flex items-center justify-between px-4 sm:px-6">
        <div className="flex items-center gap-4">
          <button 
            className="md:hidden text-gray-400 hover:text-white transition-colors"
            onClick={() => setIsSidebarOpen(!isSidebarOpen)}
          >
            <svg className="w-5 h-5" fill="none" viewBox="0 0 24 24" stroke="currentColor">
              <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={1.5} d="M4 6h16M4 12h16M4 18h16" />
            </svg>
          </button>
          <div className="flex items-center gap-3">
            <div className="w-5 h-5 rounded-[4px] bg-gradient-to-tr from-white/80 to-white/20 flex items-center justify-center shadow-[0_0_15px_rgba(255,255,255,0.1)]">
              <div className="w-2 h-2 rounded-full bg-[#050505]"></div>
            </div>
            <h1 className="text-[15px] font-medium tracking-tight text-white">RAG Platform</h1>
          </div>
        </div>
      </header>

      {/* Main Layout Workspace */}
      <div className="relative z-20 flex flex-1 h-[calc(100vh-3.5rem)]">
        
        {/* Left Sidebar */}
        <aside className={`absolute inset-y-0 left-0 z-40 w-64 bg-black/60 backdrop-blur-2xl border-r border-white/[0.06] transform transition-transform duration-300 ease-in-out md:relative md:translate-x-0 ${isSidebarOpen ? 'translate-x-0' : '-translate-x-full'}`}>
          <div className="flex flex-col h-full py-6 px-4 gap-8 overflow-y-auto">
            
            <div className="space-y-2">
              <h3 className="px-3 text-[11px] font-semibold tracking-[0.12em] text-white/30 uppercase mb-3">Search</h3>
              <button
                onClick={() => setActiveView('search')}
                className={`w-full flex items-center gap-3 px-3 py-2 rounded-lg text-sm font-medium transition-all duration-200 ${activeView === 'search' ? 'bg-white/[0.06] text-white shadow-sm' : 'text-white/60 hover:bg-white/[0.03] hover:text-white/90'}`}
              >
                <svg className="w-4 h-4 opacity-70" fill="none" viewBox="0 0 24 24" stroke="currentColor">
                  <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={1.5} d="M21 21l-6-6m2-5a7 7 0 11-14 0 7 7 0 0114 0z" />
                </svg>
                Semantic Search
              </button>
            </div>

            <div className="space-y-2">
              <h3 className="px-3 text-[11px] font-semibold tracking-[0.12em] text-white/30 uppercase mb-3">Knowledge</h3>
              <button
                onClick={() => setActiveView('documents')}
                className={`w-full flex items-center gap-3 px-3 py-2 rounded-lg text-sm font-medium transition-all duration-200 ${activeView === 'documents' ? 'bg-white/[0.06] text-white shadow-sm' : 'text-white/60 hover:bg-white/[0.03] hover:text-white/90'}`}
              >
                <svg className="w-4 h-4 opacity-70" fill="none" viewBox="0 0 24 24" stroke="currentColor">
                  <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={1.5} d="M19 11H5m14 0a2 2 0 012 2v6a2 2 0 01-2 2H5a2 2 0 01-2-2v-6a2 2 0 012-2m14 0V9a2 2 0 00-2-2M5 11V9a2 2 0 012-2m0 0V5a2 2 0 012-2h6a2 2 0 012 2v2M7 7h10" />
                </svg>
                Documents
              </button>
              <button
                onClick={() => setActiveView('upload')}
                className={`w-full flex items-center gap-3 px-3 py-2 rounded-lg text-sm font-medium transition-all duration-200 ${activeView === 'upload' ? 'bg-white/[0.06] text-white shadow-sm' : 'text-white/60 hover:bg-white/[0.03] hover:text-white/90'}`}
              >
                <svg className="w-4 h-4 opacity-70" fill="none" viewBox="0 0 24 24" stroke="currentColor">
                  <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={1.5} d="M4 16v1a3 3 0 003 3h10a3 3 0 003-3v-1m-4-8l-4-4m0 0L8 8m4-4v12" />
                </svg>
                Upload Files
              </button>
            </div>

            <div className="space-y-2">
              <h3 className="px-3 text-[11px] font-semibold tracking-[0.12em] text-white/30 uppercase mb-3">System</h3>
              <button
                onClick={() => setActiveView('analytics')}
                className={`w-full flex items-center gap-3 px-3 py-2 rounded-lg text-sm font-medium transition-all duration-200 ${activeView === 'analytics' ? 'bg-white/[0.06] text-white shadow-sm' : 'text-white/60 hover:bg-white/[0.03] hover:text-white/90'}`}
              >
                <svg className="w-4 h-4 opacity-70" fill="none" viewBox="0 0 24 24" stroke="currentColor">
                  <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={1.5} d="M9 19v-6a2 2 0 00-2-2H5a2 2 0 00-2 2v6a2 2 0 002 2h2a2 2 0 002-2zm0 0V9a2 2 0 012-2h2a2 2 0 012 2v10m-6 0a2 2 0 002 2h2a2 2 0 002-2m0 0V5a2 2 0 012-2h2a2 2 0 012 2v14a2 2 0 01-2 2h-2a2 2 0 01-2-2z" />
                </svg>
                Analytics
              </button>
            </div>
          </div>
        </aside>

        {/* Mobile Sidebar Overlay */}
        {isSidebarOpen && (
          <div 
            className="md:hidden fixed inset-0 bg-black/50 z-30" 
            onClick={() => setIsSidebarOpen(false)}
          ></div>
        )}

        {/* Main Content Area */}
        <main className="flex-1 h-full overflow-y-auto overflow-x-hidden p-4 sm:p-6 lg:p-10 relative">
          <div className="max-w-4xl mx-auto h-full">
            {activeView === 'search' && <SearchPanel />}
            {activeView === 'upload' && <DocumentUpload />}
            {activeView === 'documents' && <DocumentList />}
            {activeView === 'analytics' && <AnalyticsDashboard />}
          </div>
        </main>
      </div>
    </div>
  );
}

export default App;
