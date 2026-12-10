import logging

from arr_mcp.auth import EnvBearerAuth, allow_github_login, allow_google_email, build_auth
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
