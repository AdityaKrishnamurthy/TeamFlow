# Cloud Deployment Guide

TeamFlow separates stateful storage (**Neon PostgreSQL 16** and **Upstash Redis 7**) from stateless compute (**Render** API + `arq` worker + nightly cron, and **Vercel** Next.js frontend).

## 1. Provision Managed Stores

1. **Neon (PostgreSQL 16):**
   - Create a project and copy the pooled/direct Postgres URI using the async SQLAlchemy scheme:
     `postgresql+asyncpg://<user>:<password>@<host>/<db>?ssl=require`
2. **Upstash (Redis 7):**
   - Create a Redis database and copy the TLS endpoint:
     `rediss://default:<password>@<host>:<port>/0`

## 2. Deploy Backend & Worker on Render

1. Connect the repository in Render and apply [`render.yaml`](../render.yaml).
2. Configure environment variables for `teamflow-api` and `teamflow-worker`:
   - `DATABASE_URL`: Neon `postgresql+asyncpg://...` string
   - `REDIS_URL`: Upstash `rediss://...` string
   - `JWT_SECRET`: shared 64-byte random secret (`openssl rand -hex 32`)
   - `COOKIE_SECURE`: `true`
   - `FRONTEND_URL`: exact production Vercel origin (e.g., `https://teamflow.vercel.app`)
   - `SMTP_HOST`, `SMTP_PORT`, `SMTP_FROM`: transactional SMTP relay (e.g., Resend SMTP, Postmark, or Mailtrap)
   - `ADMIN_EMAILS`: comma-separated emails allowed to inspect/requeue `/admin/outbox`
3. Verify `teamflow-api` `/health` returns `200 {"status": "ok"}` and `preDeployCommand` ran `alembic upgrade head`.
4. Run `uv run --no-sync python scripts/reset_demo.py` once (and confirm `teamflow-demo-reset` cron is scheduled daily at `03:00 UTC`).

## 3. Deploy Frontend on Vercel

1. Import `frontend/` in Vercel (preset defined in [`frontend/vercel.json`](../frontend/vercel.json)).
2. Set environment variables:
   - `NEXT_PUBLIC_API_URL`: Render API URL (e.g., `https://teamflow-api.onrender.com`)
   - `NEXT_PUBLIC_DEMO_EMAIL` / `NEXT_PUBLIC_DEMO_PASSWORD` (optional, enables the one-click Demo Sign-In button on `/login`)
3. Redeploy after configuring `FRONTEND_URL` on Render so strict CORS allows credentialed `/auth/refresh` cookies cleanly.

## Cookie & WebSocket Notes Across Separate Subdomains

- When the frontend (`https://app.domain`) and API (`https://api.domain`) sit on different subdomains/domains, cookies require `SameSite=Lax` (same apex domain like `app.example.com` + `api.example.com`) or `SameSite=None; Secure` (different top-level domains such as `vercel.app` + `onrender.com`). Adjust `samesite` via reverse proxy or custom domain under one apex domain for cleanest first-party cookie behavior.
