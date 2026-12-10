"""Who called a write tool. The token itself is never logged."""

from __future__ import annotations

import logging

from fastmcp.server.dependencies import get_access_token

logger = logging.getLogger(__name__)


def log_write(tool: str) -> None:
    """Record the authenticated identity for an add or a search."""
    token = get_access_token()
    if token is None:
        logger.info("write %s identity=local", tool)
        return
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
    logger.info("write %s identity=%s via %s", tool, who, via)
