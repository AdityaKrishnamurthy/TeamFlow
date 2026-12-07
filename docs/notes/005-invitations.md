# Plan 005 Notes — Project Invitations

## Key Concepts

### 1. Why invitation tokens are hashed before storage
Like refresh tokens, the raw 32-byte URL-safe secret is returned/emailed to the invitee only once, while PostgreSQL stores only its SHA-256 hex digest (`invitations.token_hash`). Even if database backups or read replicas leak, nobody can reconstruct valid invitation links.

### 2. How row locking + database constraints prevent double-accept race conditions
Suppose an invitee double-clicks "Accept" and two `POST /invitations/{token}/accept` requests hit the API simultaneously:
1. Each request runs `SELECT ... FROM invitations WHERE token_hash = :h FOR UPDATE`, serializing concurrent transactions on the same invitation row.
2. The first request observes `accepted_at IS NULL`, inserts `ProjectMember(project_id, user_id, role)`, sets `accepted_at = now()`, logs `invitation.accepted`, and commits.
3. The second request unblocks after the commit, reads the updated `accepted_at IS NOT NULL`, and cleanly returns `409 Conflict`.
4. Even if two distinct invitation paths raced, the composite primary key `(project_id, user_id)` on `project_members` guarantees at the database level that at most one membership row can exist.

### 3. Why pending invite uniqueness uses a partial unique index
`uq_invitations_pending_project_email` enforces uniqueness on `(project_id, lower(email)) WHERE accepted_at IS NULL`. That blocks duplicate active invitations to the same person while allowing historical accepted invitations to stay in the audit trail (or re-inviting someone who later left).

### 4. Expiry and email matching
- Expired tokens return `410 Gone` (distinct from `404` invalid token and `409` already accepted) so the UI can show an accurate explanation.
- Acceptance checks `normalize_email(current_user.email) == normalize_email(invitation.email)` so a leaked link cannot be redeemed by an arbitrary third party.

## Interview Questions & Short Answers

1. **Why return `410 Gone` for an expired invitation instead of `404` or `400`?**
   `410` specifically tells the client and user that the resource existed but is permanently no longer valid (expired), allowing the UI to suggest asking an admin for a fresh invite.

2. **How do you guarantee two concurrent accept requests never create duplicate memberships?**
   Lock the `Invitation` row with `SELECT ... FOR UPDATE`, verify `accepted_at IS NULL`, insert `ProjectMember` (backed by its composite PK `(project_id, user_id)`), and set `accepted_at` in one transaction.

3. **Why does `revoke` delete pending invitations instead of just setting a flag?**
   With the partial unique index `WHERE accepted_at IS NULL`, deleting a revoked pending invite immediately allows an admin to re-invite that same email later without colliding with a stale row.

4. **Why does `GET /invitations/{token}` not require authentication?**
   An invitee clicking an email link might not be logged in (or registered) yet; the preview gives them the project name, inviter, and target role so they know what they are signing up or logging in to accept.

5. **Why verify that the authenticated user's email matches `invitation.email` on accept?**
   It binds the invitation to the intended recipient's verified email identity rather than treating the URL as an anonymous bearer capability for any registered account.
