import ssl

from sqlalchemy.engine import URL, make_url


def async_database_url(value: str) -> URL:
    """Adapt a standard Postgres URL to asyncpg without weakening Neon TLS."""
    url = make_url(value)
    if url.drivername in {"postgres", "postgresql"}:
        url = url.set(drivername="postgresql+asyncpg")
    if url.drivername == "postgresql+asyncpg":
        sslmode = url.query.get("sslmode")
        # asyncpg uses ssl, whereas Neon's libpq URLs use sslmode.
        if sslmode:
            if sslmode not in {"require", "verify-full"}:
                url = url.update_query_dict({"ssl": sslmode})
            url = url.difference_update_query(["sslmode"])
        # asyncpg negotiates SCRAM itself; it has no channel_binding keyword.
        url = url.difference_update_query(["channel_binding"])
    return url


def async_connect_args(value: str) -> dict[str, ssl.SSLContext]:
    """Use the operating system trust store for Neon certificate verification."""
    url = make_url(value)
    if url.query.get("sslmode") in {"require", "verify-full"}:
        return {"ssl": ssl.create_default_context()}
    return {}
