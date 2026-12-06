import { useState } from 'react';
import './showcase.css';

const repo = 'https://github.com/Sriram1003/Enterprise-Retrieval-Augmented-Generation-Platform';
const steps = [
  ['01', 'Ingest', 'Extract text from PDF, DOCX, and TXT, with an OCR path for scanned PDFs.'],
  ['02', 'Retrieve', 'Embed passages with BGE, retrieve from Qdrant, and combine vector ranking with BM25 scoring.'],
  ['03', 'Rerank', 'Score candidate passages against the question with a cross-encoder.'],
  ['04', 'Generate', 'Ask a local Ollama model to answer from the retrieved context and provide evidence.'],
];

export default function Showcase() {
  const [answerOpen, setAnswerOpen] = useState(false);
  return <div className="showcase">
    <a className="skip-link" href="#main">Skip to content</a>
    <header className="showcase-nav"><a href="#" className="wordmark">RAG<span> / LOCAL</span></a><nav aria-label="Main navigation"><a href="#architecture">Architecture</a><a href="#demo">Demo</a><a href={repo} target="_blank" rel="noreferrer">GitHub ↗</a></nav></header>
    <main id="main">
      <section className="hero showcase-wrap">
        <div className="eyebrow"><span /> LOCAL INFERENCE · DOCKER + OLLAMA</div>
        <h1>Your documents.<br /><em>Your machine.</em><br />Answers with evidence.</h1>
        <p className="hero-copy">A retrieval-augmented generation project built to explore document search, source-backed answers, and reproducible deployment. Run the backend and language model together on your own computer.</p>
        <div className="actions"><a className="primary" href="#demo">Explore the example ↓</a><a className="secondary" href={repo} target="_blank" rel="noreferrer">Explore the code ↗</a></div>
        <div className="terminal" aria-label="Docker stack"><div className="terminal-bar"><span>LOCAL STACK</span><span>docker compose</span></div><p><b>01</b> rag-backend <small>FastAPI · retrieval · ingestion</small></p><p><b>02</b> rag-ollama <small>llama3.2:3b · local generation</small></p><div className="terminal-foot">Named volumes preserve model weights, documents, and indexes.</div></div>
      </section>
      <section className="verification showcase-wrap" aria-label="Verified development results"><div><strong>13 / 13</strong><span>Backend tests passed</span></div><div><strong>2 documents</strong><span>Seeded and searchable</span></div><div><strong>46.6 seconds</strong><span>One observed local search</span></div><p>Verified December 6, 2026. One sample run, not a performance benchmark. Latency varies with hardware and workload.</p></section>
      <section id="architecture" className="showcase-wrap section"><div className="eyebrow">THE PIPELINE</div><h2>From a document<br />to a supported answer.</h2><div className="pipeline">{steps.map(([number, title, detail]) => <article key={number}><span className="step-number">{number}</span><h3>{title}</h3><p>{detail}</p></article>)}</div><p className="note">BM25 currently scores the vector-retrieved candidates. Independent corpus-wide keyword retrieval is a future improvement.</p></section>
      <section id="demo" className="showcase-wrap section demo-grid"><div><div className="eyebrow">EXAMPLE, NOT A LIVE ENDPOINT</div><h2>See what the<br />system retrieved.</h2><p>This example comes from the local end-to-end verification. This public showcase does not upload files or send queries to a running model.</p><p className="note">A recorded walkthrough has not been added yet. The complete interactive app runs locally.</p></div><div className="answer-card"><span className="card-label">QUESTION</span><h3>What are the upload size limit and supported file formats?</h3><button className="primary" aria-expanded={answerOpen} aria-controls="sample-answer" onClick={() => setAnswerOpen(!answerOpen)}>{answerOpen ? 'Hide verified example −' : 'Reveal verified example +'}</button>{answerOpen && <div id="sample-answer"><span className="card-label">OBSERVED ANSWER · EXCERPT</span><p>The upload size limit for documents is 50 MB, and the supported file formats are .pdf, .docx, and .txt.</p><blockquote>“all document ingestion endpoints enforce a strict maximum file size of 50 MB”</blockquote><p className="source">Source: enterprise_security_compliance_policy.txt · chunk 1</p><p className="note">The original response included an evidence table but missed requested inline citations. Citation consistency remains an improvement area.</p></div>}</div></section>
      <section className="showcase-wrap section learning-grid"><div><div className="eyebrow">WHY DOCKER?</div><h2>Built to learn.<br />Packaged to reproduce.</h2><p>Docker gives this project a practical environment for learning container images, service networking, persistent storage, and operational debugging.</p></div><ul><li><b>Two services, one Compose stack</b><span>The backend reaches Ollama through the container network.</span></li><li><b>Persistent state</b><span>Named volumes keep model weights, SQLite, Qdrant, and uploads between restarts.</span></li><li><b>Practical safeguards</b><span>Upload extension and size checks, request rate limits, and database health checks.</span></li><li><b>Explicit tradeoffs</b><span>Initial setup needs internet downloads. Local inference uses your hardware; generation and citation quality still need evaluation.</span></li></ul></section>
      <section id="run" className="showcase-wrap section run-section"><div className="eyebrow">TRY IT LOCALLY</div><h2>Bring the stack<br />to your machine.</h2><p>Install Docker Desktop and Node.js, clone the repository, then run these commands from its root.</p><pre><code>{`docker compose up --build -d\ndocker exec rag-ollama ollama pull llama3.2:3b\ncd frontend\nnpm ci\nnpm run dev`}</code></pre><p>Open <code>http://localhost:5173</code> for the interactive app. The backend is available at <code>http://localhost:8000</code>.</p><a className="secondary" href={`${repo}#readme`} target="_blank" rel="noreferrer">Read the full setup guide ↗</a></section>
    </main><footer className="showcase-wrap">RAG / LOCAL <span>Public showcase on Vercel. Inference on your machine.</span><a href={repo} target="_blank" rel="noreferrer">Source code ↗</a></footer>
  </div>;
}
