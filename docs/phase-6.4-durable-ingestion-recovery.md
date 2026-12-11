# Phase 6.4 — Durable ingestion, persistence and recovery

## 1. Implementation summary

Implemented in source for the existing **single backend process**, file-backed SQLite and embedded Qdrant pilot. Uploads now return `202 Accepted` after the original and a SQL job have been durably recorded. A bounded dispatcher processes one job at a time. Retrieval still requires a completed, owned SQL document and a matching vector mapping. No existing project database, uploads, vectors, Docker volumes or `project_document.md` were changed. The running containers were not rebuilt or restarted; no AWS resource, paid provider request, migration on real data, commit, push or public deployment was performed.

This report records source behavior and isolated tests. It is not a production durability guarantee.

## 2. Files created and modified

Created `backend/app/models/job.py`, `durable.py`, `storage_lock.py`, `backup.py`, `reconcile.py`, `backend/tests/test_durable.py`, `frontend/src/components/jobTracking.ts`, `jobTracking.test.ts`, and this report.

Modified the additive migration, document status enum, backend startup, upload/status/list routes, document deletion service, configuration and example environment, SQLite connection settings, frontend upload/list/API helpers, and tests whose synchronous upload or schema-version expectations necessarily changed. Existing uncommitted Phase 6.2/6.3 files and `project_document.md` were preserved.

## 3. Durable ingestion architecture

The authenticated upload endpoint retains Phase 6.3's streamed request cap, strict multipart field count, filename checks and file-format validation. It saves a UUID-named original with exclusive creation, flushes and `fsync`s the file, then commits a `PENDING` document and `QUEUED` job in one SQLite transaction. Only after that commit does it return `202` with a job ID. If SQL acceptance is uncertain, the original remains for operator reconciliation instead of being destroyed.

The dispatcher is a single thread started by FastAPI lifespan. It claims one queued job atomically, renews its lease from a separate heartbeat thread, and performs OCR/model work through the Phase 6.3 bounded subprocess pool. There is no in-memory job queue or unbounded task creation. Processing uses the stored checksum and verified SQL owner/workspace. The parser and chunker run before any vector write. Chunk IDs remain stable point IDs for that attempt; existing legacy point IDs are not rewritten. SQL marks the document `COMPLETED` and the job `COMPLETED` together, only after Qdrant's returned IDs and ownership payloads match the expected chunks. Search's existing completed-status and SQL ownership checks remain the final visibility gate.

## 4. Job lifecycle and transitions

| From | Allowed destination | Reason |
|---|---|---|
| `QUEUED` | `PROCESSING` | Atomic claim increments the fencing version and attempt count. |
| `PROCESSING` | `QUEUED`, `INDEXING`, `FAILED`, `RECOVERY_REQUIRED` | Safe pre-vector retry, start of vector writes, terminal validation failure, or uncertain source/lease. |
| `INDEXING` | `VERIFYING`, `RECOVERY_REQUIRED` | Qdrant write finished or an ambiguous write needs review. |
| `VERIFYING` | `COMPLETED`, `RECOVERY_REQUIRED` | Mapping verification and atomic completion, or quarantine. |
| Terminal states | No automatic transition | Operator repair is a separate offline action. |

The record includes UUID job ID, document/workspace/user IDs, state/stage, timestamps, attempts/max attempts, lease owner/expiry, heartbeat, error code, idempotency key, checksum, fingerprint and fencing version. State transitions are checked by application code. Claim and renewal use conditional SQL updates. Finalization rechecks version, owner and unexpired lease. A stale worker may finish a remote call, but cannot publish an obsolete SQL completion; an ambiguous vector write stays hidden behind non-completed document status.

## 5. Migration procedure and schema changes

Revision **2** adds `ingestion_jobs` and `deletion_journal` tables. No existing document, chunk, user, vector or ownership row is reassigned or rewritten. The prior `documents.status` VARCHAR representation accepts the new `RECOVERY_REQUIRED` and `DELETING` values without a table rebuild. `rag_schema_version` records both revisions. Startup rejects an older schema; it does not migrate automatically.

For a future separately approved migration, first stop the backend and all writers, identify the **actual** mounted SQLite/uploads/Qdrant paths, make and verify a coordinated backup with an independently restorable copy, then run `python -m app.migrations` from `backend` using the intended `DATABASE_URL`. Verify revision 2 and unchanged legacy row counts/NULL ownership before starting the new backend. Existing project data was not migrated in this phase. A revised Docker image and Compose start require separate approval. The procedure is designed and tested for SQLite; PostgreSQL and remote Qdrant are outside this pilot's restore path.

## 6. Configurable resource limits

| Environment setting | Default | Enforcement |
|---|---:|---|
| `MAX_QUEUED_JOBS` | 20 | Global queued count. |
| `MAX_WORKSPACE_QUEUED_JOBS` | 5 | Workspace queued count. |
| `MAX_INGESTION_ATTEMPTS` | 3 | Initial attempt included. |
| `JOB_HEARTBEAT_SECONDS` | 10 | Renew while still fenced. |
| `JOB_LEASE_SECONDS` | 60 | Restart recovery waits until expiry. |
| `JOB_RETENTION_DAYS` | 30 | Completed/failed status and idempotency records pruned in batches of 100; recovery cases retained. |
| `MAX_ACCOUNT_WORKSPACES` | 5 | Owner-created workspaces per account. |
| `MAX_ACCOUNT_STORAGE_MB` | 1000 | Aggregate stored original bytes by originating owner. |
| `MIN_FREE_DISK_MB` | 512 | Free-space threshold plus three times incoming bytes on upload and vector volumes. |

Phase 6.3's 10 MiB upload, 50 documents/250 MiB per workspace, 180-second processing, one ingestion slot, OCR and inference limits remain. Queue and storage reservations are serialized by the process-local quota lock and stored as document rows. Failed and recovery-required originals continue counting until safe explicit deletion. These checks are not OS disk quotas and are valid only with the enforced single-backend-process architecture. Job history is bounded by retention and document quotas; no reconciliation history table is created. The report caps issue details at 1,000 entries per inspection.

## 7. Idempotency and retry semantics

`Idempotency-Key` is optional, ASCII alphanumeric/`-`/`_`, maximum 128 characters, and unique per verified user and authorized workspace. Reusing a key with the same filename, derived format and SHA-256 content returns the existing job ID; a different fingerprint returns `409`. Identical content with a **new** key creates a separate document. The key remains while its job record remains. Completed/failed job records expire after the configured retention period; deletion also removes the associated job. A key may then be reused for a new upload. Recovery-required records are retained for operator review.

Transient parsing or embedding failures before vector writes use bounded exponential delays (2, 4, then at most 60 seconds) until the maximum attempts. Permanent validation/resource errors fail without retry. Once `INDEXING` begins, a crash, timeout or uncertain Qdrant operation moves to `RECOVERY_REQUIRED`; there is no blind vector replay. Since Qdrant point IDs use SQL chunk IDs and Qdrant upsert is repeatable for those IDs, a reviewed future repair can reason about exact mappings without changing legacy IDs. No automatic cross-document hash deduplication occurs.

## 8. Crash recovery and reconciliation

On restart the dispatcher inspects expired leases in batches of 100. A `PROCESSING` job with an intact original and remaining attempts is requeued after backoff. An expired `INDEXING` or `VERIFYING` lease is quarantined. The operator can run an offline read-only inspection with `python -m app.reconcile --batch-size 100`; optional `--workspace-id N --document-id N` narrows the report. The tool requires the backend to be stopped and obtains the same exclusive storage lock as startup/backup.

Inspection reports safe IDs/codes and counts for expired leases, stale records, missing originals, missing or orphaned vector points, duplicate/inconsistent chunk mappings, ownership conflicts, incomplete deletion and untracked upload files. It does not print document text or file names. Orphaned/legacy data is reported, never assigned or deleted automatically. Explicit repair forms are `python -m app.reconcile --workspace-id N --document-id N --repair quarantine` and `--repair finish_delete`. They require an owned, matching document; `finish_delete` additionally requires the matching deletion journal. Repair is offline, scoped and repeatable. Create and verify a backup before repair.

Crash boundaries:

| Boundary | Stored result and response |
|---|---|
| Before SQL job commit | A possible untracked original is reported as `orphan_file`; no document is searchable. |
| After SQL job commit | Queued job and original survive; dispatcher can claim after restart. |
| During parsing/chunking | Lease expiry can safely retry while no vector write began. |
| During Qdrant upsert | Job becomes `RECOVERY_REQUIRED`; partial points may remain but document is not completed. |
| After vector write, before SQL completion | Mapping is verified or quarantined; stale worker cannot mark complete. |
| After atomic SQL completion | Job/document are completed together; backup/inspection can verify mapping. |

## 9. Safe deletion

Deletion still requires workspace membership and a matching owned document. Active queued/processing/indexing/verifying jobs return `409`. For an eligible document, the service commits a `DELETING` status and journal **before** touching Qdrant or the original. Retrieval immediately rejects the document. It then deletes only vectors filtered by workspace/document ID, removes only the validated stored path, and deletes SQL rows/journal. Any partial failure leaves `DELETING` and a `repair_required` journal; the HTTP response is sanitized `503`. A repeated authorized DELETE or an offline scoped `finish_delete` can complete it. Storage reservation is released only when the document row is removed. Foreign, quarantined and nonexistent IDs retain the same `404` behavior.

## 10. Offline backup and restore commands

From `backend`, after stopping the backend and all writers, with settings pointed at the intended **file-backed SQLite and embedded Qdrant** storage:

```powershell
python -m app.backup create D:\safe-backups\rag-2026-12-09
python -m app.backup verify D:\safe-backups\rag-2026-12-09
python -m app.backup restore D:\safe-backups\rag-2026-12-09 D:\restore-rehearsal\rag-copy
python -m app.reconcile --batch-size 100
```

These are operator procedures, **not commands executed on the existing project data**. Startup/backup/reconciliation coordinate through an OS-backed exclusive lock. Backup uses SQLite's backup API, then copies the closed embedded Qdrant directory and originals. The manifest records creation time, relative file sizes and SHA-256 hashes, schema revision, collection, embedding model and vector dimensions. Restore verifies source and copied hashes/mappings, requires a new destination, never switches the running app, and writes a separate `.verification.json` report. Private env files, credentials and JWTs are excluded. POSIX modes are restricted; Windows filesystem ACLs must be configured separately. Production backups need encryption at rest, protected key management, a retention policy and capacity monitoring; none were provisioned here. Existing backups are never auto-deleted.

## 11. Actual isolated restore verification

A synthetic dataset with one owned completed document/vector, one queued document and one legacy unowned document was created in temporary SQLite/uploads/Qdrant paths. The backup was created and verified, restored to a new directory, and verified again. The observed vector dimension was 384, the completed point mapping matched its SQL chunk and owner, the queued document remained incomplete, and the legacy row remained unowned/quarantined. A corrupted original caused checksum verification to fail. An existing restore destination was rejected. No live project data was read or modified for this rehearsal.

## 12. Measured recovery characteristics

In the isolated small-data rehearsal, backup creation and verification took **0.391 seconds**, and isolated restore plus verification took **0.359 seconds** (measured by the utility on this machine). Those times exclude stopping a real service, copying a real corpus, manual review, starting the app and user acceptance checks. Recovery Point Objective means how much data can be lost; with offline backups it is the time since the last verified backup. Recovery Time Objective means time to resume service; it is not established by this tiny rehearsal. No production RPO/RTO guarantee is claimed.

## 13. Automated test results

The final isolated backend suite passed **116 tests** in **122.36 seconds**, with two warnings: the existing deprecated `google.generativeai` package and a deliberately short key in a negative JWT test. The frontend passed **22 tests** and its TypeScript/Vite production build passed. Tests use isolated temporary SQLite, uploads and embedded Qdrant, with provider/network calls blocked or mocked. Existing Phase 6.2 JWT/workspace isolation and Phase 6.3 upload/OCR/rate/resource controls remain in the regression suite. Where the API contract changed, assertions now expect `202` followed by a completed or failed job instead of immediate `201`/`422`; they still verify ownership, no premature searchability, error redaction and storage cleanup/reservation semantics. The migration assertion now expects revision 2. The synthetic deletion fixture uses a UUID storage name to exercise the safe path rule. Existing security assertions were not removed.

## 14. Fault-injection results

Separate child processes were terminated with `os._exit` at three boundaries against disposable stores: after file persistence/before SQL commit, after SQL job creation, and after a real embedded-Qdrant point write. The first left an untracked original and no SQL job; the second left a queued job and original; the third left an `INDEXING` job and non-completed document, which expired into `RECOVERY_REQUIRED`. The child-process exits were real; OCR/model work and provider responses in other tests were mocked. Actual host power loss, native OCR crashes, Linux/Docker operation and external provider cancellation were not tested.

## 15. Remaining security risks and limitations

Strict interruption of parent-process SQLite commits, filesystem operations and embedded Qdrant calls remains unavailable. The parser has no hard RSS cap, and a remote LLM/Ollama server may continue an accepted request after local timeout. A single backend process and cooperative storage lock are required; an unrelated process ignoring the lock can still change the data. The backup manifest detects accidental corruption but is not signed against malicious replacement. There is no online zero-downtime snapshot or automated offsite copy. The reconciliation repair modes are deliberately conservative; rebuilding uncertain vectors and assigning legacy owners require separate review. Qdrant's embedded storage is copied only while closed; actual sudden power-loss durability and filesystem directory `fsync` behavior are unverified. Disk checks are advisory, not OS quotas.

Production Cognito integration, existing-data migration, Linux/Docker and native OCR verification, HTTPS ingress, the deprecated Gemini SDK, frontend dependency advisories, full container hardening and public deployment remain pending. AWS Free Plan resources were not used.

The original read-only security audit was not present as a repository file. The current code, project documentation and Phase 6.2/6.3 reports supplied the implementation context.

## 16. Rollback

Before any future production change, retain an independently verified backup and a copy of the working tree. Phase 6.2 and 6.3 changes were already uncommitted, so **do not reset to Git HEAD** or remove volumes as rollback. Restore only a reviewed Phase 6.3 source snapshot, stop writers, and restore the coordinated pre-migration SQLite/uploads/Qdrant backup to an isolated location first. Revision 2 adds tables and no automatic downgrade; reverting code while keeping revision 2 fails the startup schema check. Never delete job or journal tables from a live data set to force startup. Keep legacy ownership quarantined throughout.

## 17. Phase 6.5 readiness verdict

The Phase 6.4 source is suitable for review and a separately approved Phase 6.5 hardening plan. It is not ready for public enterprise hosting. Before operating on existing data, the operator still needs a separately approved migration/rehearsal, actual container verification, memory containment, real Cognito/HTTPS configuration and backup security/retention decisions.
