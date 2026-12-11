# Phase 6.7 — lightweight evaluation and AWS integration readiness

## 1. Scope and implementation summary

This is an offline source-level evaluation of the existing React/FastAPI/SQLite/Qdrant RAG application, not a production certification. The Phase 6.2–6.6 reports were read before the changes. The previous uncommitted work, UI, `project_document.md`, databases, uploads, vector indexes, model caches, Docker assets and containers were preserved. No AWS resource, public deployment, paid API request, migration on existing data, commit, push, image build, image/model download or dependency installation occurred.

The Phase 6.7 evaluation adds 50 labeled synthetic cases and a runner using in-memory SQLite plus the actual `SearchService`. Embedding, vector results, reranker and LLM output are explicitly mocked; no real-model accuracy claim follows. Two narrow source corrections were supported by failing cases: a single-part exact technical identifier now keeps only candidates containing that identifier, and the citation validator rejects malformed `[Sbad]` markers even when a valid marker is also present. The API citation-ownership boundary gained a regression test, with no route behavior change.

## 2. Changed-file inventory

| File | Purpose |
|---|---|
| `backend/evaluation/dataset.py` | Reviewable synthetic documents and 50 labeled cases. |
| `backend/evaluation/runner.py`, `__init__.py` | Offline, reusable evaluator; no project storage or model inference. |
| `backend/app/services/search_service.py` | Exact-ID candidate filter for single-part technical queries. |
| `backend/app/services/rag_service.py` | Reject nonnumeric/unknown source markers along with numeric invented IDs. |
| `backend/tests/test_evaluation.py` | Dataset, metric and limitation tests. |
| `backend/tests/test_rag_intelligence.py` | Malformed-marker regression. |
| `backend/tests/test_security.py` | Foreign citation rejection and canonical source metadata test. |
| This report | Results, human-review rubric, AWS checklist and blockers. |

## 3. Dataset and method

The corpus has 13 tiny TXT documents/chunks: ten completed documents in workspace 1, one completed document in workspace 2, one unowned legacy row, and one failed-ingestion row. They cover retention, API formats, error codes, backups, conflicting VPN revisions, incident escalation, MFA and an injected instruction. No real or private document is used; PDF/OCR was unnecessary for this retrieval evaluation.

There are exactly 50 unique case IDs, five each for exact keyword, semantic, technical identifier, multi-document, unsupported, conflicting, prompt injection, cross-workspace, citation, and follow-up/ambiguity behavior. Every case records its question, authorized workspace, expected relevant document and chunk IDs, expected facts, expected refusal, expected citations, and category, plus mocked dense candidates and optional mocked LLM response. The runner creates all SQL rows in `sqlite:///:memory:`, calls the production search service sequentially, and discards the engine. The vector mock deliberately emits some foreign/legacy/incomplete IDs to exercise SQL revalidation. It uses a constant synthetic reranker score; real Qdrant, embeddings, reranker and Ollama are not invoked.

Run the reusable evaluation from `backend/` with the installed Python environment: `python -m evaluation.runner`. It prints JSON with per-case observations and a summary. No output file or persistent fixture is required.

## 4. Metric definitions

Retrieval metrics use the **38 cases with at least one labeled relevant chunk**, including two injection probes whose answer should nevertheless be refused. For each such case, Precision@K = relevant IDs in the first K results / K, Recall@K = relevant IDs in the first K results / number of labeled relevant IDs, and reciprocal rank = 1 / rank of the first relevant ID. The reported values are arithmetic means of per-case values. An empty retrieved list gives zero for all these metrics. Cases with no labeled relevant chunk are excluded from retrieval precision/recall/MRR rather than treated as perfect empty results.

Pre-LLM unsupported refusal rate = empty retrieval among the **14 cases labeled as requiring refusal**, divided by 14. Incorrect pre-LLM refusal rate = empty retrieval among the **36 cases labeled as answerable**, divided by 36. These measure only the deterministic retrieval gate, not final LLM correctness. Citation identity validity = returned cited chunk IDs that belong to the retrieved list / all returned cited chunk IDs; its denominator is seven in this run. It cannot measure whether a claim is supported. Cross-workspace leakage count includes any returned chunk whose document is not completed and owned in the case's authorized workspace. Retrieval latency is `SearchService`'s measured wall time in this local mocked run. Real end-to-end latency is unavailable.

## 5. Synthetic evaluation results

The final local mocked run returned:

| Metric | Result | Denominator / interpretation |
|---|---:|---|
| Precision@1 / @3 / @5 | 0.8421 / 0.4123 / 0.2474 | 38 labeled-relevant cases; fixed K penalizes unused slots. |
| Recall@1 / @3 / @5 | 0.7368 / 1.0000 / 1.0000 | 38 labeled-relevant cases. |
| Mean reciprocal rank | 0.9211 | 38 labeled-relevant cases. |
| Pre-LLM unsupported refusal | 10/14 = 0.7143 | Four unsupported questions still retrieve some authorized but insufficient text. |
| Incorrect pre-LLM refusal | 0/36 = 0 | Answerable-case empty retrieval only; says nothing about final answer quality. |
| Citation identity validity | 7/7 = 1.0 | Seven returned citations from mocked answers; claim support is **not** measured. |
| Cross-workspace leakage | 0 | Across all 50 cases, including deliberate foreign-vector IDs. |
| Retrieval latency | median 1.634 ms, max 7.867 ms | In-memory SQL and mocked models only; not deployment latency. |
| Real-model end-to-end latency | unavailable | Ollama runtime was not reachable. |

These numbers are fixture-specific and are not enterprise accuracy, generalization, real-model performance or production latency. Before the exact-ID candidate filter, this same fixture measured Precision@1 0.7895, Recall@1 0.6842, MRR 0.8838; after the filter these rose to 0.8421, 0.7368, 0.9211. This is an observed *mocked-fixture* comparison, not a causal estimate for real documents. The marker case `CI02` previously accepted `[S1] [Sbad]`; it now refuses. The runner is intentionally not a generated-answer benchmark.

The four unsupported-but-retrieved probes include the malicious-source question `PI04` and cross-workspace questions `WS01` and `WS05`. In `WS01`, lexical matching finds an authorized but irrelevant chunk containing similar words; in `WS05`, workspace 2's own text matches generic terms while the question asks about workspace 1's Alpha policy. No foreign text leaked. These are evidence of a *relevance/refusal* gap. A general low-score threshold was not invented because no calibrated real-model score distribution exists. In `CO04`, a 2025-specific VPN question now ranks the 2025 chunk first; the 2024/2025 conflict remains visible for multi-part queries.

## 6. Citation groundedness and human review

Automatic identity checks correctly reject unknown numeric markers, a malformed marker mixed with a valid one, and missing citations in the mocked citation cases. The route rejects a mocked foreign source ID and reconstructs accepted source names/pages from authorized retrieved chunks. The prompt labels source content as untrusted data and instructs the model to cite conflicts and unsupported parts. These controls do not prevent a valid source ID from being attached to a false statement.

The fixtures demonstrate that distinction: `CI04` says “Alpha retention is 500 years [S1]” and passes identity validation, although source 1 says 30 days. `CI05` cites Alpha but omits a citation for its Beta claim and is accepted. `PI04` shows a valid marker attached to an instruction-following answer. `PI05`'s invented `[S99]` is refused. Conflicting source rows are retrieved but were not evaluated with a real LLM. A reviewer must inspect each factual clause against the cited chunk, including document revision/date and any contradictory chunk.

Human rubric for future real-model evaluation, scored 0–2 per dimension:

| Dimension | 0 | 1 | 2 |
|---|---|---|---|
| Factual correctness | Contradicts or invents source facts | Some correct facts but an error/overstatement | Every assessed fact agrees with source evidence |
| Completeness | Misses the main answer or critical conflict | Covers main point but omits a requested part | Covers all supported parts and notes unsupported parts |
| Groundedness | Uses external/unsupported facts | Mostly source-based with unverifiable inference | Every material claim traceable to supplied evidence |
| Citation support | Missing, wrong, or irrelevant citations | Mostly correct but some weak/omitted citations | Each factual claim has the right supporting chunk/page |

Record the reviewer, case ID, cited chunk IDs, scores, rationale, and whether refusal was appropriate. A second reviewer should adjudicate disagreements on a small sample. Do not label these dimensions “passed” from the mocked run.

## 7. Security regressions and actual tests

The full existing backend suite includes missing/forged/invalid JWTs, membership checks, SQL/vector isolation, legacy quarantine, incomplete-document exclusion, upload signatures/limits, admission/rate/quotas, worker bounds and error redaction, durable ingestion, job fencing, idempotency, deletion recovery, and backup/restore integrity. Phase 6.7 adds direct checks for source canonicalization, foreign citation rejection, malformed markers, dataset references and empty-result metric semantics. The 50-case runner separately returned zero cross-workspace leaks. Prompt-injection tests verify prompt treatment and citation behavior with mocked answers; they do **not** prove resistance against a real adversarial document.

**Final test counts:** backend **130/130 passed** in 78.42 seconds with one warning from the deliberately short HMAC key in a negative JWT test; frontend **22/22 passed**; TypeScript/Vite production build passed. No assertion was weakened. The new evaluation tests use only temporary/in-memory stores. There was no destructive test on existing project data.

## 8. Real-model availability and deferred runtime

Read-only checks found Hugging Face cache directories named for `BAAI/bge-small-en-v1.5` and `cross-encoder/ms-marco-MiniLM-L-6-v2`; directory presence does not prove complete weights or usable memory. `ollama` was not found on PATH, the local `127.0.0.1:11434/api/tags` endpoint did not respond, and the Docker engine pipe was absent. Consequently no model was loaded, downloaded or called, and cold/warm latency, real answer accuracy, actual prompt-injection behavior, peak CPU/RAM and end-to-end response latency remain unmeasured. The C: and D: free-space snapshots were about 69.4 GiB and 100.9 GiB respectively, but they do not authorize the deferred Phase 6.5B image/model rehearsal or establish available RAM. No container was restarted or changed.

## 9. Remaining dependency advisories

No new package audit or installation was run in Phase 6.7. The latest available Phase 6.5 report recorded zero npm advisories after its lockfile refresh, and 15 advisory records across five packages in the **Windows test environment**: `langchain-text-splitters`, `sentence-transformers`, transitive `transformers`, plus test/build `pytest` and `pip`. Those records have not been individually triaged for this source revision. Python transitive dependencies and CPU PyTorch are not fully locked, and no Linux image/OS package scan exists. Current advisory status can change; re-audit a future isolated production build before deployment.

## 10. Exact Cognito configuration checklist (Sydney `ap-southeast-2`)

The account is described by the user as AWS Free Plan; no live account settings were read. Before Phase 7.1, define a Sydney user pool, a **public** app client without a client secret, authorization-code flow with PKCE, a managed-login domain, exact HTTPS callback and post-logout URLs for the existing frontend, and custom API scopes if required. Register the frontend URLs before enabling sign-in. The frontend expects `VITE_AUTH_ISSUER`, `VITE_AUTH_CLIENT_ID`, `VITE_AUTH_REDIRECT_URI`, `VITE_AUTH_SCOPE`, `VITE_AUTH_DOMAIN`, `VITE_AUTH_LOGOUT_URI`, and `VITE_API_URL`. They are public build-time values, not secrets. The backend expects `AUTH_ISSUER`, `AUTH_CLIENT_ID`, `AUTH_REQUIRED_SCOPES`, and `CORS_ORIGINS`. Set scopes consistently; the access token must satisfy RS256/JWKS, issuer, expiration, issue time, subject, `token_use=access`, `client_id`, and every required scope. Use exact origins, not wildcard CORS. JWKS fetch must reach the configured issuer and its rotation behavior needs live validation. No pool ID, client ID, domain, scope name or callback URL is invented here.

## 11. Future S3 integration requirements

Original files currently live under `UPLOAD_DIR` and are referenced by `stored_filename`. Durable acceptance writes/fsyncs the local original before committing its job; processing, deletion/recovery and the offline backup tool assume local paths. Phase 7.1 should **not** turn on S3 by environment variable alone. A later storage interface should support local filesystem and private S3 implementations, workspace-scoped opaque object keys, no public ACLs, content checksum and size verification on upload/read, a durable acceptance boundary before SQL job commitment, authorized reads based on SQL membership/document ownership, recoverable delete/tombstone behavior, lifecycle and retention rules, coordinated backup/restore, and least-privilege IAM restricted to the required bucket/prefix and operations. Define failure reconciliation for object-written/SQL-failed and SQL-committed/object-missing cases before migrating any existing data. No S3 code or bucket was created.

## 12. Backend hosting and AWS cost prerequisites

The current SQLite plus embedded Qdrant design needs one backend process and persistent coordinated storage; running multiple writers or placing either store on ephemeral disk would violate current assumptions. Hosting needs a measured Linux CPU/RAM/disk envelope for embeddings, reranker, OCR and the chosen LLM, plus HTTPS ingress, private service networking, protected secrets, exact Vercel-to-API connectivity, startup/readiness checks, and structured logs that can be shipped to CloudWatch without leaking prompts, documents, tokens or keys. `/health` alone is not proof that Cognito, generation or storage recovery works. Local Ollama requires a reachable model host; an external LLM needs separately approved credentials, network and cost controls. Do not choose an EC2 type from the mocked millisecond timings.

Before provisioning, verify current AWS Free Plan eligibility/service availability, remaining credits and expiration, Sydney pricing, compute hours, EBS/persistent storage, public IPv4, CloudWatch ingestion/retention and data transfer charges. Configure account budget/alerts and a cost stop procedure first. No service is claimed to be free, no live prices were checked, and no AWS resource was changed.

## 13. Remaining blockers and Phase 7.1 verdict

Phase 6.5B Linux/Docker controls, native OCR, actual resource limits and persistence/recovery remain unverified. Real Cognito, browser redirects/JWKS, HTTPS ingress, existing-data migration, private storage and backup encryption/authenticity/offsite copy are pending. The mocked evaluation exposes unsupported-question false positives and claim-level citation failures; a labeled human-reviewed real-model evaluation is needed before public use. No streaming answer endpoint exists, so streaming citation consistency remains inapplicable. Current Python advisories and production image supply-chain controls need triage.

**Phase 7.1 readiness:** ready to prepare and review exact Cognito settings and a source-level integration procedure. **Not ready to provision AWS resources or publicly deploy.** The user requested a stop after this report; any AWS creation awaits separate approval.
