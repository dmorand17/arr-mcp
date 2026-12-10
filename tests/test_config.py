from arr_mcp.auth import EnvBearerAuth, build_auth
from arr_mcp.config import ConfigError, load_settings, normalize_base_url, normalize_http_path
from tests.helpers import SONARR_KEY, TOKEN


def _base(monkeypatch) -> None:
    for name in (
        "MCP_TRANSPORT",
        "MCP_HOST",
        "MCP_PORT",
        "MCP_HTTP_PATH",
        "MCP_AUTH_TOKEN",
        "SONARR_URL",
        "SONARR_API_KEY",
        "RADARR_URL",
        "RADARR_API_KEY",
        "ARR_HTTP_TIMEOUT",
        "MCP_OAUTH_PROVIDER",
        "MCP_PUBLIC_URL",
        "MCP_JWT_SIGNING_KEY",
        "MCP_OAUTH_STORAGE",
        "MCP_GITHUB_CLIENT_ID",
        "MCP_GITHUB_CLIENT_SECRET",
        "MCP_GITHUB_ALLOWLIST",
        "MCP_GOOGLE_CLIENT_ID",
        "MCP_GOOGLE_CLIENT_SECRET",
        "MCP_GOOGLE_ALLOWLIST",
    ):
        monkeypatch.delenv(name, raising=False)


def test_stdio_defaults_and_http_path(monkeypatch):
    _base(monkeypatch)
    monkeypatch.setenv("SONARR_URL", "http://sonarr.test/api/v3/")
    monkeypatch.setenv("SONARR_API_KEY", SONARR_KEY)
    settings = load_settings()
    assert settings.transport == "stdio"
    assert settings.host == "0.0.0.0"
    assert settings.port == 8000
    assert settings.http_path == "/"
    assert settings.auth_token is None
    assert settings.sonarr is not None
    assert settings.sonarr.url == "http://sonarr.test"
    assert settings.radarr is None
    assert SONARR_KEY not in repr(settings)


def test_http_requires_token_and_cli_overrides_env(monkeypatch):
    _base(monkeypatch)
    monkeypatch.setenv("MCP_TRANSPORT", "stdio")
    monkeypatch.setenv("SONARR_URL", "http://sonarr.test")
    monkeypatch.setenv("SONARR_API_KEY", SONARR_KEY)
    monkeypatch.setenv("MCP_AUTH_TOKEN", TOKEN)
    monkeypatch.setenv("MCP_HTTP_PATH", "/custom")
    settings = load_settings(transport="http", host="0.0.0.0", port=9000)
    assert settings.transport == "http"
    assert settings.host == "0.0.0.0"
    assert settings.port == 9000
    assert settings.http_path == "/custom"
    assert settings.listen_url() == "http://0.0.0.0:9000/custom"
    assert TOKEN not in repr(settings)


def test_http_without_token_is_refused(monkeypatch):
    _base(monkeypatch)
    monkeypatch.setenv("MCP_TRANSPORT", "http")
    monkeypatch.setenv("RADARR_URL", "http://radarr.test")
    monkeypatch.setenv("RADARR_API_KEY", "radarr-test-api-key")
    try:
        load_settings()
    except ConfigError as exc:
        message = str(exc)
    else:
        raise AssertionError("HTTP mode started without a token")
    assert "MCP_AUTH_TOKEN" in message
    assert "radarr-test-api-key" not in message


def test_partial_app_config_names_the_missing_variable(monkeypatch):
    _base(monkeypatch)
    monkeypatch.setenv("SONARR_URL", "http://sonarr.test")
    try:
        load_settings()
    except ConfigError as exc:
        message = str(exc)
    else:
        raise AssertionError("partial Sonarr config was accepted")
    assert "SONARR_API_KEY" in message


def test_neither_app_is_rejected(monkeypatch):
    _base(monkeypatch)
    try:
        load_settings()
    except ConfigError as exc:
        assert "SONARR_URL" in str(exc)
    else:
        raise AssertionError("empty config was accepted")


def test_url_secrets_are_not_echoed():
    try:
        normalize_base_url("http://alice:supersecret@sonarr:8989", "SONARR_URL")
    except ConfigError as exc:
        message = str(exc)
    else:
        raise AssertionError("userinfo URL was accepted")
    assert "supersecret" not in message
    assert "alice" not in message

    try:
        normalize_base_url("http://sonarr:8989?apikey=supersecret", "SONARR_URL")
    except ConfigError as exc:
        message = str(exc)
    else:
        raise AssertionError("query URL was accepted")
    assert "supersecret" not in message


def test_url_prefix_is_preserved():
    assert (
        normalize_base_url("http://sonarr:8989/sonarr/api/v3", "SONARR_URL")
        == "http://sonarr:8989/sonarr"
    )
    assert normalize_http_path("/") == "/"
    assert normalize_http_path("/custom/") == "/custom"


def _oauth_env(monkeypatch, provider: str) -> None:
    _base(monkeypatch)
    monkeypatch.setenv("SONARR_URL", "http://sonarr.test")
    monkeypatch.setenv("SONARR_API_KEY", SONARR_KEY)
    monkeypatch.setenv("MCP_TRANSPORT", "http")
    monkeypatch.setenv("MCP_AUTH_TOKEN", TOKEN)
    monkeypatch.setenv("MCP_OAUTH_PROVIDER", provider)
    monkeypatch.setenv("MCP_PUBLIC_URL", "https://mcp.example.com")
    monkeypatch.setenv("MCP_JWT_SIGNING_KEY", "jwt-signing-key-0123456789")
    monkeypatch.setenv("MCP_OAUTH_STORAGE", "/var/lib/arr-mcp/oauth")


def test_oauth_allowlist_must_be_non_empty(monkeypatch):
    _oauth_env(monkeypatch, "github")
    monkeypatch.setenv("MCP_GITHUB_CLIENT_ID", "client-id")
    monkeypatch.setenv("MCP_GITHUB_CLIENT_SECRET", "super-secret-client")
    try:
        load_settings()
    except ConfigError as exc:
        message = str(exc)
    else:
        raise AssertionError("empty GitHub allowlist was accepted")
    assert "MCP_GITHUB_ALLOWLIST" in message
    assert "super-secret-client" not in message

    _oauth_env(monkeypatch, "google")
    monkeypatch.setenv("MCP_GOOGLE_CLIENT_ID", "client-id")
    monkeypatch.setenv("MCP_GOOGLE_CLIENT_SECRET", "super-secret-client")
    try:
        load_settings()
    except ConfigError as exc:
        message = str(exc)
    else:
        raise AssertionError("empty Google allowlist was accepted")
    assert "MCP_GOOGLE_ALLOWLIST" in message
    assert "super-secret-client" not in message


def test_oauth_settings_parse_one_provider(monkeypatch):
    _oauth_env(monkeypatch, "GitHub")
    monkeypatch.setenv("MCP_GITHUB_CLIENT_ID", "client-id")
    monkeypatch.setenv("MCP_GITHUB_CLIENT_SECRET", "super-secret-client")
    monkeypatch.setenv("MCP_GITHUB_ALLOWLIST", " Ada , ada ,")
    settings = load_settings(transport="stdio")
    assert settings.oauth_provider == "github"
    assert settings.public_url == "https://mcp.example.com"
    assert settings.github_allowlist == frozenset({"Ada", "ada"})
    assert settings.google_allowlist == frozenset()
    assert "super-secret-client" not in repr(settings)
    assert settings.secret_values().count("super-secret-client") == 1


def test_empty_oauth_provider_leaves_oauth_off(monkeypatch):
    _base(monkeypatch)
    monkeypatch.setenv("MCP_TRANSPORT", "http")
    monkeypatch.setenv("MCP_AUTH_TOKEN", TOKEN)
    monkeypatch.setenv("SONARR_URL", "http://sonarr.test")
    monkeypatch.setenv("SONARR_API_KEY", SONARR_KEY)
    for name in (
        "MCP_OAUTH_PROVIDER",
        "MCP_PUBLIC_URL",
        "MCP_JWT_SIGNING_KEY",
        "MCP_GITHUB_CLIENT_ID",
        "MCP_GITHUB_CLIENT_SECRET",
        "MCP_GITHUB_ALLOWLIST",
        "MCP_GOOGLE_CLIENT_ID",
        "MCP_GOOGLE_CLIENT_SECRET",
        "MCP_GOOGLE_ALLOWLIST",
    ):
        monkeypatch.setenv(name, "  ")
    settings = load_settings()
    assert settings.oauth_provider is None
    assert settings.public_url is None
    assert settings.jwt_signing_key is None
    assert isinstance(build_auth(settings), EnvBearerAuth)

    monkeypatch.setenv("MCP_OAUTH_PROVIDER", "")
    assert load_settings().oauth_provider is None


def test_bad_http_path():
    try:
        normalize_http_path("mcp")
    except ConfigError as exc:
        assert "MCP_HTTP_PATH" in str(exc)
    else:
        raise AssertionError("relative path was accepted")
