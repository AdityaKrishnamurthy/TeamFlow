# Neon connections

TeamFlow retains SQLAlchemy and asyncpg. Neon supplies standard Postgres URLs;
the backend adapts their driver and TLS parameters without rewriting secrets.
Application traffic uses the pooled URL; Alembic uses the direct URL for schema
changes. Python's default SSL context validates the certificate and hostname
against the system trust store. The database remains private to the backend.

## Interview questions

1. Why retain asyncpg? It already powers the async SQLAlchemy backend.
2. Why two URLs? Runtime traffic uses pooling; migrations use a direct connection.
3. Why adapt sslmode? asyncpg expects ssl rather than libpq's sslmode keyword.
4. Why use an SSL context? It verifies the certificate and hostname using the system trust store.
5. How was persistence verified? HTTP requests created and read a task against Neon, then removed the temporary data.
