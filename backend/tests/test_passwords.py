from app.auth.passwords import (
    hash_password,
    hash_password_async,
    needs_rehash,
    verify_password,
    verify_password_async,
)


def test_hash_password_produces_argon2id_format() -> None:
    hashed = hash_password("correct-horse-battery-staple")
    assert hashed.startswith("$argon2id$")
    assert verify_password("correct-horse-battery-staple", hashed) is True
    assert verify_password("wrong-password", hashed) is False
    assert needs_rehash(hashed) is False


def test_verify_password_rejects_malformed_hash() -> None:
    assert verify_password("anything-here", "not-a-valid-argon2-hash") is False


async def test_async_password_helpers() -> None:
    hashed = await hash_password_async("another-strong-passphrase")
    assert hashed.startswith("$argon2id$")
    assert await verify_password_async("another-strong-passphrase", hashed) is True
    assert await verify_password_async("nope", hashed) is False
