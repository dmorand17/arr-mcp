"""Who called a tool. The token itself is never logged."""

from __future__ import annotations

import logging

from fastmcp.server.dependencies import get_access_token

logger = logging.getLogger(__name__)


def caller() -> str:
    """The authenticated caller as "name via bearer|oauth", or "local" without a token."""
    token = get_access_token()
    if token is None:
        return "local"
    claims = token.claims or {}
    upstream = claims.get("upstream_claims")
    if isinstance(upstream, dict):
        merged: dict[str, object] = {str(key): value for key, value in upstream.items()}
        merged.update({key: value for key, value in claims.items() if value is not None})
    else:
        merged = dict(claims)
    login = merged.get("login")
    email = merged.get("email")
    who = login or email or token.subject or token.client_id or "unknown"
    via = "bearer" if token.subject == "owner" and token.client_id == "owner" else "oauth"
    return f"{who} via {via}"


def log_write(tool: str) -> None:
    """Record the authenticated identity for a tool that changes the server."""
    logger.info("write %s identity=%s", tool, caller())
