import base64
import binascii
import json
from typing import Any

from app.core.errors import ProblemDetailError


def encode_cursor(payload: dict[str, Any]) -> str:
    """Encode pagination keyset state into an opaque URL-safe base64 token."""
    raw = json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8")
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def decode_cursor(cursor: str, *, expected_sort: str | None = None) -> dict[str, Any]:
    """Decode and validate an opaque base64url pagination cursor."""
    padding = "=" * (-len(cursor) % 4)
    try:
        raw = base64.urlsafe_b64decode((cursor + padding).encode("ascii"))
        data = json.loads(raw.decode("utf-8"))
    except (binascii.Error, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ProblemDetailError(
            status_code=400,
            title="Invalid cursor",
            detail="Pagination cursor is malformed.",
            error_type="https://teamflow.dev/problems/invalid-cursor",
        ) from exc

    if not isinstance(data, dict) or "id" not in data:
        raise ProblemDetailError(
            status_code=400,
            title="Invalid cursor",
            detail="Pagination cursor is malformed.",
            error_type="https://teamflow.dev/problems/invalid-cursor",
        )
    if expected_sort is not None and data.get("sort") != expected_sort:
        raise ProblemDetailError(
            status_code=400,
            title="Invalid cursor",
            detail="Pagination cursor does not match the active sort order.",
            error_type="https://teamflow.dev/problems/invalid-cursor",
        )
    return data
