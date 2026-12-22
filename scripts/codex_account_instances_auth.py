"""scripts/codex_account_instances.py — auth slice.
"""
from __future__ import annotations

import base64
import json
from pathlib import Path
from typing import Any, Callable, Iterator, Literal




def _decode_jwt_payload(token: str) -> dict[str, Any]:
    """Decode a JWT payload without verifying the signature.

    Args:
        token: Compact JWT (header.payload.signature).

    Returns:
        The payload object, or ``{}`` when the token is not a JWT.
    """
    parts = token.split(".")
    if len(parts) < 2:
        return {}
    padded = parts[1] + "=" * (-len(parts[1]) % 4)
    try:
        decoded = base64.urlsafe_b64decode(padded.encode("ascii"))
        payload = json.loads(decoded)
    except (OSError, ValueError):
        return {}
    return payload if isinstance(payload, dict) else {}


def _account_from_auth(home: Path) -> str:
    """Return a non-secret account hint from ``auth.json`` if present.

    Args:
        home: One Codex home directory.

    Returns:
        Email or subject from the ChatGPT id_token, else empty. The token
        itself is never returned or logged.
    """
    auth_path = home / "auth.json"
    if not auth_path.is_file():
        return ""
    try:
        raw = json.loads(auth_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return ""
    if not isinstance(raw, dict):
        return ""
    tokens = raw.get("tokens")
    token = ""
    if isinstance(tokens, dict):
        token = str(tokens.get("id_token") or "")
    if not token:
        token = str(raw.get("id_token") or "")
    payload = _decode_jwt_payload(token) if token else {}
    for key in ("email", "preferred_username", "upn", "sub"):
        value = payload.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return ""


def _row_public(row: dict[str, Any]) -> dict[str, Any]:
    """Attach login status to a registry row without exposing tokens.

    Args:
        row: One registry instance object.

    Returns:
        A copy with ``logged_in`` and ``account`` fields for list/JSON output.
    """
    home = Path(str(row.get("home") or ""))
    account = _account_from_auth(home) if home else ""
    public = dict(row)
    public["logged_in"] = bool(account) or (home / "auth.json").is_file()
    public["account"] = account
    return public
