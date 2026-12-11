# Phase 7.1B.2 — release corrections and Cognito integration preparation

## Verdict and boundaries

**PASS for source correction and later controlled staging review. FAIL for publication or deployment now.** No files were staged, committed, pushed, deleted or deployed. The existing runtime `.env`, databases, uploads, models, Docker containers, `project_document.md` and `VITE_API_URL` were not changed. Phase 6.5B remains deferred.

## Corrections and changed files

| File | Correction |
|---|---|
| `.gitignore` | Added narrow rules for Phase 6.6 temporary trees, evaluation output, TypeScript build metadata, local caches, backups, SQLite sidecars, Qdrant data and private environment variants. Existing rules remain. |
| `.env.example` | Set the backend example to `AUTH_REQUIRED_SCOPES=rag/access`. |
| `frontend/.env.example` | Set the frontend example to `VITE_AUTH_SCOPE=openid email rag/access`. |
| `frontend/src/auth/api.ts` | Distinguishes missing API scope, workspace denial and backend network failure using fixed, safe messages. |
| `frontend/src/auth/AuthGate.tsx` | Separates Cognito start/callback/session errors from workspace loading; retains a valid session after a backend outage and offers a workspace retry without opening protected content. |
| `frontend/src/auth/api.test.ts` | Added missing-scope, outage and retry-policy regressions. |
| This report | Records evidence and publication gates. |

The previous Phase 6.2–6.7 changes remain uncommitted and are not represented as newly implemented by this phase.

## Git exclusions and tracked build artifact

Before this correction, `.gitignore` covered `.env`, `*.db`, `*.sqlite*`, uploads, data, logs, Python caches and `node_modules`, but it did not cover `.tmp-phase66-*/`, `*.tsbuildinfo`, backup directories or the specific local evaluation/model paths. Git status then showed 243 untracked Phase 6.6 temporary-artifact entries. After the correction, Git status shows **zero** such entries, 37 modified tracked files and 47 untracked release/document candidates (including the preserved `project_document.md`). `git check-ignore -v` confirms representative temporary, build, evaluation, cache, backup, sidecar, Qdrant, upload and private-environment paths are excluded. The files were not deleted. Source, tests, documentation and `frontend/.env.example` remain visible to Git.

`frontend/tsconfig.tsbuildinfo` was already tracked, so an ignore rule does not remove it from the index. In a separately approved staging phase, from the repository root run **`git rm --cached -- frontend/tsconfig.tsbuildinfo`**. This preserves the working-directory copy. Review the resulting staged deletion before committing. Do not execute this operation during this phase.

## Cognito and backend authorization

The user reports a Sydney public SPA client, authorization-code flow with PKCE, mandatory MFA, and the `rag/access` custom scope assigned to the client. Those AWS settings were not independently queried. Frontend build configuration should request `openid email rag/access`. Backend runtime configuration should require `rag/access` exactly, as a space-separated `AUTH_REQUIRED_SCOPES` value. `AUTH_ISSUER` must be the Sydney Cognito user-pool issuer URL, not the managed-login domain; `AUTH_CLIENT_ID` must be the matching public SPA client ID. Leave these identifiers and all credentials in environment configuration, not application source.

`backend/app/auth.py` already fails closed for missing configuration, verifies the RS256/JWKS signature, issuer, expiration, issue time, subject, access-token use and client ID, then requires every configured scope. Existing isolated fixtures include missing tokens; invalid signatures, issuer, client, expiry and token use; missing `rag/access`; valid scoped access; and workspace isolation. The backend source was not weakened or changed. A valid Cognito sign-in alone does not prove the backend received or accepted the intended access token.

## Frontend behavior

`oidc-client-ts` remains responsible for state/PKCE callback processing. The app processes the callback within `AuthGate` before mounting `BackendConnection`; the callback query is removed in a `finally` block. Access tokens remain in memory, are attached only by `apiFetch`, and are not displayed or logged. The UI now distinguishes a failed Cognito sign-in start, callback/token exchange failure, expired session, missing API scope, workspace denial, backend outage and generic workspace-loading failure. A backend outage retains a successfully authenticated session and offers retry. Missing scope and denial keep the protected application closed and require renewed access rather than an unhelpful connectivity retry. No auth bypass was introduced.

The frontend's exact registered Cognito callback and logout URLs, and live token scope, remain unverified. Login and MFA testing reported by the user is separate from these source-level checks. Only known, fixed backend error codes are mapped to messages; raw error bodies, token values and callback parameters are not shown.

## GitHub and Python diagnostics

The Git remote is `origin` on GitHub. The locally recorded `origin/main` is `068aa5b4847f8c334f98ac3954e2fad94c82a9b4`. `git ls-remote origin refs/heads/main` failed to connect to `github.com:443`, so the **live** `main` commit is unknown. DNS resolution succeeded, but a TCP 443 check and HTTPS request failed. No Git proxy configuration or proxy environment variable was present. This establishes a connectivity failure from this execution environment; it does not identify whether the cause is the host network, sandbox/network policy, firewall or upstream path. No credentials, proxy, TLS or networking settings were changed.

The `python` and `py` WindowsApps launchers could not start. Two bundled MySQL Python executables were found: the Workbench 3.12.2 binary could not initialize its standard library from this checkout; the MySQL Shell 3.13.0 binary ran but lacks `pytest`, FastAPI, PyJWT, SQLAlchemy and Qdrant client. No project virtual environment or usable project interpreter was found. Therefore backend authentication and full regression tests could not be newly executed without installation, which this phase forbids.

Once an existing compatible Python environment is available, run the isolated authentication checks from `backend/` with bytecode/cache disabled and temporary test storage, selecting `backend/tests/test_security.py` first. Its mocked JWKS fixture avoids Ollama, embedding models, reranking and Docker. Confirm missing token, invalid signature, issuer, client, expiry, ID-token substitution, missing `rag/access`, valid scoped access, unauthorized workspace and cross-workspace denial. Then run the full backend suite. These tests cannot substitute for live Cognito browser/JWKS integration.

## Regression and secret review

Newly executed: frontend **25/25 tests passed** in three test files, and the TypeScript/Vite production build passed. `git diff --check` reported no whitespace errors. The Phase 6.7 historical baseline was 130 backend tests, 22 frontend tests and a passing build; only the new frontend results are claimed for this phase. The build regenerated ignored `frontend/dist/` and the already-tracked `frontend/tsconfig.tsbuildinfo`; the latter must remain out of the proposed release until removed from tracking in an approved phase.

A repeat pattern scan of 115 tracked or candidate text paths, excluding `project_document.md` and the tracked build artifact, found no recognizable AWS access key, private-key block, provider API key, JWT literal or OAuth-code literal. This is a heuristic scan, not a guarantee. The two generated Phase 6.5 SBOMs parse as JSON (137 backend-environment and 160 frontend components). No local user path was detected. The frontend SBOM contains upstream package-author contact metadata; review that publication choice and the final staged diff before release. Neither SBOM is a Linux production-image inventory.

## Proposed controlled staging inventory

Stage only reviewed files, using explicit paths and a staged-diff review. The intended inventory is:

- Root: `.gitignore`, `.dockerignore`, `.env.example`, `Dockerfile`, `docker-compose.yml`, `compose.hardened.yaml`.
- Backend runtime: `backend/.dockerignore`, `backend/Dockerfile`, `backend/requirements.txt`; modified source under `backend/app/config.py`, `database.py`, `main.py`, `models/`, `routes/`, `schemas/`, `services/`; new `backend/app/auth.py`, `backup.py`, `durable.py`, `migrations.py`, `protection.py`, `reconcile.py`, `request_guard.py`, `storage_lock.py`, `windows_job.py`, `workers.py`, `models/identity.py`, `models/job.py`, `routes/workspaces.py`, `services/file_validation.py`, `services/model_cache.py`, `services/query_intelligence.py`.
- Evaluation and tests: `backend/evaluation/{__init__.py,dataset.py,runner.py}`, modified `backend/test_hybrid.py` and `backend/tests/test_production.py`, and new `backend/tests/{conftest.py,test_container_hardening.py,test_durable.py,test_evaluation.py,test_rag_intelligence.py,test_resource_protection.py,test_security.py}`.
- Frontend: `frontend/.env.example`, `frontend/package.json`, `frontend/package-lock.json`, `frontend/vite.config.ts`, `frontend/src/main.tsx`, `frontend/src/auth/{AuthGate.tsx,api.ts,api.test.ts,client.ts}`, modified components `AnalyticsDashboard.tsx`, `DocumentList.tsx`, `DocumentUpload.tsx`, `SearchPanel.tsx`, and new `jobTracking.ts`, `jobTracking.test.ts`, `uploadRules.ts`, `uploadRules.test.ts` under `frontend/src/components/`.
- Documentation: the Phase 6.2, 6.3, 6.4, 6.5, 6.6, 6.7 and this Phase 7.1B.2 report under `docs/`, plus the reviewed Phase 6.5 nginx example and both reviewed SBOMs.

Do **not** stage `project_document.md`, temporary evaluation trees, existing databases/uploads/vector stores, models, Docker data, private `.env` files, logs, backups, `frontend/dist/` or `frontend/tsconfig.tsbuildinfo`. Avoid `git add .` and `git add -A`. Recheck the inventory immediately before any later staging action.

## Remaining deployment requirements and release sequence

`VITE_API_URL` was not changed. For production it must identify a reachable HTTPS backend API base ending in `/api`; `BackendConnection` derives `/health` by removing that suffix. The Vite proxy is development-only. The backend's `CORS_ORIGINS` must include the exact approved Vercel Production origin and any approved Preview origin. The backend must be deployed with the matching issuer, public client ID and `rag/access` requirement; its availability, persistent storage and data migration need separate verification. Do not redeploy the frontend against an unavailable or incompatible backend.

An isolated integration branch and controlled Preview test are recommended before merging to `main`. A Vercel Preview hostname needs separately registered exact callback and logout URLs in Cognito; the user-reported Production settings do not establish Preview compatibility. Check Vercel Git integration before any push: merging or pushing `main` may automatically deploy Production, but this setting has not been verified. Confirm the live GitHub branch once HTTPS works, stage explicit reviewed files, inspect `git diff --cached`, commit on the integration branch, run isolated checks, and promote only after approval. Preserve the previous Vercel deployment/commit as the rollback target.

Live checks still required: full authorization-code/PKCE callback and logout on the deployed frontend, access-token `rag/access` claim and backend JWKS acceptance, expiry behavior, rejected ID tokens, and two independent users proving SQL/vector workspace isolation. Linux/Docker runtime, native OCR, model resources and recovery behavior remain deferred with Phase 6.5B.
