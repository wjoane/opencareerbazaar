# M25 — Implementation plan: users, roles, and authentication

**Status:** Draft — awaiting approval
**Spec:** `docs/specs/M25-user-auth.md`
**Branch:** `feature/M25-user-auth` (from `master`; squash-merge on approval)

Seven steps, each one commit, each independently reviewable. Every commit leaves the
system in a working state: auth endpoints land before anything is gated, and the
gating + admin-token removal happens atomically across API and web in a single commit
so no intermediate commit has a broken admin dashboard. Each step is delegated to a
subagent with this plan and the spec as its contract; after each step: `make test`
(scoped where possible) and `make lint` must pass, then commit.

## Step 1 — Branch + spec docs

- Create `feature/M25-user-auth` from `master`.
- Commit `docs/specs/M25-user-auth.md` and this plan.

## Step 2 — Models + migration

**Files:**
- `apps/api/app/models/documents.py`: add to `User` — `password_hash: Mapped[str]`
  (`String(255)`, NOT NULL) and `role: Mapped[UserRole]` (`_pg_enum_owned(UserRole,
  "user_role_enum")`, NOT NULL, default `UserRole.USER`).
- `apps/api/app/models/auth.py` (new): `UserRole(StrEnum)` (`USER = "user"`,
  `ADMIN = "admin"`) and `UserSession` model per spec §5.2 (`user_sessions`; unique
  `token_hash String(64)`; indexes on `user_id` and `expires_at`; FK
  `ON DELETE CASCADE`; UTC timestamps via `_utcnow`). Import `UserRole` into
  `documents.py` from here (models package stays import-cycle-free: `auth.py` must not
  import `documents.py`).
- `apps/api/app/models/__init__.py`: export `UserRole`, `UserSession`.
- `apps/api/alembic/versions/0014_user_auth.py` (new, hand-written like 0012):
  1. `DELETE FROM users WHERE id = '00000000-0000-0000-0000-000000000001'`
     (cascades; docstring notes orphaned object-storage files are intentionally left).
  2. Create `user_role_enum`; add `role` (NOT NULL, server_default `'user'`) and
     `password_hash` (NOT NULL, no server default — table is empty after step 1).
  3. Create `user_sessions`.
  Downgrade: drop `user_sessions`, drop columns + enum, re-seed the stub user exactly
  as 0012 does.
- `DEFAULT_USER_ID` stays for now (services still reference it) — removed in Step 5.

**Tests:** extend `test_documents_models.py` (or new `test_auth_models.py`): role
default, unique `token_hash`, cascade user→sessions. SQLite fixtures as today.

## Step 3 — Auth core (endpoints live, nothing gated yet)

**Files:**
- `apps/api/pyproject.toml`: add `argon2-cffi`; `apps/api/README.md`: dependency
  rationale (OWASP-recommended Argon2id, maintained, no bcrypt truncation).
- `apps/api/app/core/config.py`: add `session_ttl_days: int = 14`,
  `auth_rate_limit_attempts: int = 10`, `auth_rate_limit_window_seconds: int = 60`.
  (`admin_api_token` is removed in Step 5, not here.)
- `apps/api/app/services/auth/passwords.py` (new): `PasswordHasher` wrapper —
  `hash(password)`, `verify(hash, password) -> bool`, `needs_rehash(hash) -> bool`;
  argon2 defaults.
- `apps/api/app/services/auth/service.py` (new): `AuthService(session)` —
  `register(email, password, display_name) -> (User, raw_token)` (email lowercased,
  409-conflict signalled via typed exception), `login(email, password) ->
  (User, raw_token)` (uniform failure exception; rehash-on-login; prunes the user's
  expired sessions), `logout(raw_token)`, `resolve_session(raw_token) -> User | None`
  (SHA-256 lookup, expiry check, rolling bump when remaining < TTL/2).
  Token: `secrets.token_urlsafe(32)`; only `sha256(token).hexdigest()` persisted.
- `apps/api/app/core/rate_limit.py` (new): `LoginRateLimiter` protocol +
  `InMemoryFixedWindowLimiter` (keyed by `(ip, email)`, injectable clock for tests).
- `apps/api/app/schemas/auth.py` (new): `RegisterRequest` (EmailStr; password
  `min_length=12, max_length=128`), `LoginRequest`, `MeResponse(id, email,
  display_name, role)`.
- `apps/api/app/core/auth.py` (new): cookie name `ocb_session`; `set_session_cookie` /
  `clear_session_cookie` helpers (`httpOnly`, `SameSite=Lax`, `Path=/`, max-age = TTL,
  `Secure` when `settings.app_env != "development"`); dependencies `get_current_user`
  (401 on missing/invalid) and `require_admin` (403 on non-admin).
- `apps/api/app/routers/auth.py` (new): register (auto-login) / login / logout / me
  per spec §6.1; rate limiter on register + login (429). Logging per conventions:
  `log.info("user registered", user_id=…)`, `log.info("login failed")` (no email),
  `log.warn("login rate limited")` — component `api`, domain `general`.
- `apps/api/app/main.py`: include `auth_router` at `/api/v1/auth`.

**Tests:** `test_auth_passwords.py` (hash/verify/needs_rehash), `test_auth_rate_limit.py`
(windowing, key isolation), `test_auth_service.py` (register/login/logout/resolve,
rolling bump, expired-session pruning, uniform errors), `test_auth_api.py` (lifecycle
register→me→logout→401; duplicate email 409; bad creds 401 with identical bodies; 429;
cookie flags asserted on the response).

## Step 4 — Web: proxy + auth UI (API still ungated, site keeps working)

**Files:**
- `apps/web/next.config.mjs`: `rewrites()` → `/api/:path*` to
  `${process.env.API_BASE_URL ?? "http://localhost:8088"}/api/:path*`.
- `.env-example` + compose: ensure web container gets `API_BASE_URL=http://api:8000`
  (web uses `env_file: .env`; document the variable).
- `apps/web/src/lib/api-client.ts`: base URL = `""` in the browser (relative, hits the
  proxy), `API_BASE_URL` fallback server-side; add `credentials: "same-origin"`; on
  401 in the browser (outside `/auth/*`), redirect to `/auth/sign-in?next=<current>`.
- `apps/web/src/features/auth/api.ts` (new): register/login/logout/me calls +
  TS types; `apps/web/src/features/auth/hooks.ts` (new): `useCurrentUser` (TanStack
  Query on `/api/v1/auth/me`, treats 401 as "not signed in" — no redirect from the
  hook itself), `useLogout`.
- `apps/web/src/features/auth/components/`: sign-in and sign-up forms (email,
  password, display_name on sign-up; client-side 12-char minimum mirroring the API
  contract; honor `?next=`).
- `apps/web/src/app/auth/sign-in/page.tsx`, `sign-up/page.tsx`: replace `StubContent`
  with the forms. `reset-password/page.tsx`: stub text updated to "contact support".
- `apps/web/src/middleware.ts` (new): cookie-presence check for `/jobs`, `/profile`,
  `/admin` (matcher covers the `@modal` intercepted job routes) → redirect to
  `/auth/sign-in?next=<path>`.
- `apps/web/src/components/layout/header.tsx`: session-aware nav (Sign in / Sign out,
  user display name; Admin link only when `role === "admin"`).

**Tests (vitest):** form validation + submit behavior, `useCurrentUser` states,
middleware redirect matrix, api-client 401 redirect; keep knip clean.

## Step 5 — Gate the API + remove the admin token (atomic, API + web together)

**Files (API):**
- `apps/api/app/routers/clusters.py`, `resumes.py`, `profiles.py`: router-level
  `dependencies=[Depends(get_current_user)]`; handlers needing the user take it via
  `Depends(get_current_user)` and pass `user.id` into services.
- `apps/api/app/routers/admin.py`: swap `require_admin_token` → `require_admin`.
- `apps/api/app/services/documents/service.py`: `user_id` becomes a required
  parameter (no `DEFAULT_USER_ID` default); all queries scope by owner; foreign
  resource ids → 404 via existing not-found errors.
- Delete `apps/api/app/core/admin_auth.py`; remove `admin_api_token` from `config.py`;
  remove `X-Admin-Token` from CORS `allow_headers` in `main.py`.
- Remove `DEFAULT_USER_ID` from `documents.py` and `models/__init__.py` (survives only
  inside migrations 0012/0014).

**Files (web):**
- Delete `apps/web/src/features/admin/components/token-gate.tsx`; strip the
  `X-Admin-Token` header and token plumbing from `features/admin/api.ts` and
  `app/admin/page.tsx` (the session cookie now authenticates admin calls).

**Tests:**
- New `test_api_boundary.py`: parametrized sweep over `app.routes` asserting 401
  without a session for every `/api/v1` route except `POST /auth/register`,
  `POST /auth/login` (health is outside `/api/v1`); and 403 on `/api/v1/admin/*` for a
  non-admin session. This test is the regression net for "new route ships ungated".
- Ownership tests: user A gets 404 on user B's resume/profile ids.
- Update existing suites (`test_documents_api.py`, `test_cluster_api.py`,
  `test_admin_pipeline_stats.py`, admin web tests) with an authenticated-client helper
  (register+login via the API in tests, or a `get_current_user` override fixture —
  prefer the real cookie flow for API tests).

## Step 6 — CLI + Make targets

**Files:**
- `apps/api/app/scripts/manage_users.py` (new): argparse subcommands `list`,
  `promote EMAIL`, `demote EMAIL`, `reset-password EMAIL` (prints a generated
  `token_urlsafe(12)`-based temp password once). Uses app settings/session factory +
  `AuthService`/`PasswordHasher`; wraps work in `correlation_context()`; unknown email
  → message on stderr, exit 1.
- `Makefile`: targets `user-list`, `user-promote`, `user-demote`,
  `user-reset-password` via `$(_dev_cmd) exec api python -m app.scripts.manage_users …`
  with `EMAIL=` guard clauses (mirroring `db-revision`'s `msg` guard); help text
  updated.

**Tests:** `test_manage_users_script.py` mirroring the existing demo-script test
style: promote/demote round-trip, reset-password rehashes + prints once, list output,
unknown-email exit code.

## Step 7 — Docs, env, cleanup, full verification

- `.env-example`: remove `ADMIN_API_TOKEN`; add `SESSION_TTL_DAYS`,
  `AUTH_RATE_LIMIT_ATTEMPTS`, `AUTH_RATE_LIMIT_WINDOW_SECONDS`, `API_BASE_URL` with
  comments.
- Compose files: remove any `ADMIN_API_TOKEN` remnants (it flows via `env_file`, so
  likely only `.env-example` — verify with a repo-wide grep).
- Root `README.md`: auth overview, access boundary, user-management targets.
  `apps/api/README.md`: auth architecture note. Spec status → "Implemented".
- Repo-wide grep proves `ADMIN_API_TOKEN`, `X-Admin-Token`, `TokenGate`, and
  non-migration `DEFAULT_USER_ID` are gone.
- Full `make test` + `make lint` (includes mypy, pylint, vulture, knip).
- `make db-migrate` upgrade on the dev DB; spot-check downgrade→upgrade.
- Manual smoke via the running stack: register → jobs portal → resume upload →
  promote via make target → admin dashboard.
- `graphify update .`

## Execution protocol

Each step runs as a delegated subagent task with: the spec, this plan's step section,
and the repo conventions as context. The orchestrator reviews the diff, runs the
step's verification, and commits before starting the next step. Deviations from spec
discovered mid-step stop the step and come back for a decision rather than being
improvised.

## Risks / watchpoints

- **Existing tests assume an ungated API** — Step 5 is the big test-churn step; the
  authenticated-client helper must land there, not be retrofitted per-file.
- **knip/vulture** will flag anything left half-removed (TokenGate, admin_auth) —
  removals must be complete, not commented out.
- **Cookie in tests:** FastAPI `TestClient` carries cookies across requests natively;
  no custom plumbing needed.
- **`@modal` route matching** in Next middleware: intercepted routes resolve to
  `/jobs/...` URLs, so the `/jobs/:path*` matcher covers them — verify in the browser
  during Step 4.
- **In-memory rate limiter under `--reload`/multi-worker** dev servers is per-process;
  acceptable and documented.
