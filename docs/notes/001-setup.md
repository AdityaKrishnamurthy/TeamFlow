# Plan 001 Notes — Repository Setup, Tooling, and CI

## Key Concepts

### 1. Why `uv` instead of `pip` or `poetry`
`uv` manages Python versions (`.python-version` pins `3.12`), virtual environments (`.venv`), and locked dependencies (`uv.lock`) in one fast tool. Unlike plain `pip install -r requirements.txt`, `uv.lock` records exact hashes and transitive dependency versions so every developer machine and CI runner installs identical packages (`uv sync --frozen`).

### 2. Why a FastAPI application factory (`create_app`)
Instead of configuring one global `app = FastAPI()` at import time, `create_app(settings)` constructs and returns a fresh `FastAPI` instance from an injected `Settings` object. That makes tests deterministic—each test can pass test-specific settings without leaking state or mutating process-wide environment variables—while `app = create_app()` at module bottom still gives `uvicorn app.main:app` an ASGI entry point.

### 3. What CI does
`.github/workflows/ci.yml` runs automatically on pushes and pull requests to `main`. It runs two independent jobs in parallel:
- **Backend checks:** installs Python 3.12 and locked deps with `uv`, runs `ruff check` and `ruff format --check` for lint/formatting, `mypy app` in strict mode for static type safety, and `pytest -q` for automated tests.
- **Frontend checks:** installs exact `package-lock.json` versions via `npm ci`, checks ESLint (`npm run lint`), runs TypeScript (`tsc --noEmit`), and verifies the production bundle compiles (`npm run build`).

### 4. What Docker Compose health checks are
A container can be "Up" seconds before Postgres or Redis is actually ready to accept queries. Each service in `docker-compose.yml` defines a `healthcheck` (`pg_isready`, `redis-cli ping`, `/mailpit readyz`). Docker runs those probes on an interval so `docker compose up -d --wait` and dependent containers only treat a service as ready once it answers real connections.

## Interview Questions & Short Answers

1. **Why use `pydantic-settings` instead of calling `os.getenv()` everywhere?**
   `pydantic-settings` centralizes configuration in one typed `Settings` class, loads `.env` files automatically, parses types (`int` for ports, `bool` for flags), and fails fast at startup if a required variable is malformed or missing.

2. **What is the difference between `uv.lock` / `package-lock.json` and `pyproject.toml` / `package.json`?**
   `pyproject.toml` and `package.json` declare compatible version ranges; the lockfiles freeze the exact resolved versions (including transitive dependencies) so builds are reproducible across environments.

3. **Why put both backend and frontend in a monorepo?**
   API contract changes, OpenAPI type generation, migrations, and end-to-end tests can be reviewed and committed together in a single pull request while keeping separate runtimes (`uv` vs `npm`).

4. **Why separate `ruff` and `mypy` in CI?**
   `ruff` checks syntax style, unused imports, formatting, and common bug patterns quickly, whereas `mypy --strict` verifies static type consistency across function boundaries and schemas before runtime.

5. **What happens if you omit health checks in `docker-compose.yml`?**
   Startup scripts or dependent workers may race against database initialization and fail with connection-refused errors even though `docker compose ps` shows the container started.
