"""CLI behavior through Typer's CliRunner. These tests never bind a port."""

import re

from typer.testing import CliRunner

from arr_mcp import __version__
from arr_mcp.cli import app

runner = CliRunner()

SONARR_URL = "http://sonarr.test"
SONARR_KEY = "sonarr-test-api-key"
TOKEN = "mcp-test-token-0123456789abcdef"


def _env(**extra: str | None) -> dict[str, str | None]:
    base: dict[str, str | None] = {
        "MCP_TRANSPORT": None,
        "MCP_HOST": None,
        "MCP_PORT": None,
        "MCP_HTTP_PATH": None,
        "MCP_AUTH_TOKEN": None,
        "SONARR_URL": None,
        "SONARR_API_KEY": None,
        "RADARR_URL": None,
        "RADARR_API_KEY": None,
        "ARR_HTTP_TIMEOUT": None,
    }
    base.update(extra)
    return base


class _Server:
    def __init__(self) -> None:
        self.calls: list[dict] = []

    def run(self, **kwargs) -> None:
        self.calls.append(kwargs)


def _patch_server(monkeypatch):
    server = _Server()
    seen: dict = {}

    def build(settings):
        seen["settings"] = settings
        return server

    monkeypatch.setattr("arr_mcp.cli.build_server", build)
    return server, seen


def test_version_exits_without_configuration():
    result = runner.invoke(app, ["--version"], env=_env())
    assert result.exit_code == 0
    assert __version__ in result.stdout
    assert "arr-mcp" in result.stdout


def test_help_lists_the_transport_options():
    result = runner.invoke(
        app,
        ["--help"],
        env=_env(COLUMNS="120", TERM="dumb", NO_COLOR="1"),
    )
    assert result.exit_code == 0
    text = re.sub(r"\x1b\[[0-9;]*m", "", result.stdout)
    for flag in ("--transport", "--host", "--port", "--http-path", "--version"):
        assert flag in text, text
    assert "MCP_TRANSPORT" in text
    assert "MCP_HTTP_PATH" in text


def test_http_without_token_exits_nonzero():
    result = runner.invoke(
        app,
        ["--transport", "http", "--host", "0.0.0.0", "--port", "8000"],
        env=_env(SONARR_URL=SONARR_URL, SONARR_API_KEY=SONARR_KEY),
    )
    assert result.exit_code == 2
    text = result.stderr + result.stdout
    assert "MCP_AUTH_TOKEN" in text
    assert SONARR_KEY not in text


def test_stdio_is_the_default_and_does_not_need_a_token(monkeypatch):
    server, seen = _patch_server(monkeypatch)
    result = runner.invoke(
        app,
        [],
        env=_env(SONARR_URL=SONARR_URL, SONARR_API_KEY=SONARR_KEY),
    )
    assert result.exit_code == 0
    assert seen["settings"].transport == "stdio"
    assert server.calls == [{"transport": "stdio", "show_banner": False}]


def test_flags_override_environment(monkeypatch):
    _server, seen = _patch_server(monkeypatch)
    result = runner.invoke(
        app,
        ["--transport", "stdio", "--host", "127.0.0.1", "--port", "9000", "--http-path", "/custom"],
        env=_env(
            MCP_TRANSPORT="http",
            MCP_HOST="10.1.2.3",
            MCP_PORT="1111",
            MCP_HTTP_PATH="/from-env",
            MCP_AUTH_TOKEN=TOKEN,
            SONARR_URL=SONARR_URL,
            SONARR_API_KEY=SONARR_KEY,
        ),
    )
    assert result.exit_code == 0
    settings = seen["settings"]
    assert settings.transport == "stdio"
    assert settings.host == "127.0.0.1"
    assert settings.port == 9000
    assert settings.http_path == "/custom"


def test_environment_supplies_http_settings(monkeypatch):
    server, seen = _patch_server(monkeypatch)
    result = runner.invoke(
        app,
        [],
        env=_env(
            MCP_TRANSPORT="http",
            MCP_HOST="0.0.0.0",
            MCP_PORT="8123",
            MCP_HTTP_PATH="/custom",
            MCP_AUTH_TOKEN=TOKEN,
            SONARR_URL=SONARR_URL,
            SONARR_API_KEY=SONARR_KEY,
        ),
    )
    assert result.exit_code == 0, result.output
    settings = seen["settings"]
    assert settings.transport == "http"
    assert settings.host == "0.0.0.0"
    assert settings.port == 8123
    assert settings.http_path == "/custom"
    assert server.calls[0]["transport"] == "http"
    assert server.calls[0]["host"] == "0.0.0.0"
    assert server.calls[0]["port"] == 8123
    assert server.calls[0]["path"] == "/custom"
    assert server.calls[0]["show_banner"] is False


def test_transport_enum_accepts_uppercase(monkeypatch):
    _server, seen = _patch_server(monkeypatch)
    result = runner.invoke(
        app,
        ["--transport", "HTTP"],
        env=_env(
            MCP_AUTH_TOKEN=TOKEN,
            SONARR_URL=SONARR_URL,
            SONARR_API_KEY=SONARR_KEY,
        ),
    )
    assert result.exit_code == 0, result.output
    assert seen["settings"].transport == "http"
