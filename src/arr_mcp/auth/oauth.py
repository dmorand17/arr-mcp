"""One FastMCP OAuth proxy per process, with the static bearer checked first.

Protected-resource metadata advertises a single authorization server.
GitHubProvider and GoogleProvider each own `/authorize`, `/token`, and
`/auth/callback`. This process therefore runs one of them. A second sign-in
provider is a second process and a second public hostname.

The static MCP_AUTH_TOKEN is accepted before FastMCP swaps its JWT for the
upstream token, so a non-browser client never starts that exchange.
"""

from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Protocol

import fastmcp
from fastmcp.server.auth import AccessToken
from fastmcp.server.auth.providers.github import GitHubProvider
from fastmcp.server.auth.providers.google import GoogleProvider

from arr_mcp.auth.allowlist import allow_github_login, allow_google_email
from arr_mcp.auth.bearer import EnvBearerAuth
from arr_mcp.config import ConfigError, Settings

logger = logging.getLogger(__name__)

GOOGLE_SCOPES = [
    "openid",
    "https://www.googleapis.com/auth/userinfo.email",
    "https://www.googleapis.com/auth/userinfo.profile",
]
CALLBACK_PATH = "/auth/callback"
# Google checks each token with two calls (tokeninfo, userinfo). Reuse a good result for
# this long so a burst of requests makes them once. A revoked token still works until then.
GOOGLE_TOKEN_CACHE_SECONDS = 900

Allow = Callable[[dict[str, object] | None, set[str]], bool]
LoadToken = Callable[[str], Awaitable[AccessToken | None]]


class _TokenLoader(Protocol):
    load_access_token: LoadToken
    verify_token: LoadToken


def identity_claims(access: AccessToken) -> dict[str, object]:
    """Flatten provider claims. Upstream refresh claims fill gaps only."""
    raw = access.claims or {}
    claims: dict[str, object] = dict(raw)
    upstream = claims.get("upstream_claims")
    if isinstance(upstream, dict):
        for key, value in upstream.items():
            claims.setdefault(str(key), value)
    return claims


def _verified_google_email(claims: dict[str, object]) -> bool:
    verified = claims.get("email_verified")
    if isinstance(verified, str):
        return verified.casefold() == "true"
    return verified is not False


def install_token_gate(
    provider: _TokenLoader,
    bearer: EnvBearerAuth,
    allow: Allow,
    allowed: set[str],
    provider_name: str,
    required_scopes: list[str],
) -> _TokenLoader:
    """Accept the static bearer, then an allowlisted OAuth identity.

    RequireAuthMiddleware rejects a token that lacks the provider's scopes
    with 403 insufficient_scope. The owner token is not an OAuth grant, so it
    carries those scopes explicitly and still identifies the caller as owner.
    """
    original = provider.load_access_token
    owner_scopes = list(required_scopes)

    async def load_access_token(token: str) -> AccessToken | None:
        static = await bearer.verify_token(token)
        if static is not None:
            return static.model_copy(update={"scopes": owner_scopes})
        access = await original(token)
        if access is None:
            return None
        claims = identity_claims(access)
        if provider_name == "google" and not _verified_google_email(claims):
            logger.info("rejected google identity; email is not verified")
            return None
        if not allow(claims, allowed):
            who = claims.get("login") or claims.get("email") or "unknown"
            logger.info("rejected %s identity %s", provider_name, who)
            return None
        return access

    provider.load_access_token = load_access_token
    provider.verify_token = load_access_token
    return provider


def _use_storage(directory: str) -> None:
    path = Path(directory)
    try:
        path.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise ConfigError(f"MCP_OAUTH_STORAGE {path} is not writable") from exc
    if not path.is_dir():
        raise ConfigError(f"MCP_OAUTH_STORAGE {path} is not a directory")
    # FastMCP builds its encrypted FileTreeStore under settings.home.
    # The default DiskStore path is not used.
    fastmcp.settings.home = path


def build_oauth(settings: Settings) -> GitHubProvider | GoogleProvider:
    """GitHubProvider or GoogleProvider for the configured public origin."""
    if settings.oauth_provider not in {"github", "google"}:
        raise ConfigError("MCP_OAUTH_PROVIDER must be github or google")
    if not settings.public_url or not settings.jwt_signing_key or not settings.auth_token:
        raise ConfigError("OAuth settings are incomplete")
    _use_storage(settings.oauth_storage)
    bearer = EnvBearerAuth(settings.auth_token)
    if settings.oauth_provider == "github":
        if not settings.github_client_id or not settings.github_client_secret:
            raise ConfigError("GitHub OAuth client credentials are missing")
        provider: GitHubProvider | GoogleProvider = GitHubProvider(
            client_id=settings.github_client_id,
            client_secret=settings.github_client_secret,
            base_url=settings.public_url,
            redirect_path=CALLBACK_PATH,
            jwt_signing_key=settings.jwt_signing_key,
        )
        install_token_gate(
            provider,
            bearer,
            allow_github_login,
            set(settings.github_allowlist),
            "github",
            required_scopes=list(provider.required_scopes or []),
        )
        return provider
    if not settings.google_client_id or not settings.google_client_secret:
        raise ConfigError("Google OAuth client credentials are missing")
    google = GoogleProvider(
        client_id=settings.google_client_id,
        client_secret=settings.google_client_secret,
        base_url=settings.public_url,
        redirect_path=CALLBACK_PATH,
        required_scopes=GOOGLE_SCOPES,
        jwt_signing_key=settings.jwt_signing_key,
        cache_ttl_seconds=GOOGLE_TOKEN_CACHE_SECONDS,
    )
    install_token_gate(
        google,
        bearer,
        allow_google_email,
        set(settings.google_allowlist),
        "google",
        required_scopes=list(google.required_scopes or []),
    )
    return google
