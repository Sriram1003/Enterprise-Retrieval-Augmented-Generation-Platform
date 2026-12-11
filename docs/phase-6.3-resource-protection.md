# Phase 6.3 — Resource protection and workload hardening

## 1. Implementation summary

Implemented in source on 2026-12-09 for the existing single-process FastAPI/SQLite/embedded-Qdrant architecture. The target AWS region remains Sydney (`ap-southeast-2`), with no AWS resources, account changes or deployment performed.

This phase adds bounded HTTP bodies and file validation, isolated processing workers, OCR limits, authenticated rate budgets, workspace quotas, bounded model inference, sanitized errors and private Docker service networking. Phase 6.2 JWT verification, membership checks, legacy quarantine and SQL revalidation of retrieved vectors remain in place.

**Status: suitable for review and progression to Phase 6.4, not approval for public deployment.** Strict end-to-end storage deadlines, hard parser memory containment and remote-provider cancellation remain limitations, detailed below. Real Cognito integration and the existing-data migration are still pending.

No existing project database, uploaded document or vector index was migrated, deleted or changed. `project_document.md` was left untouched. Existing containers were not rebuilt or restarted. No commit, push, paid model call or public deployment was executed.

## 2. Files created and modified in this phase

Created:

- `backend/app/protection.py`: rate windows, admission counters, quota lock, safe errors and structured logging.
- `backend/app/request_guard.py`: authentication before heavy request bodies, bounded spooling, request IDs and workload admission.
- `backend/app/workers.py`: bounded persistent subprocess pool, deadlines and tree termination.
- `backend/app/windows_job.py`: Windows Job Object containment with kill-on-close behavior.
- `backend/app/services/file_validation.py`: filename, signature, UTF-8 and DOCX archive validation.
- `backend/app/services/model_cache.py`: synchronized embedding and reranker initialization/reuse.
- `backend/tests/test_resource_protection.py`: resource, concurrency, cleanup and provider-control tests.
- `frontend/src/components/uploadRules.ts` and `uploadRules.test.ts`: server-sized client upload checks.
- This report.

Modified:

- Backend `config.py`, `auth.py`, `main.py`, `schemas/api.py`, document/search routes, and document, embedding, OCR, RAG, search, seed and vector services.
- Backend test bootstrap, existing provider tests and existing security-test mock targets.
- Frontend authenticated request helper and its tests, upload/document-list/search components, and Vite's local proxy targets.
- `.env.example` and `docker-compose.yml`.

Phase 6.2 was already uncommitted. Files such as identity models, database migrations, frontend authentication configuration and package manifests appearing in Git status are not automatically new Phase 6.3 changes. No broad dependency upgrade was performed in this phase.

## 3. Approved security findings addressed

The approved F3/F4/F5/F7 scope is addressed through the controls below; F6 is limited to private service ports and supporting local network configuration.

| Area | Previous exposure | Implemented control |
|---|---|---|
| Uploads | Whole-file reads and extension-only checks | Pre-parser streamed byte limit, bounded multipart form, signatures and archive validation |
| OCR/parsing | Whole-PDF rendering and unbounded processing | Page/image/text/chunk limits, per-page watchdog, isolated workers and total processing deadline |
| Workloads | IP-only upload/search throttling and no quotas | Verified-user budgets, non-queued admission and locked SQL quota reservation |
| Inference | Repeated model loads and weak provider bounds | Cached model instances, bounded prompt/output, provider timeouts and disabled SDK retries |
| Errors | Raw exception strings or provider errors returned as answers | Safe error codes/statuses, correlation IDs, allowlisted internal logs |
| Service ports | Host-published Ollama and broadly bound backend | Private Ollama and loopback backend binding in Compose source |

These controls reduce exposure; they do not constitute an independent penetration test or a production security certification.

## 4. Configurable resource limits

Settings use environment variables. Defaults and example configuration are aligned; **an existing `.env` or deployment variable overrides the default**. Existing private environment files were not edited. Review effective values before any separately approved restart.

| Environment variable | Pilot default | Meaning |
|---|---:|---|
| `MAX_UPLOAD_SIZE_MB` | 10 | Actual document bytes, in MiB |
| `BODY_TIMEOUT_SECONDS` | 30 | Total time to receive the bounded request body |
| `MAX_PDF_PAGES` | 100 | PDF page ceiling |
| `MAX_OCR_PAGES` | 30 | Pages requiring OCR per PDF |
| `OCR_PAGE_TIMEOUT_SECONDS` | 30 | Whole OCR page deadline, including rendering and OCR subprocesses |
| `INGESTION_TIMEOUT_SECONDS` | 180 | Processing lease deadline; storage caveat below |
| `MAX_CONCURRENT_INGESTIONS` | 1 | One ingestion slot; intentionally pinned to one for this pilot |
| `MAX_CONCURRENT_SEARCHES` | 2 | Search slots; excess requests receive 429 |
| `MAX_IMAGE_DIMENSION` | 2,400 | Maximum rendered width or height |
| `MAX_IMAGE_PIXELS` | 6,000,000 | Maximum rendered image area |
| `MAX_EXTRACTED_CHARS` | 500,000 | Extracted document text ceiling |
| `MAX_DOCUMENT_CHUNKS` | 400 | Chunk ceiling; excess documents fail rather than being truncated |
| `MAX_DOCX_EXPANDED_MB` | 30 | Cumulative expanded archive bytes, in MiB |
| `MAX_DOCX_ENTRIES` | 500 | Archive entry ceiling |
| `MAX_ZIP_RATIO` | 100 | Maximum declared expanded/compressed ratio per entry |
| `UPLOAD_REQUESTS_PER_MINUTE` | 5 | Authenticated user's upload attempts |
| `SEARCH_REQUESTS_PER_MINUTE` | 15 | Authenticated user's search attempts |
| `READ_REQUESTS_PER_MINUTE` | 60 | Shared user budget for listing, analytics, limits and workspace reads |
| `DELETE_REQUESTS_PER_MINUTE` | 10 | User's delete budget |
| `WORKSPACE_REQUESTS_PER_MINUTE` | 3 | User's workspace-creation budget |
| `IP_REQUESTS_PER_MINUTE` | 120 | Transport-peer request budget |
| `MAX_WORKSPACE_DOCUMENTS` | 50 | Workspace document records, including processing/failed records |
| `MAX_WORKSPACE_STORAGE_MB` | 250 | Reserved/raw-document bytes, in MiB |
| `MAX_CONTEXT_CHARS` | 24,000 | Complete generated prompt, including instructions, history, query and sources |
| `MAX_HISTORY_MESSAGE_CHARS` | 2,000 | Each history message |
| `LLM_MAX_OUTPUT_TOKENS` | 1,024 | Requested provider output ceiling |
| `LLM_TIMEOUT_SECONDS` | 60 | Provider SDK timeout and outer worker-call deadline |
| `SEARCH_TIMEOUT_SECONDS` | 120 | Overall search-processing lease |

Additional fixed bounds: query 2,000 characters; at most 10 history messages; roles `user` and `assistant` only; filename at most 180 UTF-8 bytes; one uploaded file and no additional multipart fields; 64 KiB multipart overhead; 64 KiB for other request bodies; document pages of at most 50 records with a bounded offset. Rate-window storage is bounded to 10,000 active keys and fails closed when full.

The context budget is a character bound, not an exact model-token count. Requests containing extensive multibyte history may reach the request-byte limit before the character limits.

## 5. Upload and OCR architecture

1. The ASGI guard generates a server-owned request ID and checks the actual connection peer's IP budget. It does not read arbitrary forwarded-IP headers.
2. Upload/search tokens are signature-validated before reading their bodies or reserving heavy-work slots. A verified `(issuer, subject)` budget also charges incomplete/aborted upload attempts. Route dependencies still verify authentication and workspace membership; the early check is not an authorization replacement.
3. Request data is streamed into a temporary disk-backed file with a running byte count. Content-Length is checked when supplied, but actual bytes remain authoritative. Duplicate, invalid and inconsistent length headers are rejected. Parsing cannot start until the body has passed the bound.
4. Multipart parsing permits exactly one file and no extra fields. The actual file read is capped at the configured limit plus one byte; multipart resources close through their context manager. UUID storage names remain unchanged.
5. Filename checks reject paths, reserved device names, control/format characters and excessive length. The server derives the media type from the validated extension rather than trusting the client's Content-Type.
6. TXT requires valid UTF-8 and rejects binary/control content and common spoofed signatures. PDFs require a PDF signature and strict parsing, with encrypted or malformed documents rejected. DOCX requires a ZIP signature and expected package parts. Archive processing checks entries, traversal/symlink/encryption hazards, compression ratio and actual streamed expanded bytes; XML DTD/entities and external relationships are rejected.
7. Parsing and model work run in a bounded subprocess pool while SQL and Qdrant stay in the single backend process. The upload route moves blocking orchestration off the async event loop.
8. PDFs are handled one page at a time. Scanned pages render individually to worker-owned temporary storage with bounded dimensions. Rendering and Tesseract receive timeouts. An additional watchdog inside the isolated worker covers the entire OCR page, including utility subprocesses. Empty OCR results fail the document instead of silently skipping a page.
9. Timeouts stop the worker process tree. Windows uses a Job Object installed before work starts; Linux uses an isolated process group. Parent-owned scratch directories are removed after termination. An unsuccessful termination does not release the pool slot to accept more work.
10. Any failed ingestion is marked failed in SQL, its original file is removed, and scoped vector cleanup is attempted. Even if vector cleanup fails, Phase 6.2's SQL completed-status check prevents retrieval. Cleanup and crash-recovery limitations are listed below.

Compatibility choices: UTF-8 TXT is required; encrypted PDFs, unreadable OCR pages and DOCX files with external relationships are rejected. Blank image-only PDF pages can therefore require removal before upload. Existing DOCX paragraph extraction and the RAG algorithms remain; this phase does not promise perfect extraction of every document layout or image embedded within a text-containing page.

### Required future reverse-proxy configuration

The production ingress must have its own request-body limit. For the default 10 MiB file ceiling, allow at most **11 MiB total request body** at the proxy, with the application's stricter 10 MiB + 64 KiB bound still authoritative. Set a body-receive timeout, bounded connection concurrency and temporary-body disk quotas. An Nginx-equivalent configuration should include `client_max_body_size 11m`, `client_body_timeout 30s`, and deliberate buffering/storage limits. Use a response timeout compatible with the 180-second processing allowance and cleanup overhead; increasing a proxy timeout does not remove application deadlines.

Configure Uvicorn/proxy trust explicitly. Use `--no-proxy-headers` unless a separately reviewed trusted proxy configuration replaces the transport peer safely. Uvicorn may otherwise rewrite the ASGI peer before the application sees it. Avoid recording authorization headers, body contents or sensitive query strings in proxy/access logs. These deployment settings have not been applied or verified here.

## 6. Rate limiting and quotas

The new bounded, process-local sliding windows complement the existing limiter infrastructure. Upload/search decorators with fixed IP-only limits are replaced by verified identity budgets plus the ASGI transport-peer budget. The existing workspace-creation IP decorator remains an additional restriction.

Upload/search have an early verified-subject budget, followed by the common authenticated-user budget in the dependency. These are independent safeguards, not two charges against one shared counter. Untrusted user-ID headers do not affect either identity. HTTP 429 responses include `Retry-After`; the frontend displays it.

Ingestion and search admission counters reject excess workload immediately. Worker leases are also bounded, with no unbounded job queue. The initial maximum is three reusable worker processes: one ingestion plus two search slots. HTTP framework scheduling and proxy connection admission still need deployment-level bounds.

Quota reservation is protected by a backend-process lock across the SQL count/sum check and insertion of a processing record. Reservations include processing documents, so concurrent requests cannot both observe spare quota and oversubscribe it in the supported single-process deployment. Failed records retain a document slot until deletion; cleaned-up originals release their byte reservation. Deleting a processing document is rejected to avoid a concurrent ingestion/deletion race.

These are **raw upload quotas**, not full disk quotas for SQL, vectors, model caches and temporary files. Multiple workspaces can each consume their allowance. Workspace creation is rate-limited but there is no lifetime per-account workspace quota in this phase.

Run one backend process/replica with this design. Rate budgets reset on restart and are not shared across replicas. Multiple backends can bypass process-local quota/admission coordination; this deployment is unsupported until durable/shared coordination is implemented. Embedded Qdrant initialization and operations are serialized and cross-thread SQLite access is explicitly enabled for that client. Remote Qdrant requests have a five-second timeout.

## 7. Model caching and inference

Embedding and reranking models are lazily cached and initialization is synchronized. Model calls within each persistent worker are serialized. Different worker processes have separate caches, so the pilot can retain up to three copies of each model; RAM sizing must account for this. A terminated worker loses its cache and reloads on its next use.

Preserved models/dimensions: `BAAI/bge-small-en-v1.5` at 384 dimensions for local/non-OpenAI embeddings; existing OpenAI embedding model at 1,536 dimensions; `cross-encoder/ms-marco-MiniLM-L-6-v2` reranking. Dense retrieval, BM25, RRF and cross-encoder scoring remain in the existing order. SQL revalidation occurs before text reaches inference.

The complete prompt is rejected if it exceeds the configured context budget; source documents are not silently truncated into a successful ingestion. The frontend sends only the latest ten messages with bounded message contents and provides a Clear chat control.

Provider controls:

- OpenAI: SDK timeout, zero retries, output-token ceiling. Embedding calls also use a timeout and zero retries.
- Gemini: generation output ceiling and request timeout with retry disabled.
- Ollama: client timeout and `num_predict` output ceiling. Compose sets one parallel generation, at most two queued requests and one loaded model.
- All HTTP-path model operations additionally run under worker deadlines. Provider failures become HTTP 502 and timeouts HTTP 504 rather than successful answer strings.

## 8. Error handling and Docker networking

Every application-handled request gets an `X-Request-ID`. Resource errors use a safe detail, code and correlation ID. Validation responses omit Pydantic's raw input values. Internal error logging allowlists event name, correlation ID, error code and exception class; exception messages, tracebacks, JWTs, headers and document text are excluded. Historical document error strings are sanitized when returned by the API, without modifying stored rows. Health still returns only status.

Compose source no longer publishes Ollama's port. The backend connects internally to `http://ollama:11434`; the host backend mapping is `127.0.0.1:8000:8000`. Database/vector ports are not published. Vite proxies to `127.0.0.1:8000` to match the explicit loopback binding. Direct host access to Ollama port 11434 is intentionally removed; the application still reaches it over the container network.

For a future production setup, HTTPS ingress will forward to the private backend either on the host loopback interface or over a dedicated internal container network. It must not expose Ollama, SQLite files or vector storage. No ingress, firewall, TLS certificate or cloud service was created. The running containers still use their existing configuration until a separately approved rebuild/restart.

## 9. Actual validation results

Validation uses an isolated Windows Python 3.12 environment, temporary SQL/Qdrant/upload directories and locally signed test JWTs. External provider sockets are blocked in the test process. Real worker-process tests perform only local TXT parsing or run controlled sleeping test processes; they do not execute model-provider calls.

| Check | Result |
|---|---|
| Existing Phase 6.2 backend suite after initial wiring | 45 passed |
| Expanded intermediate backend suites | 90 passed, then 98 passed |
| Final backend suite | **100 passed**, 2 warnings, 27.23 seconds |
| Frontend tests | 20 passed: original 9 plus 11 new cases |
| TypeScript/Vite production build | Passed |

New tests cover streamed/misdeclared bodies, malformed/spoofed files, DOCX expansion/entry/XML hazards, PDF/OCR limits, temporary cleanup, actual worker-tree termination, worker reuse, concurrent quota reservation, user/IP rate limits, admission rejection, chat/query limits, model-cache initialization, all three providers' mocked controls, sanitized failures and frontend API errors. The original cross-workspace isolation and failed-document retrieval assertions remain.

Existing test changes reflect stronger intended behavior: Ollama failure now asserts HTTP-error semantics instead of accepting an error string as an answer; provider-constructor assertions include timeout controls; the local-Qdrant assertion now checks the actual path and explicit thread option; reranker mocks target the cached call boundary. Security assertions were not removed to obtain passing results. General pipeline tests mock worker leases to keep their injected OCR/model doubles in-process; separate tests exercise real process containment.

There were no failing completed Phase 6.3 test runs before this report's final run. Two warnings remain: the existing `google.generativeai` SDK reports that it is deprecated/end-of-support, and the Phase 6.2 deliberately rejected HS256 test token uses a short test-only key. The provider SDK was not migrated as an unrelated dependency upgrade.

Not verified here: real Cognito, real paid-provider responses, live Ollama generation, native Poppler/Tesseract execution on a scanned PDF, Linux process-group behavior in the rebuilt Docker image, or production proxy limits. The OCR native-call tests are mocked; actual process-tree kill/cleanup was tested on Windows. No claim of live end-to-end deployment verification is made.

## 10. Existing functionality regressions

Authentication, ownership isolation, legacy quarantine, SQL retrieval validation, text extraction, chunking, mocked Ollama routing, local/cloud vector configuration and upload rejection tests remain passing. Qdrant was not replaced; embedding dimensions and retrieval algorithms were not changed. Existing visual styling is retained with small additions for limits, pagination, error feedback and clearing history.

The secured app still fails closed without real authentication configuration. Existing containers and data remain on their prior operational state; passing source tests does not mean the running system has been upgraded.

## 11. Remaining limitations and deployment blockers

1. **Strict end-to-end 180-second wall-clock completion is not guaranteed for parent-process storage operations.** The deadline kills parsing/model work and is checked around vector writes. Local filesystem operations, SQLite commits and embedded Qdrant calls cannot be safely interrupted mid-write in this architecture. A stalled disk or blocked storage operation can outlive the processing deadline. Remote Qdrant has a timeout, but that does not make local storage interruptible. Durable recovery/orchestration remains Phase 6.4 work.
2. **No hard parser RSS/address-space limit is implemented.** File, archive, rendered-output and extracted-output bounds do not prevent every transient allocation inside PDF/native libraries. A malicious compressed PDF stream or native image decoder may allocate memory before output limits are checked. OS/container memory containment and adversarial native-parser validation are required before public untrusted-document hosting; full container hardening remains Phase 6.5.
3. **Remote execution cannot be forcibly cancelled by killing the local client.** A provider or Ollama server may continue an already accepted generation after a timeout/disconnect. Output bounds and the proposed Ollama parallel/queue limits reduce exposure; actual server behavior and provider usage must be verified. Existing containers have not received those limits yet.
4. **No crash-consistent multi-store transaction exists.** A backend/host crash or storage cleanup failure can leave processing records, orphaned vectors or files. Failed/processing SQL status prevents normal retrieval, but reconciliation is deferred to Phase 6.4. Linux worker cleanup after abrupt backend death needs deployment verification; graceful shutdown and active timeout handling are implemented.
5. **Process-local limits are not distributed controls.** One backend process is required. Per-account lifetime storage/workspace caps, total database/vector/model/temp disk quotas and a public abuse-management policy remain necessary.
6. **Native OCR and Linux deployment are not certified by mocks.** Actual resource usage, cold model-load time, rendering fidelity and timeout behavior must be measured after separate approval. Cold workers may legitimately time out; they will not run indefinitely.
7. **Existing dependency risks remain.** The earlier seven frontend toolchain advisories and the deprecated Gemini SDK are not resolved here. Dependency locking, scanning and provider-SDK migration require their planned review.
8. **Cognito, migrations and production ingress remain unconfigured/unexecuted.** No AWS readiness, HTTPS protection or account cost-control guarantee follows from this phase.

## 12. Rollback instructions

No database schema migration was added or executed in this phase, so there is no Phase 6.3 data downgrade to run. Do not delete data or Docker volumes.

Phase 6.2 changes were uncommitted when this work began. **Do not reset the repository to HEAD or indiscriminately restore modified files:** that would also remove authentication and workspace isolation. Preserve a copy of the current working tree, then restore a verified approved Phase 6.2 snapshot or apply a reviewed reversal of only the files/sections listed in this report. Preserve `project_document.md` and unrelated edits.

If this version is later started, stop new writes and make coordinated backups before rollback. Keep any rolled-back instance private: reverting Phase 6.3 reintroduces resource/error/network weaknesses. Reverting Compose source does not change running containers; any rebuild/restart still needs separate approval. Do not reopen Ollama publicly as a troubleshooting shortcut.

## 13. Readiness verdict for Phase 6.4

**Ready to review and begin separately approved Phase 6.4 durable-ingestion and multi-store recovery work. Not ready for public enterprise hosting.** The implemented source controls and isolated tests establish a stronger pilot boundary. The explicit storage-deadline, memory-containment, remote-cancellation and deployment-verification limitations must remain visible in project/interview descriptions rather than being presented as completed production guarantees.
