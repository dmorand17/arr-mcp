from pathlib import Path

from fastmcp import Client

from tests.helpers import server_for

ROOT = Path(__file__).resolve().parents[1]


async def test_readme_documents_every_tool_and_the_public_url():
    async with Client(server_for()) as client:
        names = [tool.name for tool in await client.list_tools()]
    readme = (ROOT / "README.md").read_text()
    compose = (ROOT / "docker-compose.yml").read_text()
    for name in names:
        assert name in readme
    assert "https://mcp.example.com" in readme
    assert "mcp.example.com/mcp" not in readme
    assert "Authorization: Bearer" in readme
    assert "CF-Access-Client-Id" in readme
    assert "CF-Access-Client-Secret" in readme
    assert "claude_desktop_config.json" in readme
    assert "MCP_AUTH_TOKEN" in readme
    assert "MCP_HTTP_PATH" in readme
    assert "0.0.0.0" in readme
    assert "X-Api-Key" in readme
    assert "hostname: mcp.example.com" in readme
    assert "service: http://arr-mcp:8000" in readme
    assert "GitHubProvider" in readme
    assert "GoogleProvider" in readme
    assert "claude.ai" in readme
    assert "persistent volume" in readme
    assert "allowlist" in readme
    assert "## Roadmap" in readme
    for name in ("docs/oauth-github.md", "docs/oauth-google.md"):
        guide = (ROOT / name).read_text()
        assert "https://mcp.example.com/auth/callback" in guide
        assert "MCP_AUTH_TOKEN" in guide
        assert "dougie" not in guide.casefold()
        assert "allowlist" in guide.casefold()
    assert "${SONARR_URL:-http://sonarr:8989}" in compose
    assert "${RADARR_URL:-http://radarr:7878}" in compose
    assert "${MCP_HOST:-0.0.0.0}" in compose
    assert "${MCP_HTTP_PATH:-/}" in compose
