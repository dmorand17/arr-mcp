import logging
from unittest.mock import patch

from fastmcp.server.auth import AccessToken
from fastmcp.server.auth.providers.github import GitHubProvider
from fastmcp.server.auth.providers.google import GoogleProvider

from arr_mcp.auth import EnvBearerAuth, allow_github_login, allow_google_email, build_auth
from arr_mcp.auth.bearer import EnvBearerAuth as Bearer
from arr_mcp.auth.identity import log_write
from arr_mcp.auth.oauth import install_token_gate
from arr_mcp.logging import SecretRedactionFilter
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
    assert accepted.token != TOKEN
    assert await auth.verify_token("not-a-jwt") is None


async def test_allowlist_rejects_a_signed_in_user_the_token_still_works():
    fake = _FakeProvider(
        lambda token: (
            {"login": token, "email": f"{token}@example.com"} if token != "missing" else None
        )
    )
    install_token_gate(fake, Bearer(TOKEN), allow_github_login, {"ada"}, "github")
    owner = await fake.verify_token(TOKEN)
    assert owner is not None and owner.subject == "owner"
    ada = await fake.load_access_token("Ada")
    assert ada is not None and ada.claims["login"] == "Ada"
    assert await fake.load_access_token("Mallory") is None
    assert await fake.load_access_token("missing") is None

    google = _FakeProvider(
        lambda token: {"email": "ada@example.com", "email_verified": token == "ok"}
    )
    install_token_gate(google, Bearer(TOKEN), allow_google_email, {"ada@example.com"}, "google")
    assert await google.load_access_token("ok") is not None
    assert await google.load_access_token("unverified") is None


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
