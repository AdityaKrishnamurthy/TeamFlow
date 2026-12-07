# Plan 003 — Authentication: Argon2, JWT, rotating refresh tokens

## Goal
Secure registration and login with short-lived access tokens and rotating refresh tokens that detect theft (reuse) and can be revoked.

## Concepts you will learn
Hashing (Argon2id) vs encryption · JWT structure and claims · access vs refresh tokens · rotation and reuse detection · httpOnly/Secure/SameSite cookies · user enumeration.

## Drift check
```bash
git log --oneline -5; cd backend && uv run alembic current && uv run pytest -q
```

## Scope
- `POST /auth/register` (name, email, password ≥ 10 chars) → 201.
- `POST /auth/login` → access JWT (15 min; `sub`, `exp`, `iat`, `jti`) in the body; refresh token (random 256-bit, stored **hashed**) in an httpOnly, Secure, SameSite=Lax cookie scoped to `/auth`. Generic error message for wrong email or password.
- `POST /auth/refresh` → rotate: old token gets `replaced_by`, a new one is issued in the same `family_id`. **If a revoked or replaced token is presented, revoke the whole family** and return 401.
- `POST /auth/logout` → revoke the family, clear the cookie.
- `GET /users/me`, `PATCH /users/me`, `POST /users/me/password` (needs current password; revokes all families).
- `get_current_user` dependency.
- Failed-login limiting per IP + email (simple Redis counter; the general rate limiter comes in plan 010).

## Out of scope
OAuth, email verification, password reset by email.

## Steps
1. Argon2 hashing + tests → `Hash passwords with Argon2id`
2. Register, login, access tokens → `Add registration and login with JWT access tokens`
3. Refresh rotation + reuse detection → `Add refresh token rotation with reuse detection`
4. Logout, profile, password change → `Add logout, profile and password change`
5. Failed-login limiting → `Limit repeated failed logins`

## Acceptance criteria
- Stored password values start with `$argon2id$` (tested); passwords are never logged.
- Reusing a refresh token revokes its family; later calls with that family return 401 (tested).
- Expired access token → 401 problem+json.
- Password change invalidates existing refresh tokens (tested).
- Coverage of `app/auth` ≥ 90%.

## Verification
```bash
cd backend && uv run pytest -q --cov=app/auth --cov-report=term-missing && uv run ruff check . && uv run mypy app
```

## Notes to write
`docs/notes/003-auth.md`: sequence diagram of login → refresh → reuse detected; why refresh tokens are hashed, why cookies are httpOnly, why access tokens are short-lived.

## Completion record
- Status: Done
- Verification output:
  - `uv run pytest -q --cov=app/auth --cov-report=term-missing`: `21 passed in 7.55s`, `app/auth` total coverage **97%** (`passwords.py` 100%, `router.py` 100%, `rate_limit.py` 97%, `dependencies.py` 95%, `schemas.py` 95%, `service.py` 95%, `tokens.py` 95%).
  - `uv run ruff check .`: `No issues found`.
  - `uv run mypy app`: `No issues found`.
- Commits:
  - `51bfd8a` Hash passwords with Argon2id
  - `9012850` Add registration and login with JWT access tokens
  - `db5eb38` Add refresh token rotation with reuse detection
  - `bafbfc7` Add logout, profile and password change
  - `Limit repeated failed logins` (final step)
- Known limitations: None. General per-endpoint rate limiting is deferred to Plan 010.
