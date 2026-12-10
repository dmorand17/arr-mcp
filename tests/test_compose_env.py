"""Keep .env.example and docker-compose.yml on the same variable set."""

from __future__ import annotations

import re
from pathlib import Path

from arr_mcp.config import DEFAULT_OAUTH_STORAGE

ROOT = Path(__file__).resolve().parents[1]

ASSIGNMENT = re.compile(r"^([A-Z][A-Z0-9_]*)=")
COMPOSE_VAR = re.compile(r"\$\{([A-Z][A-Z0-9_]*)(?::[?-][^}]*)?\}")


def _example_names() -> list[str]:
    names: list[str] = []
    previous = ""
    for line in (ROOT / ".env.example").read_text().splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            previous = stripped
            continue
        match = ASSIGNMENT.match(stripped)
        assert match, f"unparsed .env.example line: {line}"
        assert previous.startswith("#"), f"{match.group(1)} has no comment"
        names.append(match.group(1))
        previous = stripped
    assert len(names) == len(set(names))
    return names


def test_env_example_and_compose_list_the_same_variables():
    example = _example_names()
    compose = (ROOT / "docker-compose.yml").read_text()
    referenced = COMPOSE_VAR.findall(compose)
    assert set(example) == set(referenced)
    assert "${MCP_AUTH_TOKEN:?MCP_AUTH_TOKEN is required}" in compose
    assert "${SONARR_API_KEY:?SONARR_API_KEY is required}" in compose
    assert "${RADARR_API_KEY:?RADARR_API_KEY is required}" in compose
    assert "${SONARR_URL:-http://sonarr:8989}" in compose
    assert "${RADARR_URL:-http://radarr:7878}" in compose
    assert "${MCP_HOST:-0.0.0.0}" in compose
    assert "${MCP_HTTP_PATH:-/}" in compose
    assert "${MCP_OAUTH_PROVIDER:-}" in compose
    assert f"${{MCP_OAUTH_STORAGE:-{DEFAULT_OAUTH_STORAGE}}}" in compose
    assert "image: ghcr.io/dmorand17/arr-mcp:latest" in compose
    assert "arr-mcp-oauth:/var/lib/arr-mcp/oauth" in compose
    assert "https://mcp.example.com" in compose
    assert "\nnetworks:" not in compose
