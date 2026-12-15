"""Every tool call leaves one log line with its name, arguments, time and outcome."""

from __future__ import annotations

import base64
import logging

import httpx
import respx
from fastmcp import Client

from arr_mcp.tool_log import format_arguments
from tests.helpers import SONARR_KEY, SONARR_URL, server_for

SONARR = f"{SONARR_URL}/api/v3"


def _capture(caplog):
    tools = logging.getLogger("arr_mcp.tools")
    tools.addHandler(caplog.handler)
    tools.setLevel(logging.INFO)
    return tools


async def test_tool_calls_are_logged_with_arguments_time_and_outcome(caplog):
    tools = _capture(caplog)
    try:
        with respx.mock() as router:
            router.get(f"{SONARR}/series/lookup").mock(
                return_value=httpx.Response(200, json=[{"title": "The Wire", "tvdbId": 79126}])
            )
            router.get(f"{SONARR}/episodefile/99").mock(return_value=httpx.Response(404))
            async with Client(server_for(radarr=None)) as client:
                await client.call_tool("sonarr_lookup_series", {"term": "the wire", "limit": 3})
                failed = await client.call_tool(
                    "sonarr_delete_episode_file", {"episode_file_id": 99}, raise_on_error=False
                )
    finally:
        tools.removeHandler(caplog.handler)
    assert failed.is_error
    # The same record can reach caplog twice: through this handler and through root.
    lines = list({id(r): r for r in caplog.records if r.name == "arr_mcp.tools"}.values())
    ok, error = lines
    assert ok.levelno == logging.INFO
    assert ok.getMessage().startswith(
        'tool sonarr_lookup_series args={"limit":3,"term":"the wire"} ok '
    )
    assert ok.getMessage().endswith("identity=local")
    assert error.levelno == logging.WARNING
    assert error.getMessage().startswith(
        'tool sonarr_delete_episode_file args={"episode_file_id":99} error=ToolError: '
    )
    assert SONARR_KEY not in caplog.text


def test_long_arguments_are_cut_to_one_line():
    text = format_arguments({"term": "x" * 1000})
    assert len(text) == 300
    assert text.endswith("...")
    assert format_arguments(None) == "{}"
    assert format_arguments({"query": "two\nlines"}) == '{"query":"two\\nlines"}'


async def test_only_tools_that_change_the_server_get_a_write_line(caplog):
    caplog.set_level(logging.INFO)
    with respx.mock() as router:
        router.get(f"{SONARR}/series/lookup").mock(return_value=httpx.Response(200, json=[]))
        router.get(f"{SONARR}/episodefile/99").mock(return_value=httpx.Response(404))
        async with Client(server_for(radarr=None)) as client:
            await client.call_tool("sonarr_lookup_series", {"term": "the wire"})
            assert "write " not in caplog.text
            await client.call_tool(
                "sonarr_delete_episode_file", {"episode_file_id": 99}, raise_on_error=False
            )
    assert "write sonarr_delete_episode_file identity=local" in caplog.text


async def test_every_description_prefix_matches_its_annotation():
    async with Client(server_for()) as client:
        tools = await client.list_tools()
    assert tools
    for tool in tools:
        prefix = "Read-only" if tool.annotations.read_only_hint else "WRITE"
        assert (tool.description or "").startswith(prefix), tool.name


async def test_server_declares_its_icon():
    async with Client(server_for()) as client:
        icons = client.server_info.icons
    assert icons and icons[0].mime_type == "image/png"
    header, _, data = icons[0].src.partition(",")
    assert header == "data:image/png;base64"
    assert base64.b64decode(data).startswith(b"\x89PNG")
