import ssl

from app.db.url import async_connect_args, async_database_url


def test_neon_url_preserves_encoded_credentials_and_uses_verified_tls() -> None:
    value = (
        "postgresql://user:p%40ss%2Fword@db.example/neondb"
        "?sslmode=require&channel_binding=require"
    )
    url = async_database_url(value)
    assert url.drivername == "postgresql+asyncpg"
    assert url.password == "p@ss/word"
    assert "sslmode" not in url.query
    assert "channel_binding" not in url.query
    context = async_connect_args(value)["ssl"]
    assert context.check_hostname
    assert context.verify_mode == ssl.CERT_REQUIRED


def test_local_asyncpg_url_keeps_existing_connection_behavior() -> None:
    value = "postgresql+asyncpg://teamflow:teamflow@localhost:5432/teamflow"
    assert str(async_database_url(value).drivername) == "postgresql+asyncpg"
    assert async_connect_args(value) == {}


def test_optional_asyncpg_query_parameters_are_preserved() -> None:
    url = async_database_url(
        "postgresql://user:password@db.example/db?sslmode=require"
        "&prepared_statement_cache_size=0"
    )
    assert url.query["prepared_statement_cache_size"] == "0"
