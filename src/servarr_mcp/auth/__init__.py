"""HTTP authentication.

v1 returns a static bearer verifier. ``build_auth`` is the only place that
chooses the provider, and the server passes that object straight to FastMCP.

Later this function can return an OAuth ``AuthProvider`` without changing the
server. The intended shape is:

- ``GitHubProvider`` for browser sign-in, then ``allow_github_login``
- ``GoogleProvider`` for browser sign-in, then ``allow_google_email``
- ``EnvBearerAuth`` still accepted, so clients that only have a bearer token
  keep working

Those providers need a public base URL (https://mcp.dougie-mo.cc) and a
persistent ``client_storage`` directory. claude.ai web connectors register an
OAuth client dynamically; that registration is lost if the container disk is
ephemeral. See the README roadmap.
"""

from __future__ import annotations

from fastmcp.server.auth import AuthProvider

from servarr_mcp.auth.allowlist import allow_github_login, allow_google_email
from servarr_mcp.auth.bearer import EnvBearerAuth
from servarr_mcp.config import ConfigError, Settings

__all__ = [
    "EnvBearerAuth",
    "allow_github_login",
    "allow_google_email",
    "build_auth",
]


def build_auth(settings: Settings) -> AuthProvider | None:
    """Auth for this process. stdio is unauthenticated. HTTP is bearer-only in v1."""
    if settings.transport != "http":
        return None
    if not settings.auth_token:
        raise ConfigError(
            "Refusing to start HTTP transport without MCP_AUTH_TOKEN. "
            "Set a long random bearer token; the server will not listen without one."
        )
    return EnvBearerAuth(settings.auth_token)
