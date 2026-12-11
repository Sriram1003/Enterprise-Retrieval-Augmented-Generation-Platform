# Phase 6.2 — authentication and workspace isolation

## Status and boundary

This change prepares the existing React/FastAPI/Qdrant application for Cognito. It does not provision Cognito, deploy to AWS, or make production sign-in operational. Sydney (`ap-southeast-2`) remains the intended region. No AWS resources or paid provider calls are needed for the automated tests.

The RAG computation still runs where the backend runs. Docker/Ollama remains the local generation option. Cognito will provide identity, not embeddings, storage or answer generation. Secure sign-in introduces an internet dependency; the secured app is not a fully offline authentication solution. There is deliberately no local authentication bypass.

## Architecture and access policy

1. The browser uses `oidc-client-ts` authorization-code flow with PKCE. A public app client has no client secret. The library validates callback state and performs the code exchange. Transient PKCE state uses session storage; access tokens use memory only. Reloading requires sign-in again (the Cognito browser session may make this quick).
2. The browser sends the access token as `Authorization: Bearer ...`. It sends the selected workspace as `X-Workspace-ID`. Workspace selection is only a request, never proof of permission.
3. FastAPI verifies an RS256 signature using JWKS from the operator-configured Cognito issuer. It checks issuer, expiration, issued-at, subject, `token_use=access`, `client_id` and every configured required scope. Cognito access tokens use `client_id`; an ID token's audience is not a substitute.
4. The verified `(issuer, sub)` identifies a local user. Membership authorizes the requested workspace. Client-supplied user IDs are never used by HTTP handlers. Users can explicitly create a new workspace; creation adds only the authenticated user as owner.
5. SQL lists, deletes, analytics and retrieval are scoped to the authorized workspace. New documents and search events record both workspace and originating user. NULL ownership remains quarantined.
6. Qdrant search and metadata reads filter by workspace and a positive owner ID before returning points. SQL then revalidates chunk ID, point ID, document ID, workspace, owner and completed ingestion status. Text and source names come from SQL, not vector payloads. Only these verified chunks enter the existing BM25/RRF/cross-encoder/LLM pipeline.

Members intentionally share the workspace's documents and aggregate analytics. This is workspace isolation, not private files within a shared workspace. All current members may upload, search and delete workspace documents; `owner` is recorded for future membership administration, not a separate document permission level. There is no public invitation, membership-editing or legacy-claim endpoint in this phase.

JWKS are cached for five minutes. Unknown key IDs trigger a refresh with a ten-second minimum interval to prevent request-driven fetch floods. A new key arriving during that interval can temporarily return 401; retry after the interval. Expired keys are never used when refresh fails. JWKS requests have a five-second timeout, a bounded response, no redirects, and never use token-provided `jku`/`x5u` URLs. The cache is per application process.

401 means missing/invalid credentials; 403 means insufficient scope or workspace permission. Foreign, quarantined and nonexistent document IDs all return the same 404 on deletion. Missing authentication configuration returns 503 for supplied tokens; anonymous requests remain 401. Public `/health` returns only `status`; it is not proof that Cognito or generation is operational.

## Files

New backend modules: `app/auth.py`, `app/models/identity.py`, `app/migrations.py`, `app/routes/workspaces.py`.

Modified backend modules: configuration, database, model registration, document/search models, main/lifespan, documents/search/analytics routes, document/search/analytics/vector/seed services, requirements and the local hybrid diagnostic script. Embedding models, dimensions, OCR extraction, chunking, BM25/RRF/reranker algorithms and LLM provider implementations are retained.

New frontend modules: `src/auth/client.ts`, `api.ts`, `AuthGate.tsx`, `api.test.ts` and `.env.example`. The four existing document/search/analytics components now use the central request helper. `main.tsx` wraps the existing app in the gate; showcase access and the existing application design remain. Package manifests include the OIDC library and test runner.

Tests: `backend/tests/conftest.py`, `test_security.py`, and adjusted upload/health assertions in `test_production.py`. Compose passes authentication configuration without default credentials and disables shared startup seeding. The root example environment documents required auth settings.

## Migration procedure — not executed on existing project data

The explicit versioned migration is `app/migrations.py`, revision **1**, recorded in `rag_schema_version`. It creates users, workspaces and memberships, and adds nullable indexed foreign keys `workspace_id` and `owner_id` to documents and search events. It does not rewrite existing values, files, chunk text, vector IDs or vectors. SQLite foreign-key checks are enabled on application connections.

Before applying later:

1. Stop ingestion and backend writers. Keep public access disabled. Identify the actual database and storage locations: Compose uses named volumes, while host runs can use different paths. Do not assume the host SQLite file is the active container database.
2. Take a consistent backup of SQLite (including pending WAL content through an SQLite-aware backup or a clean shutdown), uploads and Qdrant together. Retain configuration separately without committing secrets. Verify a restore into isolated storage.
3. Install the updated backend dependencies. From the backend directory, with `DATABASE_URL` pointing at the intended offline database, run `python -m app.migrations`. For containers, run that module in a one-off container built from the updated backend with the correct persistent volumes; do not let the old and new backends write simultaneously.
4. Confirm revision 1, unchanged legacy row counts, and NULL ownership on legacy records. Start the updated application only after this verification. Startup checks the schema version and refuses to silently create or migrate the database.
5. Supply real authentication settings before enabling protected use. Until then access fails closed. New workspace creation does not claim legacy content.

Migration is idempotent. It is additive rather than an automatic downgrade/upgrade framework. Run it once offline, not concurrently across replicas. PostgreSQL uses compatible additive SQL, but this phase's migration tests target SQLite; PostgreSQL needs its own integration test before use.

Legacy documents and search events stay unassigned. Legacy vectors without ownership payloads cannot be searched. Do not bulk-assign all records to the first user. A future reviewed operator procedure must verify each document's owner, workspace membership and current chunk/point mapping, then update SQL and Qdrant consistently while access is paused. Uncertain records remain quarantined. No such reassignment was performed here.

Shared startup seeding is removed. The existing sample content is retained, and the internal `seed_sample_documents(access)` helper requires a valid authorized workspace. It is not invoked at startup or exposed as an unauthenticated endpoint.

## Future Cognito configuration

After separately approved AWS provisioning, configure a Sydney user pool and a **public** app client with authorization-code flow and PKCE, managed login, exact allowed callback/logout URLs, and the intended custom resource-server API scope. Do not enable a frontend client secret or an implicit flow. Decide user registration/invitation policy before opening access.

Backend variables:

| Variable | Required value |
|---|---|
| `AUTH_ISSUER` | Actual user-pool issuer URL in Sydney; not the managed-login domain |
| `AUTH_CLIENT_ID` | Actual public application-client ID |
| `AUTH_REQUIRED_SCOPES` | Space-separated custom API scopes, all required |
| `CORS_ORIGINS` | Exact approved frontend origins, including local only where needed |

Frontend build variables:

| Variable | Required value |
|---|---|
| `VITE_AUTH_ISSUER` | Same user-pool issuer |
| `VITE_AUTH_CLIENT_ID` | Same public client ID |
| `VITE_AUTH_SCOPE` | `openid` plus all backend-required custom scopes |
| `VITE_AUTH_REDIRECT_URI` | Exact registered frontend callback URL |
| `VITE_AUTH_DOMAIN` | Actual HTTPS Cognito managed-login domain |
| `VITE_AUTH_LOGOUT_URI` | Exact registered post-logout URL |
| `VITE_API_URL` | Trusted API base ending in `/api`; HTTPS outside local development |

Blank examples are deliberate. No fabricated Cognito IDs or credentials are supplied. No client secret belongs in any `VITE_*` value. Frontend variables are public build-time configuration.

Validate real sign-in, state/PKCE callback, access-token scopes, expiry, logout and two independent user accounts after provisioning. Mocked-JWKS tests cannot replace these integration checks.

## Validation

Run from backend: `python -m pytest tests -v -p no:cacheprovider`.
Run from frontend: `npm test`, then `npm run build`.

The backend test bootstrap redirects SQL, uploads and vectors to temporary directories before application imports, clears external provider credentials, disables model downloads and blocks socket connections. Signed RSA test tokens and mocked JWKS exercise the real validation dependency. Qdrant isolation tests use real temporary local storage. Expensive embedding/reranking inference and LLM generation are mocked in security integration tests; existing text extraction, chunking, upload guardrails and mocked Ollama regression tests remain.

Final verification on 2026-12-08:

| Check | Result |
|---|---|
| Backend suite, isolated Windows Python 3.12.14 environment | **45 passed**, 0 failed, 17.93 seconds |
| Existing backend regression tests | **13 passed** within that suite |
| New backend security tests | **32 passed** within that suite |
| Frontend authenticated-request tests, Vitest 4.1.12 | **9 passed** |
| TypeScript and Vite production build | **Passed** |
| Python syntax inspection | **33 files passed** |

The backend run emitted two warnings: the existing HTTP 413 constant is deprecated in the installed Starlette version, and a deliberately rejected HS256 test token uses a short test-only HMAC key. Neither warning indicates acceptance of an invalid token.

Initial attempts failed because the temporary environment was still installing dependencies, a moved UTF-8 byte-order marker caused an import error, and the test network guard blocked Windows' internal asyncio socketpair. Those were corrected. Pytest also encountered a temporary-directory permission issue; the final run used a new uniquely named temporary base directory and permitted Windows internal loopback operation, while the fixture continued to block provider socket connections. The first complete unsuccessful run had 7 failures, 8 passes and 30 setup errors; the final full rerun above has no failures or setup errors.

The first selected frontend test-runner version reported advisories; it was replaced with patched Vitest 4.1.12, and frontend tests/build passed again. Seven pre-existing toolchain advisories remain as described below.

This is not a live Cognito, GPU/CPU inference, scanned-PDF OCR-binary, PostgreSQL, or rebuilt-Docker integration test. SQL and Qdrant integration was exercised on temporary local storage. Existing containers were not rebuilt or restarted, existing data was not migrated, and source changes were not pushed or publicly deployed.

## Remaining risks and Phase 6.3 gate

Authentication is a foundation, not a production-readiness claim. Remaining work includes real Cognito integration, access-token revocation policy (offline JWT checks accept a valid signed token until expiry), per-user quotas, request/ingestion resource bounds, upload-content checks, prompt-injection controls, background ingestion, resilient backups and multi-store transaction recovery. Browser memory reduces token persistence but does not eliminate XSS risk. Workspace creation has an IP rate limit; durable account quotas are still needed.

Dependency installation reported seven existing frontend toolchain advisories (three moderate, four high). Broad dependency upgrades are outside this approved phase. The newly added test runner was moved to a patched version; no public test/dev server should be exposed. The backend dependency ranges are broad and a reproducible, audited deployment lock remains future work.

SQLite and local Qdrant remain suitable for a controlled single backend process; this change does not make them a horizontally scalable hosted platform. No AWS account, MFA, billing or service configuration was changed or verified by this implementation.

Phase 6.3 can proceed as a separately approved hardening phase after review of this change and its tests. Public deployment remains blocked by missing real Cognito configuration, migration/backup rehearsal and the outstanding security controls above.

## Rollback

Before any migration, code changes alone can be reverted as a reviewed patch; preserve unrelated working files, especially `project_document.md`. Existing data has not been migrated by this implementation.

After migration, prefer a forward fix and retain all ownership tables/columns. There is intentionally no destructive automatic downgrade. For a full rollback, stop writers and restore the coordinated pre-migration SQL/uploads/Qdrant backup into separate locations, retaining the newer dataset for recovery of later uploads. Review and explicitly accept any post-backup data reconciliation before switching locations. Never drop ownership fields or expose the old unauthenticated backend publicly: reverting old code also removes the security boundary. Keep any old build isolated and offline until a secure replacement is ready.
