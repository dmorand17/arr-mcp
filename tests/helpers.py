"""Shared fixtures for the mocked *arr API tests."""

from __future__ import annotations

import json
from typing import Any

from fastmcp import Client

from servarr_mcp.config import AppConfig, Settings
from servarr_mcp.server import build_server

SONARR_URL = "http://sonarr.test"
RADARR_URL = "http://radarr.test"
SONARR_KEY = "sonarr-test-api-key"
RADARR_KEY = "radarr-test-api-key"
TOKEN = "mcp-test-token-0123456789abcdef"


def make_settings(**overrides: Any) -> Settings:
    values: dict[str, Any] = {
        "sonarr": AppConfig(SONARR_URL, SONARR_KEY),
        "radarr": AppConfig(RADARR_URL, RADARR_KEY),
        "transport": "stdio",
        "host": "0.0.0.0",
        "port": 8000,
        "http_path": "/",
        "auth_token": None,
        "timeout": 5.0,
    }
    values.update(overrides)
    return Settings(**values)


def server_for(**overrides: Any):
    return build_server(make_settings(**overrides))


async def tool_data(client: Client, name: str, arguments: dict[str, Any] | None = None) -> Any:
    result = await client.call_tool(name, arguments or {})
    if result.is_error:
        text = ""
        if result.content:
            text = getattr(result.content[0], "text", "") or ""
        raise AssertionError(text or f"{name} returned an error")
    data = result.data
    if isinstance(data, dict):
        return data
    if isinstance(result.structured_content, dict):
        body = result.structured_content
        if set(body) == {"result"}:
            return body["result"]
        return body
    if result.content:
        return json.loads(result.content[0].text)
    raise AssertionError(f"{name} returned no data")
