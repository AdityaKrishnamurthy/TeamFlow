# Plan 005 — Invitations

## Goal
Admins invite people by email with a role; the invitee accepts through a single-use, expiring link.

## Concepts you will learn
Secure random tokens · storing token hashes · expiry and single-use semantics · race conditions (unique constraints as the source of truth).

## Drift check
```bash
git log --oneline -5; cd backend && uv run pytest -q
```

## Scope
- `POST /projects/{id}/invitations` (email, role not above the inviter's) → 32-byte URL-safe token, only its SHA-256 hash stored, expires in 7 days. In development, the response includes the accept URL. Email delivery is added in plan 008 through the outbox.
- `GET /projects/{id}/invitations` (pending), `DELETE …/{invitation_id}` (revoke).
- `GET /invitations/{token}` → project name, inviter, role (public preview).
- `POST /invitations/{token}/accept` (authenticated; caller's email must match) → membership + `accepted_at` in one transaction. Second accept → 409; expired → 410.
- Re-inviting a pending email → 409 (partial unique index from plan 002).

## Steps
1. Create, list, revoke → `Add project invitations with hashed tokens`
2. Preview and accept → `Add invitation preview and acceptance`
3. Edge cases → `Test invitation expiry, reuse and concurrent acceptance`

## Acceptance criteria
- Raw tokens are never stored (tested).
- Two concurrent accepts create exactly one membership (tested with `asyncio.gather`).
- Admins can't invite as owner; members can't invite (tested).

## Verification
```bash
cd backend && uv run pytest -q
```

## Notes to write
`docs/notes/005-invitations.md`: why hash tokens; how the unique constraint prevents double-accept.

## Completion record
- Status: Done
- Verification output:
  - `uv run pytest -q`: `86 passed in 9.37s` (token hashing verified, role enforcement verified, 409 duplicate pending invite & already-member verified, preview + accept + email mismatch 403 + second accept 409 + expiry 410 verified, concurrent `asyncio.gather` acceptance creates exactly 1 membership).
  - `uv run ruff check .` and `uv run mypy app`: clean, 0 issues.
- Commits:
  - `395a965` Add project invitations with hashed tokens
  - `7ea05cb` Add invitation preview and acceptance
  - `Test invitation expiry, reuse and concurrent acceptance` (final step)
- Known limitations: Email delivery via outbox is added in Plan 008.
