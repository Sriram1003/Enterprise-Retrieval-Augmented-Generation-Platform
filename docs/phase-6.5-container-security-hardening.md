# Phase 6.5 — container security and runtime isolation

## 1. Scope and verdict

Phase 6.5 source hardening is implemented for review. **This is not a production or Phase 6.6 deployment approval.** Docker Desktop's engine was unavailable during this phase, so no image was built, no container was started, and Linux controls, native OCR, resource limits, recovery after restart, and real model performance were not verified. Existing project containers, volumes, databases, uploads, vector indexes and `project_document.md` were untouched. No AWS resource, external model request, commit, push or deployment was made.

The original read-only security audit referenced by Phase 6.4 was not located in the repository. The findings below are a fresh scoped review of the current source and configuration, not a reconstruction of that missing audit. Phase 6.2, 6.3 and 6.4 reports were reviewed before implementation.

## 2. Files changed

Modified: `Dockerfile`, `.dockerignore`, `backend/Dockerfile`, `backend/.dockerignore`, `backend/requirements.txt`, `backend/app/config.py`, `backend/app/main.py`, `backend/app/workers.py`, `backend/app/backup.py`, `backend/app/services/rag_service.py`, `backend/tests/test_resource_protection.py`, and `frontend/package-lock.json`.

Created: `compose.hardened.yaml`, `backend/tests/test_container_hardening.py`, `docs/phase-6.5-nginx-example.conf`, both Phase 6.5 SBOM files, and this report. The existing `docker-compose.yml` remains the live-stack configuration and was not edited in this phase. Earlier uncommitted changes remain present.

## 3. Initial container security findings

| Severity | Component and evidence | Exploitation conditions and remediation |
|---|---|---|
| High | Both Dockerfiles used the default root user and copied broad build contexts. | A backend code-execution flaw could run with root identity inside the container and access included files. Dedicated UID 10001, narrow context allowlists and a no-privilege runtime profile were added. This does not establish host escape. |
| High | `docker-compose.yml` used `ollama/ollama:latest` and had no CPU, memory, PID or log caps. | Resource-heavy inference or uploads could exhaust a small host; mutable tags also prevent reproducible rebuilds. The separate profile pins an Ollama version and declares limits. Effective limits remain unverified. |
| Medium | The backend had a writable root filesystem and no declared capability drop or `no-new-privileges`. | Post-compromise persistence inside a container would have more writable surface. The separate profile declares read-only root, dropped capabilities, no-new-privileges and explicit storage mounts. |
| Medium | Both Dockerfiles used shell-form process startup and broad Python package versions; backend image pre-downloaded models at build time. | Signal forwarding, reproducibility and unexpectedly large downloads were concerns. Exec-form single-worker startup and explicit model-cache storage were added. Complete Python locking and image build verification remain open. |
| Medium | No Docker healthcheck or graceful stop period was declared. | A stuck backend could appear available; a short forced shutdown could interrupt a durable job. The profile adds readiness-based health and 210-second stop grace. Actual signal behavior remains unverified. |
| Low | Backend localhost port was published; Ollama was on an internal Compose network with no published port. No Docker socket, privileged mode or host bind mount was found. | The existing published interface is local-only. The new profile keeps only a localhost backend port and adds an internal network; no direct Ollama port is published. |

No OS package vulnerability finding is claimed: there was no image build or scanner access to an image. Tesseract and Poppler are required for OCR/PDF rendering. Their installed image versions cannot be recorded until a build succeeds. Proxy headers are explicitly disabled in the new backend commands. Production ingress will require a reviewed trusted-proxy policy.

## 4. Hardened Docker architecture and controls

Both image definitions use `python:3.11.17-slim-bookworm`, install Tesseract and Poppler without recommended packages, remove apt lists, and run as UID/GID 10001. `uvicorn` runs as a single process with exec-form command, disabled proxy-header trust and disabled access logging. The Docker build context allowlists source application code and requirements, excluding env files, credentials, databases, uploads and indexes. The embedding and reranker model pre-download remains in the build to preserve offline use after a rebuild. **Do not run that build until host RAM, disk and download budget are checked and the significant download is separately approved**; the existing running image is unaffected.

`compose.hardened.yaml` is a separate, source-only rehearsal profile. It uses project-prefixed named volumes for SQLite, Qdrant, uploads, model cache and Ollama models. The backend has a read-only root, writable named volumes and bounded tmpfs, UID 10001, `cap_drop: ALL`, no-new-privileges, 128 PID cap, 2 CPU and 6 GiB memory declarations, bounded file descriptors, 30 MiB log rotation, readiness healthcheck and 210-second graceful stop. Ollama has no published port, an internal network, version tag `0.40.21`, a read-only-root declaration, dropped capabilities, 128 PID cap, 2 CPU and 5 GiB memory declarations. Ollama's internal root user and read-only-root compatibility have **not** been verified; do not promote this profile without runtime testing. The declared backend localhost endpoint is port 18065 to avoid the existing 8000 binding.

Compose CLI version 5.1.3 accepted the profile with `docker compose -f compose.hardened.yaml config --quiet`. This proves YAML/config parsing only. Effective cgroup values, capabilities, filesystem behavior, mount ownership and port reachability were not inspected. The existing named volumes must never be attached to a rehearsal project. Named-volume initialization and UID ownership must be verified before migrating existing storage; do not use `chmod 777`.

## 5. Parser memory containment

Each `extract` operation now uses an ephemeral worker. On Linux, before loading parser/OCR modules, the worker sets `RLIMIT_AS` soft and hard limits to `PARSER_ADDRESS_SPACE_MB` (default 1536 MiB). Child tools inherit the process limit. The worker is terminated and scratch storage removed after extraction. The existing total worker-pool ceiling, ingestion deadline, process-group kill and Windows Job Object behavior remain. A container-wide 6 GiB cap is an additional, distinct safeguard.

This bounds **virtual address space per parser process**, not aggregate RSS of the parser process tree. Native libraries can reserve large virtual ranges, and Poppler/Tesseract descendant processes can each consume memory within their own inherited cap. No controlled Linux memory-pressure test was possible; therefore independent hard parser-tree memory containment is **not verified or fully solved**. No assertion about safe maximum PDF/DOCX/image memory is made. A Linux rehearsal must measure parser and descendants and may require a dedicated parser container/cgroup if the current approach is insufficient.

## 6. Dependency findings and remediation

Scanners used: `npm` 11.11.0 audit against the public npm registry and `pip-audit` 2.9.0 against the isolated Windows test environment. The Python environment is **not** a locked production image; it contains pytest, pip, audit tools and old `google-generativeai` transitive packages from the earlier phase. Python advisory totals are scanner records, not distinct exploitable flaws, and require individual triage.

Before npm remediation, seven vulnerable packages were reported: 4 high and 3 moderate. Direct dev dependencies were Vite (`GHSA-698v-4r3x-3vcv`, `GHSA-r825-w8mm-5pxw`, `GHSA-587h-7wmj-h5pm`, `GHSA-9jrq-w75r-8gcw`, `GHSA-rq7h-c2jc-7f22`) and PostCSS (`GHSA-fxqj-rqcc-2cmp`). Transitive dev/build packages were Browserslist (`GHSA-c83g-rgw3-j3cx`, `GHSA-73wf-gq98-2v4g`), Nanoid (`GHSA-2v37-7h3g-55p8`), source-map-js (`GHSA-68fv-2mgg-jv7q`), baseline-browser-mapping (`GHSA-w5vr-8v7q-w6rv`) and postcss-selector-parser (`GHSA-rj75-hqrm-r3gf`). This is build/dev tooling, not six vulnerable browser runtime packages. A non-force compatible lockfile-only audit fix followed by `npm ci` moved Vite to 6.4.6, PostCSS to 8.5.34, Browserslist to 4.29.6, Nanoid to 3.3.20, source-map-js to 1.3.0, baseline-browser-mapping to 2.11.43 and selector-parser to 6.1.6. The subsequent npm audit reported **zero** advisories. `package.json` ranges were unchanged.

Initial Python environment audit: 141 advisory records in seven installed packages. Uploaded-file parsers dominated: `pypdf` 5.9.0 had 67 records and Pillow 11.3.0 had 59. Targeted upgrades to `pypdf` 7.3.1 and Pillow 13.0.0 reduced the environment scan to **15 records in five packages**; `pip check` passed and the backend suite passed. These major-version upgrades were justified by untrusted-file parsing exposure. Remaining environment findings: `langchain-text-splitters` 0.3.11 (`PYSEC-2026-77`), `sentence-transformers` 3.4.1 (`PYSEC-2026-4164`), transitive `transformers` 4.57.6 (6 records including `PYSEC-2025-217`), plus test/build-only `pytest` 8.4.2 (1) and `pip` 25.0.1 (6). The model-package upgrades require compatibility and real-model checks; they were not rushed into this source change. Pinning of most Python transitive dependencies and CPU PyTorch remains open. No image or OS-package scan was possible; Trivy/Syft were not installed.

## 7. Gemini SDK migration

The old `google-generativeai` source dependency (installed test version 0.8.6) was replaced by `google-genai==3.8.0`. The provider interface, model string, output-token cap and temperature are unchanged. New SDK configuration explicitly uses `v1beta`, milliseconds for the 60-second timeout, and `HttpRetryOptions(attempts=1)` for one attempt. The client is closed after the call. Errors remain sanitized to 502 or 504. OpenAI and Ollama implementations are unchanged. Mocked tests verify configuration and redaction; **no paid API call or real Gemini response was made**. SDK default API version and transport differ from the old package; real model behavior and remote cancellation remain unverified. [Google Gen AI SDK documentation](https://googleapis.github.io/python-genai/) and [3.8.0 release](https://github.com/googleapis/python-genai/releases) informed the migration.

## 8. SBOM and reproducibility

`docs/phase-6.5-frontend-sbom.cdx.json` is a CycloneDX inventory generated from the refreshed npm lockfile. `docs/phase-6.5-backend-test-environment-sbom.cdx.json` is a CycloneDX inventory of the **Windows test environment**, not a future Linux image; it includes dev tooling and legacy installed packages. Both were checked for obvious secret/path strings. A container image SBOM is pending a Docker build. The Python application still lacks a fully pinned, hashed lock and the image's CPU PyTorch install is not version-pinned. The base Python tag and Ollama tag are pinned by version, not digest; re-resolve digests during an approved build and record the exact image IDs before promotion. A dependency update should be: adjust one package, install into a fresh isolated environment, run audit and `pip check`/`npm ci`, run full regression tests, then build and scan a disposable image. Do not publish images or SBOMs that contain secrets.

## 9. Health, lifecycle and proxy behavior

`/live` reports only process liveness. `/ready` returns only `healthy` or `degraded`; it requires the lifespan-ready flag, a running dispatcher, schema revision 2, a SQL read and available embedded-vector storage. For a remote Qdrant configuration it makes a read-only collection check; for embedded Qdrant it checks the existing directory's accessibility without opening a client that might initialize metadata. A missing collection is allowed before the first owned document. These checks make no inference call and no document writes. `/health` retains its previous minimal response for compatibility; use `/ready` for deployment readiness. Protected API routes remain authenticated. Lifespan clears readiness before stopping dispatcher and worker pool and releasing the storage lock. Actual SIGTERM behavior remains to be tested in Linux.

The Nginx example in `docs/phase-6.5-nginx-example.conf` binds only to loopback, limits multipart bodies to 11 MiB (allowing framing over the 10 MiB file ceiling), sets receive/connection/response timeouts and a connection cap, strips untrusted forwarding headers, passes bearer authorization to the backend, disables access logs, and adds basic security headers. It relies on the backend's exact-origin CORS policy. Provision a restricted, capacity-limited Nginx body-temp directory before using it. TLS certificates, DNS and public exposure are not configured. Future deployment must trust proxy headers only from known ingress and set HTTPS/TLS, secure cookies if used, origin policy and forwarding rules accordingly. Nginx was not installed or tested here.

## 10. Backup security

Source traversal now rejects symlinks before copying; verification rejects a symlink manifest and malformed relative paths. Synthetic tests cover source symlinks, path traversal and existing checksum corruption checks. POSIX backup directories/files use modes 0700/0600, but existing parent directories require operator review. Windows ACLs were not changed. The manifest uses SHA-256 to detect accidental corruption, **not malicious replacement of both data and manifest**. No encryption-at-rest, signature key, secure key management, offsite copy, retention automation or capacity guarantee was implemented. No existing backup set was modified or uploaded. A future offsite strategy needs independent encrypted storage, separately managed keys, rotation, restore rehearsal and retention/capacity monitoring.

## 11. Actual runtime verification and capacity evidence

Docker Compose 5.1.3 was available, but `docker version`, `docker ps` and `docker images` could not reach `npipe:////./pipe/docker_engine`; the daemon/pipe was absent. Host D: free space was approximately 108.3 GB. Host RAM information was denied by the local system query. No isolated project, volume, conflicting port check, image build or image download was attempted. The official Ollama `0.40.21` image listing shows roughly 3.23 GB compressed for Linux/amd64, before a model cache; backend image size and embedding/reranker download sizes are unknown. The existing 2 GB `llama3.2:3b` model was **not** copied or downloaded for this phase. [Ollama Docker tags](https://hub.docker.com/r/ollama/ollama/tags) and [Python image tags](https://hub.docker.com/_/python/tags) were checked for version selection.

Consequently all requested actual-Linux observations are pending: effective UID/cgroups/capabilities/PID limit/read-only root, writable storage paths, network reachability, schema-2 startup, lock contention, graceful shutdown, durable restart/reconciliation, controlled memory pressure, native Poppler/Tesseract on a synthetic scanned PDF, isolated backup/restore, CPU/RAM peaks, cold/warm real-model times, concurrency, image/model-cache sizes and storage growth. Windows tests and YAML validation do **not** substitute for these.

The declared profile has a theoretical 6 GiB backend plus 5 GiB Ollama cap and 4 aggregate vCPU limit, but these are **configuration ceilings, not measurements or minimum requirements**. Three model workers can maintain separate embedding/reranker caches, so backend model memory can scale roughly with worker count; no observed factor is available. Planning-only starting envelopes are: external-LLM backend, at least 8 GiB RAM/2 vCPU/30 GiB disk; local Ollama host, at least 8 GiB RAM/2 vCPU/15 GiB disk for the selected small model; combined single-host pilot, at least 16 GiB RAM/4 vCPU/50 GiB disk. These are conservative trial budgets, **not evidence-based validated minima**. Do not choose an EC2 size or claim Free Plan suitability until measured Linux results and current official AWS pricing/availability are reviewed.

## 12. Regression and security tests

After SDK migration, parser upgrades and the final hardening test, the complete backend suite passed **121 tests** in 99.33 seconds. One warning came from a deliberately short HMAC key in a negative JWT test. Frontend tests passed **22/22** after `npm ci`, and TypeScript/Vite production build passed with Vite 6.4.6. Existing tests for workspace isolation, upload limits, fencing, deletion recovery and idempotency remained; no security assertion was removed. The previous parser-worker reuse assertion was intentionally changed to require an ephemeral parser worker, because reusing a model-warmed process defeats a parser-specific address-space limit. These are Windows unit/integration tests with synthetic stores and mocked provider/model behavior, not container or real-model evidence.

## 13. Remaining blockers and Phase 6.6 gate

| Control | Current status |
|---|---|
| Parser-specific hard memory containment | Linux `RLIMIT_AS` source implemented; aggregate parser-tree hard cap and Linux behavior unverified. |
| Container-wide enforcement and Linux/Docker verification | Compose declarations validated; effective cgroups, capabilities, mounts and shutdown unverified. |
| Native OCR and real local-model performance | Not run; Tesseract absent on Windows host and Docker unavailable. |
| Strict storage-operation deadlines | Still not guaranteed for parent SQLite/filesystem/embedded Qdrant calls. |
| Remote-provider cancellation | Local timeout is bounded; provider-side completion/cost cancellation unverified. |
| Single-process coordination | Configured one Uvicorn process; actual runtime and uncooperative external writers unverified. |
| Dependencies | Frontend audit clean; 15 Python test-environment records remain, plus unscanned OS/image and unpinned transitive packages. |
| Gemini SDK | Mocked migration passed; live compatibility unverified, no paid call. |
| Backup authenticity/encryption | Not implemented; checksum only, operator-controlled ACL/key/offsite design pending. |
| Real Cognito integration | Not provisioned or tested. |
| Existing-data migration | Not executed. |
| Production HTTPS ingress | Example only, no certificate, DNS or public exposure. |
| AWS Free Plan costs/services | No AWS action or sizing/pricing claim; verify current official AWS terms separately. |

**Phase 6.6 readiness verdict:** source is suitable for review and an isolated Linux verification phase, but public deployment is blocked. Start Docker Desktop only when approved for the rehearsal, confirm host RAM/disk and image/model download budget, run a uniquely named disposable Compose project with synthetic data, inspect effective limits, run native OCR and memory-pressure/recovery tests, then decide whether a dedicated parser cgroup/container is required. Obtain real Cognito, migration, backup encryption, HTTPS and AWS cost decisions before any public pilot.

## 14. Rollback

Do not reset this repository to Git HEAD: Phases 6.2–6.4 are uncommitted. If Phase 6.5 source must be rolled back, apply a reviewed reverse patch limited to the files listed in section 2, preserve the earlier changes and all storage, and keep existing containers stopped during any future migration. Do not delete named volumes or copy old code over a revision-2 database. Restore only from a separately verified coordinated backup into isolated storage. The current phase made no data migration or runtime change, so no data rollback is needed now.
