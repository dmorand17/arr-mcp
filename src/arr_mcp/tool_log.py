"""Log every tool call: name, arguments, time taken and whether it worked."""

from __future__ import annotations

import json
import logging
import time
from typing import Any

from fastmcp.server.middleware import Middleware

from arr_mcp.auth.identity import caller, log_write

logger = logging.getLogger("arr_mcp.tools")

_ARGS_LIMIT = 300
_ERROR_LIMIT = 200


def _short(text: str, limit: int) -> str:
    text = " ".join(text.split())
    return text if len(text) <= limit else text[: limit - 3] + "..."


def format_arguments(arguments: dict[str, Any] | None) -> str:
    """Arguments as compact JSON on one line, cut to a readable length."""
    if not arguments:
        return "{}"
    try:
        text = json.dumps(arguments, sort_keys=True, default=str, separators=(",", ":"))
    except TypeError, ValueError:
        text = repr(arguments)
    return _short(text, _ARGS_LIMIT)


def _identity() -> str:
    try:
        return caller()
    except Exception:
        return "unknown"


async def _changes_server(context: Any, name: str) -> bool:
    """True when the tool is annotated as not read-only."""
    try:
        tool = await context.fastmcp_context.fastmcp.get_tool(name)
    except Exception:
        return False
    return (
        tool is not None
        and tool.annotations is not None
        and tool.annotations.read_only_hint is False
    )


class ToolCallLog(Middleware):
    """One log line per tool call, at info, or at warning when the call fails.

    Tools that are not read-only also get a `write` line with the caller before they run.

    API keys and the bearer token never reach a tool's arguments, and the
    arr_mcp handler redacts them from every line anyway.
    """

    async def on_call_tool(self, context, call_next):
        name = getattr(context.message, "name", "?")
        args = format_arguments(getattr(context.message, "arguments", None))
        who = _identity()
        if await _changes_server(context, name):
            log_write(name)
        started = time.perf_counter()
        try:
            result = await call_next(context)
        except Exception as exc:
            elapsed = time.perf_counter() - started
            logger.warning(
                "tool %s args=%s error=%s: %s %.2fs identity=%s",
                name,
                args,
                type(exc).__name__,
                _short(str(exc), _ERROR_LIMIT),
                elapsed,
                who,
            )
            raise
        elapsed = time.perf_counter() - started
        logger.info("tool %s args=%s ok %.2fs identity=%s", name, args, elapsed, who)
        return result
