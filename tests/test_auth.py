import logging
from unittest.mock import patch

import httpx
from fastmcp.server.auth import AccessToken
from fastmcp.server.auth.providers.github import GitHubProvider
from fastmcp.server.auth.providers.google import GoogleProvider
from mcp.types import LATEST_PROTOCOL_VERSION

from arr_mcp.auth import EnvBearerAuth, allow_github_login, allow_google_email, build_auth
from arr_mcp.auth.bearer import EnvBearerAuth as Bearer
from arr_mcp.auth.identity import log_write
from arr_mcp.auth.oauth import GOOGLE_SCOPES, install_token_gate
from arr_mcp.logging import SecretRedactionFilter
from arr_mcp.server import build_server
from tests.helpers import TOKEN, make_settings


async def test_bearer_accepts_only_the_configured_token():
    auth = EnvBearerAuth(TOKEN)
    accepted = await auth.verify_token(TOKEN)
    assert accepted is not None
    assert accepted.token != TOKEN
    assert await auth.verify_token(TOKEN + "x") is None
    assert await auth.verify_token(TOKEN[:-1]) is None
    assert await auth.verify_token("") is None


def test_v1_http_auth_is_bearer_only_and_stdio_is_open():
    http_auth = build_auth(make_settings(transport="http", auth_token=TOKEN))
    assert isinstance(http_auth, EnvBearerAuth)
    assert http_auth.get_routes("/") == []
    assert build_auth(make_settings(transport="stdio", auth_token=TOKEN)) is None


def test_http_build_auth_refuses_a_missing_token():
    try:
        build_auth(make_settings(transport="http", auth_token=None))
    except Exception as exc:
        assert "MCP_AUTH_TOKEN" in str(exc)
    else:
        raise AssertionError("missing token was accepted")


def test_allowlists_are_case_insensitive_and_empty_rejects():
    assert allow_github_login({"login": "Your-Server"}, {"your-server"})
    assert not allow_github_login({"login": "someone-else"}, {"your-server"})
    assert not allow_github_login({"login": "your-server"}, set())
    assert allow_google_email({"email": "Doug@Example.com"}, {"doug@example.com"})
    assert not allow_google_email({"email": "doug@example.com"}, {"other@example.com"})
    assert not allow_google_email({}, {"doug@example.com"})


class _FakeProvider:
    def __init__(self, claims_for):
        self._claims_for = claims_for
        self.load_access_token = self._load
        self.verify_token = self._load

    async def _load(self, token: str) -> AccessToken | None:
        claims = self._claims_for(token)
        if claims is None:
            return None
        return AccessToken(
            token="upstream",
            client_id="upstream-client",
            scopes=["user"],
            subject="99",
            claims=claims,
        )


def _oauth_settings(tmp_path, **overrides):
    values = {
        "transport": "http",
        "auth_token": TOKEN,
        "public_url": "https://mcp.example.com",
        "oauth_storage": str(tmp_path),
        "jwt_signing_key": "jwt-signing-key-0123456789",
    }
    values.update(overrides)
    return make_settings(**values)


def test_stdio_ignores_oauth_even_when_it_is_configured(tmp_path):
    settings = _oauth_settings(
        tmp_path,
        transport="stdio",
        oauth_provider="github",
        github_client_id="client-id",
        github_client_secret="client-secret-value",
        github_allowlist=frozenset({"ada"}),
    )
    assert build_auth(settings) is None


def test_github_provider_keeps_the_static_token(tmp_path):
    settings = _oauth_settings(
        tmp_path,
        oauth_provider="github",
        github_client_id="client-id",
        github_client_secret="client-secret-value",
        github_allowlist=frozenset({"ada"}),
    )
    auth = build_auth(settings)
    assert isinstance(auth, GitHubProvider)
    assert auth.get_routes("/")
    assert (tmp_path / "oauth-proxy").is_dir()


async def test_static_token_is_accepted_before_the_oauth_exchange(tmp_path):
    settings = _oauth_settings(
        tmp_path,
        oauth_provider="google",
        google_client_id="client-id",
        google_client_secret="client-secret-value",
        google_allowlist=frozenset({"ada@example.com"}),
    )
    auth = build_auth(settings)
    assert isinstance(auth, GoogleProvider)
    accepted = await auth.load_access_token(TOKEN)
    assert accepted is not None
    assert accepted.subject == "owner"
    assert accepted.client_id == "owner"
    assert accepted.token != TOKEN
    assert "openid" in accepted.scopes
    assert "https://www.googleapis.com/auth/userinfo.email" in accepted.scopes
    assert "https://www.googleapis.com/auth/userinfo.profile" in accepted.scopes
    assert await auth.verify_token("not-a-jwt") is None


async def test_google_token_checks_are_cached(tmp_path):
    settings = _oauth_settings(
        tmp_path,
        oauth_provider="google",
        google_client_id="client-id",
        google_client_secret="client-secret-value",
        google_allowlist=frozenset({"ada@example.com"}),
    )
    auth = build_auth(settings)
    assert isinstance(auth, GoogleProvider)
    assert auth._token_validator._cache.enabled


async def test_static_bearer_carries_provider_scopes(tmp_path):
    """Static bearer must receive the provider's required_scopes so that
    RequireAuthMiddleware does not reject it with 403 insufficient_scope."""
    settings = _oauth_settings(
        tmp_path,
        oauth_provider="google",
        google_client_id="client-id",
        google_client_secret="client-secret-value",
        google_allowlist=frozenset({"ada@example.com"}),
    )
    auth = build_auth(settings)
    assert isinstance(auth, GoogleProvider)
    accepted = await auth.load_access_token(TOKEN)
    assert accepted is not None
    required = set(auth.required_scopes or [])
    assert required, "GoogleProvider should have required_scopes set"
    assert required.issubset(set(accepted.scopes)), (
        f"static bearer scopes {accepted.scopes!r} missing required {required!r}"
    )


async def test_allowlist_rejects_a_signed_in_user_the_token_still_works():
    fake = _FakeProvider(
        lambda token: (
            {"login": token, "email": f"{token}@example.com"} if token != "missing" else None
        )
    )
    install_token_gate(fake, Bearer(TOKEN), allow_github_login, {"ada"}, "github", ["user"])
    owner = await fake.verify_token(TOKEN)
    assert owner is not None and owner.subject == "owner"
    ada = await fake.load_access_token("Ada")
    assert ada is not None and ada.claims["login"] == "Ada"
    assert await fake.load_access_token("Mallory") is None
    assert await fake.load_access_token("missing") is None

    google = _FakeProvider(
        lambda token: {"email": "ada@example.com", "email_verified": token == "ok"}
    )
    install_token_gate(
        google,
        Bearer(TOKEN),
        allow_google_email,
        {"ada@example.com"},
        "google",
        ["openid"],
    )
    assert await google.load_access_token("ok") is not None
    assert await google.load_access_token("unverified") is None


def _initialize_body() -> dict[str, object]:
    return {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "initialize",
        "params": {
            "protocolVersion": LATEST_PROTOCOL_VERSION,
            "capabilities": {},
            "clientInfo": {"name": "arr-mcp-test", "version": "0"},
        },
    }


def _tools_list_body() -> dict[str, object]:
    return {"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}}


async def _asgi_post(app, token: str | None, body: dict[str, object]) -> httpx.Response:
    headers = {
        "Accept": "application/json, text/event-stream",
        "Content-Type": "application/json",
    }
    if token is not None:
        headers["Authorization"] = f"Bearer {token}"
    transport = httpx.ASGITransport(app=app)
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(transport=transport, base_url="http://127.0.0.1") as client:
            return await client.post("/", headers=headers, json=body)


async def test_static_bearer_satisfies_oauth_middleware(tmp_path):
    """Initialize and tools/list go through RequireAuthMiddleware, not a fake verifier."""
    cases = {
        "github": {
            "oauth_provider": "github",
            "github_client_id": "client-id",
            "github_client_secret": "client-secret-value",
            "github_allowlist": frozenset({"ada"}),
        },
        "google": {
            "oauth_provider": "google",
            "google_client_id": "client-id",
            "google_client_secret": "client-secret-value",
            "google_allowlist": frozenset({"ada@example.com"}),
        },
    }
    for name, overrides in cases.items():
        server = build_server(_oauth_settings(tmp_path / name, **overrides))
        owner = await server.auth.load_access_token(TOKEN)
        assert owner is not None and owner.subject == "owner" and owner.client_id == "owner"
        if name == "google":
            assert list(owner.scopes) == list(GOOGLE_SCOPES)
        else:
            assert "user" in owner.scopes
        app = server.http_app(path="/", json_response=True, stateless_http=True)
        missing = await _asgi_post(app, None, _initialize_body())
        wrong = await _asgi_post(app, "not-the-token", _initialize_body())
        accepted = await _asgi_post(app, TOKEN, _initialize_body())
        listed = await _asgi_post(app, TOKEN, _tools_list_body())

        assert missing.status_code == 401, name
        assert missing.headers["www-authenticate"].lower().startswith("bearer")
        assert wrong.status_code == 401, name
        assert "insufficient_scope" not in wrong.text
        assert accepted.status_code == 200, accepted.text
        assert "insufficient_scope" not in accepted.text
        assert listed.status_code == 200, listed.text
        assert "sonarr_status" in listed.text


def test_write_log_names_the_identity_and_not_a_secret(caplog):
    owner = AccessToken(token=TOKEN, client_id="owner", scopes=[], subject="owner")
    with (
        patch("arr_mcp.auth.identity.get_access_token", return_value=owner),
        caplog.at_level(logging.INFO, logger="arr_mcp.auth.identity"),
    ):
        log_write("sonarr_add_series")
    assert "write sonarr_add_series identity=owner via bearer" in caplog.text
    assert TOKEN not in caplog.text

    caplog.clear()
    signed_in = AccessToken(
        token="upstream-token",
        client_id="99",
        scopes=["user"],
        subject="99",
        claims={"login": "Ada"},
    )
    with (
        patch("arr_mcp.auth.identity.get_access_token", return_value=signed_in),
        caplog.at_level(logging.INFO, logger="arr_mcp.auth.identity"),
    ):
        log_write("radarr_search")
    assert "write radarr_search identity=Ada via oauth" in caplog.text
    assert "upstream-token" not in caplog.text


def test_log_filter_redacts_secrets():
    record = logging.LogRecord(
        name="test",
        level=logging.INFO,
        pathname=__file__,
        lineno=1,
        msg="using %s",
        args=(TOKEN,),
        exc_info=None,
    )
    assert SecretRedactionFilter([TOKEN]).filter(record) is True
    assert TOKEN not in record.getMessage()
    assert "[redacted]" in record.getMessage()
