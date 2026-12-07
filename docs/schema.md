# Database Schema — TeamFlow

All tables use UUID v4 primary keys (except `project_members`, which uses a composite primary key) and timezone-aware `created_at` / `updated_at` timestamps.

```mermaid
erDiagram
    users {
        uuid id PK
        varchar email "unique lower(email)"
        varchar name
        varchar password_hash
        timestamptz created_at
        timestamptz updated_at
    }

    refresh_tokens {
        uuid id PK
        uuid user_id FK "ON DELETE CASCADE"
        varchar token_hash UK
        uuid family_id
        timestamptz expires_at
        timestamptz revoked_at
        uuid replaced_by FK "ON DELETE SET NULL"
        timestamptz created_at
        timestamptz updated_at
    }

    projects {
        uuid id PK
        varchar name
        text description
        uuid owner_id FK "ON DELETE RESTRICT"
        timestamptz created_at
        timestamptz updated_at
    }

    project_members {
        uuid project_id PK,FK "ON DELETE CASCADE"
        uuid user_id PK,FK "ON DELETE CASCADE"
        project_role role
        timestamptz created_at
        timestamptz updated_at
    }

    invitations {
        uuid id PK
        uuid project_id FK "ON DELETE CASCADE"
        varchar email "partial unique (project_id, lower(email)) WHERE accepted_at IS NULL"
        project_role role
        varchar token_hash UK
        uuid invited_by FK "ON DELETE SET NULL"
        timestamptz expires_at
        timestamptz accepted_at
        timestamptz created_at
        timestamptz updated_at
    }

    tasks {
        uuid id PK
        uuid project_id FK "ON DELETE CASCADE"
        varchar title
        text description
        task_status status
        task_priority priority
        uuid assignee_id FK "ON DELETE SET NULL"
        timestamptz due_date
        numeric position
        int version
        uuid created_by FK "ON DELETE SET NULL"
        timestamptz created_at
        timestamptz updated_at
    }

    comments {
        uuid id PK
        uuid task_id FK "ON DELETE CASCADE"
        uuid author_id FK "ON DELETE SET NULL"
        text body
        timestamptz edited_at
        timestamptz created_at
        timestamptz updated_at
    }

    activity_logs {
        uuid id PK
        uuid project_id FK "ON DELETE CASCADE"
        uuid actor_id FK "ON DELETE SET NULL"
        varchar entity_type
        uuid entity_id
        varchar action
        jsonb metadata
        timestamptz created_at
        timestamptz updated_at
    }

    outbox_events {
        uuid id PK
        varchar event_type
        jsonb payload
        outbox_status status
        int attempts
        timestamptz next_attempt_at
        text last_error
        timestamptz created_at
        timestamptz updated_at
    }

    idempotency_keys {
        uuid id PK
        uuid user_id FK "ON DELETE CASCADE"
        varchar key "unique (user_id, key)"
        varchar request_hash
        int response_status
        jsonb response_body
        timestamptz expires_at
        timestamptz created_at
        timestamptz updated_at
    }

    users ||--o{ refresh_tokens : "owns"
    refresh_tokens |o--o| refresh_tokens : "replaced_by"
    users ||--o{ projects : "owns"
    projects ||--o{ project_members : "has"
    users ||--o{ project_members : "joins"
    projects ||--o{ invitations : "issues"
    users |o--o{ invitations : "invites"
    projects ||--o{ tasks : "contains"
    users |o--o{ tasks : "assigned"
    users |o--o{ tasks : "created"
    tasks ||--o{ comments : "has"
    users |o--o{ comments : "authored"
    projects ||--o{ activity_logs : "records"
    users |o--o{ activity_logs : "performs"
    users ||--o{ idempotency_keys : "caches"
```

## Indexes
- `uq_users_email_lower`: unique index on `lower(email)` in `users`.
- `uq_invitations_pending_project_email`: partial unique index on `(project_id, lower(email)) WHERE accepted_at IS NULL` in `invitations`.
- `uq_idempotency_keys_user_id_key`: unique constraint on `(user_id, key)` in `idempotency_keys`.
- `ix_tasks_project_status_position`: `(project_id, status, position)` in `tasks`.
- `ix_tasks_assignee_id`: `(assignee_id)` in `tasks`.
- `ix_comments_task_id_created_at`: `(task_id, created_at)` in `comments`.
- `ix_activity_logs_project_id_created_at_desc`: `(project_id, created_at DESC)` in `activity_logs`.
- `ix_outbox_events_status_next_attempt_at`: `(status, next_attempt_at)` in `outbox_events`.
