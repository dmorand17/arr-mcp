"""Environment and CLI configuration.

Sonarr and Radarr are optional individually. HTTP mode is not: it refuses to
start unless MCP_AUTH_TOKEN is set. The HTTP path defaults to `/` so the public
URL is the site root.

MDBLIST_API_KEY is optional. Without it the MDBList tools explain how to set it.

OAuth is off unless MCP_OAUTH_PROVIDER is github or google. One process runs
one provider. An enabled provider with an empty allowlist refuses to start.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from urllib.parse import urlsplit, urlunsplit

DEFAULT_OAUTH_STORAGE = "/var/lib/arr-mcp/oauth"


class ConfigError(Exception):
    """Startup configuration is missing or unsafe to use."""


@dataclass(frozen=True)
class AppConfig:
    url: str
    api_key: str
    default_quality_profile: str | None = None
    default_root_folder: str | None = None

    def __repr__(self) -> str:
        return f"AppConfig(url={self.url!r}, api_key='[redacted]')"


@dataclass(frozen=True)
class Settings:
    sonarr: AppConfig | None
    radarr: AppConfig | None
    transport: str
    host: str
    port: int
    http_path: str
    auth_token: str | None
    timeout: float
    oauth_provider: str | None = None
    public_url: str | None = None
    github_client_id: str | None = None
    github_client_secret: str | None = None
    google_client_id: str | None = None
    google_client_secret: str | None = None
    github_allowlist: frozenset[str] = frozenset()
    google_allowlist: frozenset[str] = frozenset()
    oauth_storage: str = DEFAULT_OAUTH_STORAGE
    jwt_signing_key: str | None = None
    mdblist_api_key: str | None = None

    def secret_values(self) -> list[str]:
        secrets: list[str] = []
        if self.auth_token:
            secrets.append(self.auth_token)
        if self.github_client_secret:
            secrets.append(self.github_client_secret)
        if self.google_client_secret:
            secrets.append(self.google_client_secret)
        if self.jwt_signing_key:
            secrets.append(self.jwt_signing_key)
        if self.mdblist_api_key:
            secrets.append(self.mdblist_api_key)
        if self.sonarr is not None:
            secrets.append(self.sonarr.api_key)
        if self.radarr is not None:
            secrets.append(self.radarr.api_key)
        return secrets

    def listen_url(self) -> str:
        path = self.http_path if self.http_path != "/" else "/"
        if path == "/":
            return f"http://{self.host}:{self.port}/"
        return f"http://{self.host}:{self.port}{path}"

    def __repr__(self) -> str:
        apps: list[str] = []
        if self.sonarr is not None:
            apps.append("sonarr")
        if self.radarr is not None:
            apps.append("radarr")
        auth = "set" if self.auth_token else "unset"
        oauth = self.oauth_provider or "off"
        mdblist = "set" if self.mdblist_api_key else "unset"
        return (
            f"Settings(transport={self.transport!r}, host={self.host!r}, "
            f"port={self.port}, http_path={self.http_path!r}, "
            f"apps={','.join(apps) or 'none'}, auth={auth}, oauth={oauth}, "
            f"mdblist={mdblist})"
        )


def _env(name: str) -> str | None:
    value = os.environ.get(name)
    if value is None:
        return None
    value = value.strip()
    return value or None


def normalize_base_url(url: str, env_name: str) -> str:
    """Return the server origin, without /api/v3 and without embedded secrets."""
    raw = url.strip()
    if not raw:
        raise ConfigError(f"{env_name} is empty")
    parts = urlsplit(raw)
    if parts.username or parts.password:
        raise ConfigError(
            f"{env_name} must be a base URL. Put the API key in the matching *_API_KEY variable."
        )
    if parts.query or parts.fragment:
        raise ConfigError(f"{env_name} must be a base URL without a query string")
    if parts.scheme not in {"http", "https"} or not parts.hostname:
        raise ConfigError(f"{env_name} must be an absolute http or https URL")
    path = parts.path.rstrip("/")
    for suffix in ("/api/v3", "/api"):
        if path.endswith(suffix):
            path = path[: -len(suffix)].rstrip("/")
            break
    return urlunsplit((parts.scheme, parts.netloc, path, "", ""))


def normalize_http_path(path: str) -> str:
    """Accept `/` or a single absolute path such as `/custom`."""
    value = path.strip() or "/"
    if not value.startswith("/") or any(char in value for char in "?#"):
        raise ConfigError("MCP_HTTP_PATH must be an absolute path such as /")
    if len(value) > 1:
        value = "/" + value.strip("/")
    return value


def _load_app(prefix: str) -> AppConfig | None:
    url = _env(f"{prefix}_URL")
    api_key = _env(f"{prefix}_API_KEY")
    if url is None and api_key is None:
        return None
    if url is None:
        raise ConfigError(f"{prefix}_API_KEY is set but {prefix}_URL is missing")
    if api_key is None:
        raise ConfigError(f"{prefix}_URL is set but {prefix}_API_KEY is missing")
    return AppConfig(
        url=normalize_base_url(url, f"{prefix}_URL"),
        api_key=api_key,
        default_quality_profile=_env(f"{prefix}_DEFAULT_QUALITY_PROFILE"),
        default_root_folder=_env(f"{prefix}_DEFAULT_ROOT_FOLDER"),
    )


def _port(value: str) -> int:
    try:
        port = int(value)
    except ValueError:
        raise ConfigError("MCP_PORT must be an integer") from None
    if not 1 <= port <= 65535:
        raise ConfigError("MCP_PORT must be between 1 and 65535")
    return port


def _csv(name: str) -> frozenset[str]:
    raw = _env(name)
    if raw is None:
        return frozenset()
    return frozenset(part.strip() for part in raw.split(",") if part.strip())


def normalize_public_url(url: str) -> str:
    """Public origin used as the OAuth base URL. No userinfo, query, or path."""
    parts = urlsplit(url.strip())
    if parts.username or parts.password:
        raise ConfigError("MCP_PUBLIC_URL must not include a username or password")
    if parts.query or parts.fragment:
        raise ConfigError("MCP_PUBLIC_URL must not include a query string")
    if parts.scheme != "https" or not parts.hostname:
        raise ConfigError(
            "MCP_PUBLIC_URL must be an absolute https URL, for example https://mcp.example.com"
        )
    if parts.path not in {"", "/"}:
        raise ConfigError(
            "MCP_PUBLIC_URL is the site origin. The MCP endpoint is MCP_HTTP_PATH, "
            "and the OAuth callback is /auth/callback on that origin."
        )
    return urlunsplit((parts.scheme, parts.netloc, "", "", ""))


def _require(value: str | None, name: str, provider: str) -> str:
    if not value:
        raise ConfigError(f"{name} is required when MCP_OAUTH_PROVIDER is {provider}")
    return value


def _validate_oauth(
    *,
    provider: str | None,
    public_url: str | None,
    github_client_id: str | None,
    github_client_secret: str | None,
    google_client_id: str | None,
    google_client_secret: str | None,
    github_allowlist: frozenset[str],
    google_allowlist: frozenset[str],
    oauth_storage: str,
    jwt_signing_key: str | None,
) -> None:
    """Fail closed. A named provider with a hole in its config does not start."""
    if provider is None:
        return
    if provider not in {"github", "google"}:
        raise ConfigError("MCP_OAUTH_PROVIDER must be github or google")
    if public_url is None:
        raise ConfigError(
            "MCP_PUBLIC_URL is required when MCP_OAUTH_PROVIDER is set. "
            "Example: https://mcp.example.com"
        )
    if not oauth_storage.startswith("/"):
        raise ConfigError("MCP_OAUTH_STORAGE must be an absolute path")
    if jwt_signing_key is None:
        raise ConfigError(
            "MCP_JWT_SIGNING_KEY is required when MCP_OAUTH_PROVIDER is set. "
            "It encrypts the OAuth store and signs the tokens this server issues."
        )
    if len(jwt_signing_key) < 16:
        raise ConfigError("MCP_JWT_SIGNING_KEY must be at least 16 characters")
    if provider == "github":
        _require(github_client_id, "MCP_GITHUB_CLIENT_ID", provider)
        _require(github_client_secret, "MCP_GITHUB_CLIENT_SECRET", provider)
        if not github_allowlist:
            raise ConfigError(
                "MCP_GITHUB_ALLOWLIST is empty. OAuth refuses to start until at least "
                "one GitHub username is listed."
            )
        return
    _require(google_client_id, "MCP_GOOGLE_CLIENT_ID", provider)
    _require(google_client_secret, "MCP_GOOGLE_CLIENT_SECRET", provider)
    if not google_allowlist:
        raise ConfigError(
            "MCP_GOOGLE_ALLOWLIST is empty. OAuth refuses to start until at least "
            "one Google email address is listed."
        )


def _timeout(value: str) -> float:
    try:
        timeout = float(value)
    except ValueError:
        raise ConfigError("ARR_HTTP_TIMEOUT must be a number of seconds") from None
    if timeout <= 0:
        raise ConfigError("ARR_HTTP_TIMEOUT must be greater than 0")
    return timeout


def load_settings(
    *,
    transport: str | None = None,
    host: str | None = None,
    port: int | None = None,
    http_path: str | None = None,
) -> Settings:
    """Load settings. Explicit arguments win over environment variables."""
    chosen = (transport or _env("MCP_TRANSPORT") or "stdio").lower()
    if chosen not in {"stdio", "http"}:
        raise ConfigError("Transport must be stdio or http (MCP_TRANSPORT or --transport)")

    sonarr = _load_app("SONARR")
    radarr = _load_app("RADARR")
    if sonarr is None and radarr is None:
        raise ConfigError(
            "Configure Sonarr, Radarr, or both. Set SONARR_URL and SONARR_API_KEY, "
            "and/or RADARR_URL and RADARR_API_KEY."
        )

    provider_raw = _env("MCP_OAUTH_PROVIDER")
    provider = provider_raw.lower() if provider_raw else None
    public_raw = _env("MCP_PUBLIC_URL")
    public_url = normalize_public_url(public_raw) if public_raw else None
    github_allowlist = _csv("MCP_GITHUB_ALLOWLIST")
    google_allowlist = _csv("MCP_GOOGLE_ALLOWLIST")
    oauth_storage = _env("MCP_OAUTH_STORAGE") or DEFAULT_OAUTH_STORAGE
    jwt_signing_key = _env("MCP_JWT_SIGNING_KEY")
    github_client_id = _env("MCP_GITHUB_CLIENT_ID")
    github_client_secret = _env("MCP_GITHUB_CLIENT_SECRET")
    google_client_id = _env("MCP_GOOGLE_CLIENT_ID")
    google_client_secret = _env("MCP_GOOGLE_CLIENT_SECRET")
    _validate_oauth(
        provider=provider,
        public_url=public_url,
        github_client_id=github_client_id,
        github_client_secret=github_client_secret,
        google_client_id=google_client_id,
        google_client_secret=google_client_secret,
        github_allowlist=github_allowlist,
        google_allowlist=google_allowlist,
        oauth_storage=oauth_storage,
        jwt_signing_key=jwt_signing_key,
    )

    token = _env("MCP_AUTH_TOKEN")
    if chosen == "http" and not token:
        raise ConfigError(
            "Refusing to start HTTP transport without MCP_AUTH_TOKEN. "
            "Set a long random bearer token; the server will not listen without one."
        )

    resolved_host = (host if host is not None else _env("MCP_HOST")) or "0.0.0.0"
    if not resolved_host.strip():
        raise ConfigError("MCP_HOST is empty")

    resolved_port = port if port is not None else _port(_env("MCP_PORT") or "8000")
    if port is not None and not 1 <= port <= 65535:
        raise ConfigError("MCP_PORT must be between 1 and 65535")

    resolved_path = normalize_http_path(
        http_path if http_path is not None else (_env("MCP_HTTP_PATH") or "/")
    )

    return Settings(
        sonarr=sonarr,
        radarr=radarr,
        transport=chosen,
        host=resolved_host.strip(),
        port=resolved_port,
        http_path=resolved_path,
        auth_token=token,
        timeout=_timeout(_env("ARR_HTTP_TIMEOUT") or "30"),
        oauth_provider=provider,
        public_url=public_url,
        github_client_id=github_client_id,
        github_client_secret=github_client_secret,
        google_client_id=google_client_id,
        google_client_secret=google_client_secret,
        github_allowlist=github_allowlist,
        google_allowlist=google_allowlist,
        oauth_storage=oauth_storage,
        jwt_signing_key=jwt_signing_key,
        mdblist_api_key=_env("MDBLIST_API_KEY"),
    )
