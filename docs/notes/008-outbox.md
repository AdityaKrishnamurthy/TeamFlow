# Plan 008 Notes — Transactional Outbox and Background Worker

## The Dual-Write Problem and Outbox Solution

```mermaid
flowchart LR
    subgraph DualWrite["Broken Dual-Write (Anti-Pattern)"]
        A1["1. COMMIT Postgres"] --> B1["2. Send SMTP / Redis pub/sub"]
        A1 -. "Crash before step 2 -> lost event" .-> X1["Inconsistent state"]
    end

    subgraph Outbox["Transactional Outbox (TeamFlow)"]
        T1["Single DB Transaction: INSERT/UPDATE entity + INSERT outbox_events"] --> W1["arq Worker polls every 1s with SELECT ... FOR UPDATE SKIP LOCKED"]
        W1 --> H1["Idempotent Handler (SMTP / Redis pub/sub)"]
        H1 -->|"Success"| D1["Mark done + Redis handled key"]
        H1 -->|"Failure < 8"| R1["attempts += 1, backoff min(2^attempts, 300)s + jitter"]
        H1 -->|"Failure == 8"| DLQ["Mark dead + expose in /admin/outbox"]
    end
```

## Key Concepts

### 1. Why the transactional outbox solves dual-write failures
If the API commits to PostgreSQL and then tries to publish to Redis or send an email directly, a crash or network blip between the two leaves the database updated with no email/WebSocket event sent; conversely, sending email *before* committing sends phantom emails if the database transaction rolls back (e.g. a `409 Conflict`). Writing `outbox_events` inside the **same database transaction** ties side effects to database ACID guarantees: rolled-back mutations leave zero outbox rows, and committed mutations are guaranteed to be relayed once the worker runs.

### 2. Why `SELECT ... FOR UPDATE SKIP LOCKED` enables parallel workers
Running multiple worker processes concurrently without coordination would pick up the same `pending` rows twice. `FOR UPDATE SKIP LOCKED` tells PostgreSQL: *"Lock up to 100 due rows that aren't already locked by another worker, skipping locked rows instead of blocking."* Each worker claims a disjoint batch, marks them `processing`, releases the transaction lock, performs external I/O (SMTP/Redis), and updates final status (`done` or `pending`/`dead`).

### 3. At-least-once delivery and idempotent handlers
If a worker delivers an email and crashes before updating the outbox row to `done`, another worker will re-claim the row after the stale `processing` timeout (at-least-once delivery). Recording `outbox:handled:{event_id}` in Redis (plus keying side effects by event ID) prevents duplicate external deliveries on crash recovery while allowing `/admin/outbox/{id}/retry` to clear the marker when an operator explicitly retries a dead-lettered event.

### 4. Exponential backoff with jitter and dead-lettering
Transient downstream outages (SMTP/DNS hiccups) shouldn't hammer the service or drop events permanently. Each failure increments `attempts` and schedules `next_attempt_at = now + min(2^attempts, 300)s + jitter` (preventing synchronized retry storms). After 8 attempts, the event moves to `dead` with `last_error` so operators can inspect and replay it via `GET /admin/outbox?status=dead` and `POST /admin/outbox/{id}/retry`.

## Interview Questions & Short Answers

1. **Why not just use FastAPI `BackgroundTasks` for invitation emails?**
   `BackgroundTasks` lives only in the web process's memory—if the process restarts, deploys, or crashes, queued tasks disappear permanently, whereas outbox rows survive restarts in PostgreSQL.

2. **Why release the database lock (`status='processing'`) before calling SMTP?**
   Holding a database row/connection lock across slow network I/O (like SMTP TLS handshakes) exhausts connection pools under load. Claiming rows first and updating `done` afterwards keeps DB transactions tiny.

3. **What happens if a worker crashes while an event is `processing`?**
   `claim_due_events` also reclaims rows stuck in `processing` past `STALE_PROCESSING_TIMEOUT` (2 minutes), ensuring no event stays orphaned forever.

4. **Why add jitter to exponential backoff?**
   Without jitter, thousands of events failing during a brief outage all schedule retries at the exact same future second, causing a thundering herd on recovery.

5. **Why is Redis idempotency keyed by `event.id` safe across `POST /admin/outbox/{id}/retry`?**
   Successful handlers record `outbox:handled:{event.id}` only after succeeding, and the admin retry endpoint explicitly deletes that Redis key when resetting a `dead` event back to `pending`.
