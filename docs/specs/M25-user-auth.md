# M25 — Users, roles, and authentication

**Status:** Implemented
**Branch:** `feature/M25-user-auth`
**Date:** 2026-07-07

## 1. Summary

Replace the prototype's two auth stopgaps — the hardcoded `DEFAULT_USER_ID` stub user and
the shared `ADMIN_API_TOKEN` header secret — with real accounts: self-hosted
email + password authentication, server-side sessions in Postgres, and a two-tier
role model (`user`, `admin`). Registered users get the job filter portal and their own
profile section (resume upload, profile editing). Admins additionally get the pipeline
dashboard. Role management happens from the terminal via Make targets.

## 2. Goals

- Email + password registration and login, credentials stored in our Postgres.
- Server-side sessions carried in an `httpOnly` first-party cookie.
- `role` on `users` (`user` | `admin`), strictly hierarchical (admin passes every user gate).
- Gate the jobs portal, profile section, and their APIs behind a session; gate the admin
  dashboard and admin API behind the admin role.
- Remove `ADMIN_API_TOKEN` and the web `TokenGate` entirely.
- Terminal user management: list, promote, demote, reset password.
- Per-user data ownership: all resume/profile access is scoped to the session user.

## 3. Non-goals (deferred, documented as known gaps)

- Email verification and email-based password reset (no SMTP anywhere). The
  `/auth/reset-password` page stays a stub; lockouts are resolved with
  `make user-reset-password`.
- OAuth / social login.
- Granular permissions or a third role.
- Distributed (Redis-backed) rate limiting and absolute session caps.

## 4. Decisions (from the grilling session)

| # | Decision | Choice |
|---|----------|--------|
| 1 | Auth mechanism | Self-hosted email + password (no external IdP, no egress) |
| 2 | Session representation | Server-side session rows in Postgres, opaque token in `httpOnly` cookie |
| 3 | Cookie transport | Same-origin via Next.js `rewrites()` proxying `/api/*` to the API container |
| 4 | Role model | Native PG enum `user_role_enum` (`user`, `admin`) column on `users` |
| 5 | Email flows | Deferred; terminal password reset instead |
| 6 | Stub user | Migration hard-deletes `DEFAULT_USER_ID` and cascades its data (pre-production) |
| 7 | Admin token | Fully replaced by role-based session auth; scrubbed from env/compose/docs |
| 8 | Access boundary | Jobs portal + all `/api/v1/*` (except auth) require a session; marketing/legal/auth/health public |
| 9 | Terminal tooling | Four explicit Make targets, email as selector, no last-admin guard |
| 10 | Credentials | Argon2id (`argon2-cffi`), 12–128 char passwords, no composition rules, uniform login errors |
| 11 | Session lifecycle | 14-day rolling expiry, no absolute cap, concurrent sessions, opportunistic cleanup |
| 12 | Brute-force protection | Hand-rolled in-memory fixed-window limiter behind a small interface |
| 13 | Web enforcement | Optimistic cookie-presence middleware; the API is the real boundary |
| 14 | Milestone | M25, `feature/M25-user-auth`, squash-merge to master |

## 5. Data model

### 5.1 `users` (changed)

- Add `password_hash: String, NOT NULL` — Argon2id PHC string.
- Add `role: user_role_enum NOT NULL DEFAULT 'user'` — native PG enum (`user`, `admin`),
  created with the `_pg_enum_owned` helper like the existing document enums.
- `email` stays unique; stored lowercased (normalized at the schema boundary,
  validated as `EmailStr`).

### 5.2 `user_sessions` (new)

| Column | Type | Notes |
|--------|------|-------|
| `id` | UUID PK | |
| `user_id` | UUID FK → `users.id`, `ON DELETE CASCADE`, indexed | |
| `token_hash` | `String(64)`, unique | SHA-256 hex of the opaque token; raw token never stored |
| `created_at` | timestamptz | UTC |
| `expires_at` | timestamptz, indexed | UTC; rolling — bumped to `now + TTL` when less than half the TTL remains |

The cookie value is `secrets.token_urlsafe(32)`; lookup is by SHA-256 hash. Logout
deletes the row (session rows are operational state, not user-critical records — the
soft-delete convention does not apply). Expired rows for a user are deleted on that
user's next successful login.

### 5.3 Migration (one Alembic revision)

1. Delete the `DEFAULT_USER_ID` stub user (`00000000-…-0001`); FKs cascade to its
   resumes, profiles, versions, and sources. Raw resume files in object storage are
   intentionally left orphaned (dev-only data; noted in the migration docstring).
2. Create `user_role_enum`; add `role` and `password_hash` to `users` (`users` is empty
   after step 1, so `password_hash` can be `NOT NULL` without a server default).
3. Create `user_sessions`.

Downgrade recreates the stub user (matching migration 0012's seed) and drops the new
columns/table/enum.

## 6. API

All under `/api/v1`. Request/response contracts are Pydantic schemas.

### 6.1 Auth endpoints (public)

| Endpoint | Behavior |
|----------|----------|
| `POST /auth/register` | `{email, password, display_name?}` → creates account (role `user`) and logs in immediately (sets session cookie). 409 if the email is taken. |
| `POST /auth/login` | `{email, password}` → session cookie. Uniform 401 `"invalid email or password"` for unknown email and wrong password. Prunes the user's expired sessions. |
| `POST /auth/logout` | Deletes the current session row, clears the cookie. Requires a session. |
| `GET /auth/me` | `{id, email, display_name, role}` for the session user. 401 without a valid session. |

Password rule: 12–128 characters, no composition requirements, enforced in the request
schema. Argon2 verification uses library defaults with rehash-on-login when parameters
change.

### 6.2 Access boundary

- **Public:** `/health/*`, `POST /auth/register`, `POST /auth/login`.
- **Session required (any role):** everything else under `/api/v1` — clusters,
  resumes, profiles, `/auth/logout`, `/auth/me`.
- **Admin role required:** `/api/v1/admin/*`.

Enforcement is a FastAPI dependency chain: `get_current_user` (cookie → session row →
user, bumping rolling expiry) and `require_admin` (role check → 403). Applied at router
level so a newly added route inside a gated router cannot ship unprotected.

### 6.3 Data ownership

`ResumeService` / `ProfileService` lose their `DEFAULT_USER_ID` parameter defaults;
`user_id` becomes a required argument threaded from the session user. Queries scope by
`user_id`; another user's resource id returns 404 (not 403 — existence is not leaked).
**Acceptance criterion: no default `user_id` remains in any service signature.**

### 6.4 Removal of the admin token

`app/core/admin_auth.py`, the `admin_api_token` setting, `ADMIN_API_TOKEN` in
`.env-example` and compose files, the `X-Admin-Token` header in the web admin client,
and `features/admin/components/token-gate.tsx` are all deleted in this milestone.

### 6.5 Rate limiting

In-memory fixed-window limiter on `POST /auth/register` and `POST /auth/login`:
10 attempts per (client IP, email) per 60 seconds → 429. Defined behind a
`LoginRateLimiter` protocol so a Redis implementation can replace it without touching
endpoints. Per-process state (resets on restart) is an accepted prototype limitation.

## 7. Web (Next.js)

### 7.1 Same-origin proxy

`next.config` gains `rewrites()`: `/api/:path*` → `${API_BASE_URL}/api/:path*`
(server-side env, pointing at the API container in compose). `apiFetch` uses a relative
base URL in the browser and `API_BASE_URL` server-side. Browser traffic never crosses
origins; the session cookie is first-party. CORS middleware in FastAPI stays but is no
longer load-bearing for browser traffic.

### 7.2 Cookie

`httpOnly`, `SameSite=Lax`, `Path=/`, `Max-Age` = session TTL, `Secure` when
`app_env != "development"`. CSRF posture: same-origin requests + `SameSite=Lax` +
JSON-only state-changing endpoints.

### 7.3 Route protection

- `middleware.ts` checks session-cookie *presence* on `/jobs`, `/profile`, `/admin`
  (and the `@modal` job routes) and redirects to `/auth/sign-in?next=<path>` when
  absent. This is a UX gate only — a forged cookie passes middleware but every API call
  behind it returns 401/403.
- `apiFetch` 401s propagate to a client-side handler that redirects to sign-in.
- Public: `/`, `/about`, `/faq`, `/how-it-works`, `/for-employers`, legal pages,
  `/auth/*`.

### 7.4 Pages and state

- `/auth/sign-in` and `/auth/sign-up` become real forms (replacing `StubContent`),
  posting to the auth API, honoring `?next=`. `/auth/reset-password` stays a stub
  pointing at support.
- New `features/auth`: API client module + `useCurrentUser` TanStack Query hook on
  `/auth/me`.
- Nav shows Sign in / Sign out per session state; the Admin link renders only for
  admins (cosmetic — the API enforces).
- `/admin` drops the TokenGate; the admin API client drops the header.

## 8. Terminal user management

CLI at `apps/api/app/scripts/manage_users.py` (argparse, reuses app settings/session/
models), executed inside the API container, wrapped in Make:

```
make user-list                        # id, email, role, created_at
make user-promote EMAIL=alice@x.com   # role → admin
make user-demote EMAIL=alice@x.com    # role → user
make user-reset-password EMAIL=...    # random temp password, printed once
```

Plain-text output; unknown email exits non-zero with a clear message. No last-admin
guard (explicit decision). Role changes take effect on the user's next request —
sessions read the role from the DB, so no token invalidation is needed.

## 9. Configuration

Added to `Settings` (and documented in `.env-example`):

- `session_ttl_days: int = 14`
- `auth_rate_limit_attempts: int = 10`
- `auth_rate_limit_window_seconds: int = 60`

Removed: `admin_api_token`. Web: `API_BASE_URL` remains, now also used by the rewrite.

New dependency: `argon2-cffi` (documented in the API README with rationale).

## 10. Logging and security notes

- Component `api`, domain `general`, via the shared facade. Log `login failed` /
  `login success` / `user registered` with `user_id` context where available — never
  passwords, raw session tokens, or (for failures) the attempted email.
- Resumes remain sensitive personal data; upload and profile endpoints now additionally
  require a session and are ownership-scoped.
- Password hashes and token hashes never appear in API responses or logs.

## 11. Testing

- **Unit (API):** password policy schema, Argon2 hash/verify + rehash path, rate
  limiter windowing, session expiry/rolling logic, `manage_users` CLI (promote/demote/
  reset/list, unknown email).
- **API integration:** register → login → me → logout lifecycle; uniform login errors;
  409 on duplicate email; 429 on hammering; cookie flags; rolling-expiry bump.
- **Boundary sweep:** parametrized test walking every registered `/api/v1` route and
  asserting 401 without a session (allowlist: auth register/login, health) and 403 for
  non-admins on `/api/v1/admin/*`.
- **Ownership:** user A cannot read/modify user B's resumes/profiles (404).
- **Security regression:** resume upload requires a session (extends existing upload
  validation tests).
- **Web:** sign-in/sign-up form behavior, `useCurrentUser` states, middleware redirect
  logic; existing admin dashboard tests updated for TokenGate removal.
- All green via `make test` and `make lint`.

## 12. Documentation updates (same change)

- Root `README.md`: auth overview, gated boundary, user-management targets.
- `.env-example`: remove `ADMIN_API_TOKEN`, add the new settings.
- Compose files: remove `ADMIN_API_TOKEN` wiring; add `API_BASE_URL` for the web
  service if not already present.
- API README (or root README section): `argon2-cffi` dependency rationale.
- This spec lives at `docs/specs/M25-user-auth.md`. (Note: `docs/` was removed in
  commit 9d1aaec; AGENTS.md still designates `docs/` for long-form documentation, so
  this file re-establishes the directory.)

## 13. Definition of done

- Migrations apply cleanly (up and down) on a copy of the current schema.
- No `DEFAULT_USER_ID` default in any service signature; constant absent from
  non-migration code.
- `ADMIN_API_TOKEN` absent from code, env examples, compose, and docs.
- Boundary sweep, ownership, lifecycle, and CLI tests pass in Docker (`make test`).
- Lint/format pass (`make lint`).
- Squash-merged to master; `feature/M25-user-auth` branch kept.
