---
title: Enterprise AI Semantic Search & RAG Platform
emoji: 🔍
colorFrom: blue
colorTo: indigo
sdk: docker
app_port: 7860
pinned: false
---

# Enterprise AI Semantic Search & RAG Platform

A production-grade Retrieval-Augmented Generation (RAG) platform featuring **Hybrid Retrieval (Dense Vector + BM25)**, **Cross-Encoder Reranking**, **OCR-capable document ingestion**, and **strictly grounded citations** with a verifiable proof matrix.

**Project Showcase:** [https://enterprise-retrieval-augmented-gene.vercel.app/](https://enterprise-retrieval-augmented-gene.vercel.app/)

---


## Interview presentation setup

The primary setup is local Docker + Ollama. The Vercel deployment opens the interactive workspace when its configured backend passes a health check; otherwise it displays an offline screen. The portfolio remains available at `?view=showcase`.

- Run `docker compose up --build -d`, then `docker exec rag-ollama ollama pull llama3.2:3b`.
- In `frontend/`, run `npm ci` and `npm run dev`. Open `http://localhost:5173` for interactive search, uploads, documents, and analytics.
- Open `http://localhost:5173/?view=showcase` to preview the portfolio locally.
- `npm run build` generates the interactive frontend and portfolio for Vercel. Use `frontend` as the Vercel root directory, `npm run build` as the build command, and `dist` as the output directory. Set `VITE_API_URL` to a securely accessible backend URL ending in `/api`. Never put secret access tokens in VITE variables: they are public browser code. A remote tunnel and authentication must be configured before remote access is enabled.
- A recorded walkthrough is still pending. The page includes a clearly labeled excerpt from a verified local query rather than a simulated live search.
## Architecture

```mermaid
flowchart LR
    Docs["PDF / DOCX / TXT"] --> OCR["OCR & Extraction (pypdf / Tesseract)"]
    OCR --> Chunk["Semantic Chunking (512 tokens)"]
    Chunk --> Embed["BAAI/bge-small-en-v1.5 (384-d)"]
    Embed --> Qdrant[("Qdrant Vector DB")]
    Chunk --> BM25["BM25 Sparse Index"]

    Query["User Query"] --> Dual["Hybrid Search (Dense + BM25 + RRF)"]
    Qdrant --> Dual
    BM25 --> Dual
    Dual --> Rerank["Cross-Encoder Reranker (ms-marco-MiniLM-L-6-v2)"]
    Rerank --> LLM["LLM (Ollama / Gemini / OpenAI)"]
    LLM --> Answer["Grounded Answer + Verification Table"]
```

---

## Dual-Mode Deployment

Switch between local inference and cloud services through environment configuration. Initial local setup requires downloads; subsequent inference can run offline.

### Mode A — 100% Local & Offline (Docker + Ollama + Cloudflare Tunnel)

Runs completely offline with zero external API calls using local `BAAI/bge-small-en-v1.5` embeddings, local Qdrant, SQLite, and Ollama (`llama3.2:3b`).

1. **Start the stack:**
   ```bash
   docker compose up --build -d
   ```
2. **Pull the local LLM into the Ollama container:**
   ```bash
   docker exec -it rag-ollama ollama pull llama3.2:3b
   ```
3. **Verify health:**
   ```bash
   curl http://localhost:8000/health
   ```
4. *(Optional)* **Expose to your Vercel frontend via Cloudflare Tunnel:**
   ```bash
   cloudflared tunnel --url http://localhost:8000
   ```
   Set the generated `https://*.trycloudflare.com/api` URL as `VITE_API_URL` in your Vercel project settings.

---

### Mode B — Cloud Hosting

Cloud services have plan limits and do not guarantee free, always-on operation. Hugging Face currently requires a paid subscription to create Docker Spaces; CPU Basic sleeps after 48 hours of inactivity. See https://huggingface.co/docs/hub/spaces-overview and https://huggingface.co/docs/huggingface_hub/guides/manage-spaces.
- **Frontend:** Vercel (`https://enterprise-retrieval-augmented-gene.vercel.app/`)
- **Backend:** Hugging Face Spaces (Docker SDK, CPU Basic hardware, port `7860`; check subscription requirements)
- **Vector DB:** Qdrant Cloud (1 GB free cluster)
- **Database:** Neon PostgreSQL (free tier)
- **LLM:** Google Gemini API (free tier)

1. **Create a Hugging Face Space** using the **Docker** SDK and push this repository directly. The root [`Dockerfile`](Dockerfile) and the YAML frontmatter at the top of this `README.md` (`sdk: docker`, `app_port: 7860`) configure Hugging Face Spaces automatically with zero manual edits:
   ```yaml
   sdk: docker
   app_port: 7860
   ```
2. **Configure Space Secrets / Environment Variables:**
   ```env
   LLM_PROVIDER=gemini
   LLM_MODEL=gemini-2.5-flash
   GEMINI_API_KEY=your-gemini-api-key
   DATABASE_URL=postgresql+psycopg://user:password@ep-host.neon.tech/neondb?sslmode=require
   QDRANT_URL=https://your-cluster.aws.cloud.qdrant.io:6333
   QDRANT_API_KEY=your-qdrant-cloud-api-key
   SEED_SAMPLE_DOCS=true
   CORS_ORIGINS=http://localhost:5173,https://enterprise-retrieval-augmented-gene.vercel.app
   ```
3. **Connect Frontend:** Point `VITE_API_URL` on Vercel to your Hugging Face Space URL (`https://<user>-<space>.hf.space/api`) and redeploy the frontend. Use the plain origin URL for `CORS_ORIGINS`, without Markdown link formatting.

---

## Production Hardening Features

- **Deep Health Check (`GET /health`)**: Verifies SQL database connectivity (`SELECT 1`), Qdrant collection status, and configured LLM provider/model. This endpoint does not test LLM reachability; verify generation with a live search.
- **Upload Guardrails**: Enforces `MAX_UPLOAD_SIZE_MB` (`413 Payload Too Large`) and restricts file types to `.pdf`, `.docx`, `.txt` (`415 Unsupported Media Type`).
- **IP Rate Limiting (`slowapi`)**: `20/minute` on `/api/search` and `10/minute` on `/api/documents/upload`.
- **Auto-Seeding**: Automatically ingests sample architecture and security policy documents on first startup when `SEED_SAMPLE_DOCS=true`.
