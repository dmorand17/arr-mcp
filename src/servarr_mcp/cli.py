"""Command line entry. Transport is stdio unless --transport or MCP_TRANSPORT says http."""

from __future__ import annotations

import argparse
import logging
import sys

from servarr_mcp.config import ConfigError, Settings, load_settings
from servarr_mcp.logging import configure_logging
from servarr_mcp.server import build_server

logger = logging.getLogger("servarr_mcp")


def log_startup(settings: Settings) -> None:
    apps: list[str] = []
    if settings.sonarr is not None:
        apps.append(f"sonarr={settings.sonarr.url}")
    if settings.radarr is not None:
        apps.append(f"radarr={settings.radarr.url}")
    logger.info("servarr-mcp transport=%s %s", settings.transport, " ".join(apps))
    if settings.transport != "http":
        return
    logger.info("servarr-mcp http listening on %s auth=bearer", settings.listen_url())
    if settings.auth_token is not None and len(settings.auth_token) < 16:
        logger.warning("MCP_AUTH_TOKEN is shorter than 16 characters. Use a long random token.")


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(
        prog="servarr-mcp",
        description="MCP server for a personal Sonarr and Radarr library",
    )
    parser.add_argument("--transport", choices=("stdio", "http"), default=None)
    parser.add_argument("--host", default=None, help="HTTP bind address. Default 0.0.0.0")
    parser.add_argument("--port", type=int, default=None, help="HTTP port. Default 8000")
    parser.add_argument(
        "--http-path",
        default=None,
        help="Streamable HTTP path. Default / (MCP_HTTP_PATH). The public URL has no extra path.",
    )
    args = parser.parse_args(argv)
    try:
        settings = load_settings(
            transport=args.transport,
            host=args.host,
            port=args.port,
            http_path=args.http_path,
        )
        configure_logging(settings.secret_values())
        server = build_server(settings)
    except ConfigError as exc:
        print(f"servarr-mcp: {exc}", file=sys.stderr)
        raise SystemExit(2) from None

    log_startup(settings)
    if settings.transport == "http":
        server.run(
            transport="http",
            host=settings.host,
            port=settings.port,
            path=settings.http_path,
            show_banner=False,
            stateless_http=True,
            json_response=True,
            log_level="info",
        )
        return
    server.run(transport="stdio", show_banner=False)
