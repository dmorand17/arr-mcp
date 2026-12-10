"""HTTP authentication.

stdio is unauthenticated. HTTP is a static bearer token. When
MCP_OAUTH_PROVIDER is github or google, that process also runs one FastMCP
OAuth proxy (GitHubProvider or GoogleProvider). The bearer token is still
accepted. See docs/oauth-github.md and docs/oauth-google.md.

One process cannot advertise two authorization servers. Offering both
providers means two instances and two hostnames.
"""

from __future__ import annotations

from fastmcp.server.auth import AuthProvider

from arr_mcp.auth.allowlist import allow_github_login, allow_google_email
from arr_mcp.auth.bearer import EnvBearerAuth
from arr_mcp.auth.oauth import build_oauth
from arr_mcp.config import ConfigError, Settings

__all__ = [
    "EnvBearerAuth",
    "allow_github_login",
    "allow_google_email",
    "build_auth",
]


def build_auth(settings: Settings) -> AuthProvider | None:
    """Auth for this process. stdio stays open. HTTP never starts without a token."""
    if settings.transport != "http":
        return None
    if not settings.auth_token:
        raise ConfigError(
            "Refusing to start HTTP transport without MCP_AUTH_TOKEN. "
            "Set a long random bearer token; the server will not listen without one."
        )
    if settings.oauth_provider is None:
        return EnvBearerAuth(settings.auth_token)
    return build_oauth(settings)
