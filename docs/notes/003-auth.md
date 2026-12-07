# Plan 003 Notes — Authentication, Argon2id, JWT, and Refresh Token Rotation

## Login → Refresh → Reuse Detection Sequence

```mermaid
sequenceDiagram
    actor User as Client Browser
    participant API as FastAPI Auth
    participant DB as PostgreSQL

    User->>API: POST /auth/login (email, password)
    API->>DB: Verify Argon2id hash, create refresh token T1 (family F1, stored SHA-256)
    API-->>User: 200 OK (access JWT + Set-Cookie refresh_token=T1; HttpOnly; Secure; SameSite=Lax; Path=/auth)

    Note over User,API: Access JWT expires after 15 min
    User->>API: POST /auth/refresh (Cookie: T1)
    API->>DB: Lock T1 FOR UPDATE, create T2 in family F1, set T1.replaced_by = T2.id
    API-->>User: 200 OK (new access JWT + Set-Cookie refresh_token=T2)

    Note over User,API: Attacker replays stolen T1
    User->>API: POST /auth/refresh (Cookie: T1)
    API->>DB: T1.replaced_by is NOT NULL -> revoke ALL tokens in family F1!
    API-->>User: 401 Unauthorized (application/problem+json)

    User->>API: POST /auth/refresh (Cookie: T2)
    API->>DB: T2.revoked_at is NOT NULL
    API-->>User: 401 Unauthorized (session terminated, must re-login)
```

## Key Concepts

### 1. Argon2id vs encryption
Passwords are never encrypted (which would allow decryption if the key leaked); they are hashed one-way with **Argon2id**, which combines memory-hardness (resisting GPU/ASIC brute-force cracking) and side-channel resistance, outputting a salted `$argon2id$...` string.

### 2. Why refresh tokens are stored hashed (SHA-256)
Refresh tokens are high-entropy 256-bit random values, not low-entropy human passwords, so a fast cryptographic hash (SHA-256) suffices without slowing down every refresh. Storing only the hash means a read-only database leak cannot be used to mint new sessions directly.

### 3. Why refresh cookies are `httpOnly`, `Secure`, `SameSite=Lax`, and scoped to `/auth`
- `HttpOnly`: blocks `document.cookie` JavaScript access, preventing XSS scripts from exfiltrating the long-lived refresh credential.
- `Secure`: restricts transmission to HTTPS (or localhost in modern browsers).
- `SameSite=Lax`: blocks cross-site CSRF form/fetch posts while preserving top-level navigation.
- `Path=/auth`: ensures the cookie isn't transmitted on every API request—only `/auth/refresh` and `/auth/logout`.

### 4. Why access tokens are short-lived (15 minutes)
Access JWTs are stateless, so they cannot be revoked individually without a lookup on every request. Keeping their lifetime short (15 min) bounds the exposure window of a leaked JWT while relying on stateful, revocable refresh tokens for session continuity.

### 5. Why login verifies a dummy hash when an email isn't found
Running Argon2id verification against a precomputed dummy hash when no user row exists ensures valid and non-existent emails take roughly the same time, preventing timing-based email enumeration.

## Interview Questions & Short Answers

1. **How does refresh token reuse detection work if an attacker steals a token?**
   Every login starts a `family_id`. Each `/auth/refresh` marks the old token `replaced_by = new_id`. If a replaced or revoked token is ever presented again, the server revokes the entire `family_id`, immediately locking out both attacker and victim until the legitimate user logs in again.

2. **Why put the access token in memory on the frontend and the refresh token in an `httpOnly` cookie?**
   In-memory JS variables are immune to CSRF and cleared on tab close, while the `httpOnly` refresh cookie is immune to XSS exfiltration and automatically restores a fresh access token on reload.

3. **Why commit the family revocation before raising the `401` exception?**
   If an error causes the DB transaction to roll back, the `revoked_at` update would vanish and the attacker could keep retrying. Committing before raising ensures the revocation sticks.

4. **Why limit failed logins per `(IP, email)` instead of only per `email` or only per `IP`?**
   Limiting solely by email lets an attacker lock out any victim from anywhere (DoS); limiting solely by IP blocks shared office/campus NATs. Keying on `(IP, email)` stops credential stuffing on an account from one origin without locking out the legitimate user elsewhere.

5. **Why does password change revoke all refresh token families for that user?**
   If a user changes their password after suspecting compromise, revoking every active refresh family ensures no previously logged-in device can silently mint new access tokens.
