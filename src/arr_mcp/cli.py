"""Command line entry. Transport is stdio unless --transport or MCP_TRANSPORT says http."""

from __future__ import annotations

import logging
from enum import StrEnum
from typing import Annotated

import typer

from arr_mcp import __version__
from arr_mcp.config import ConfigError, Settings, load_settings
from arr_mcp.logging import configure_logging, uvicorn_log_config
from arr_mcp.server import build_server

logger = logging.getLogger("arr_mcp")

app = typer.Typer(
    name="arr-mcp",
    help="MCP server for a personal Sonarr and Radarr library.",
    add_completion=False,
    no_args_is_help=False,
    pretty_exceptions_enable=False,
)


class Transport(StrEnum):
    """How this process speaks MCP."""

    stdio = "stdio"
    http = "http"


def _version(value: bool) -> None:
    if value:
        typer.echo(f"arr-mcp {__version__}")
        raise typer.Exit()


def log_startup(settings: Settings) -> None:
    apps: list[str] = []
    if settings.sonarr is not None:
        apps.append(f"sonarr={settings.sonarr.url}")
    if settings.radarr is not None:
        apps.append(f"radarr={settings.radarr.url}")
    logger.info("arr-mcp %s transport=%s %s", __version__, settings.transport, " ".join(apps))
    if settings.transport != "http":
        return
    logger.info("arr-mcp http listening on %s auth=bearer", settings.listen_url())
    if settings.auth_token is not None and len(settings.auth_token) < 16:
        logger.warning("MCP_AUTH_TOKEN is shorter than 16 characters. Use a long random token.")


@app.callback(invoke_without_command=True)
def cli(
    transport: Annotated[
        Transport,
        typer.Option(
            "--transport",
            help="stdio or http. Defaults to stdio.",
            envvar="MCP_TRANSPORT",
            case_sensitive=False,
        ),
    ] = Transport.stdio,
    host: Annotated[
        str,
        typer.Option("--host", help="HTTP bind address.", envvar="MCP_HOST", show_default=True),
    ] = "0.0.0.0",
    port: Annotated[
        int,
        typer.Option("--port", help="HTTP port.", envvar="MCP_PORT", show_default=True),
    ] = 8000,
    http_path: Annotated[
        str,
        typer.Option(
            "--http-path",
            help="Streamable HTTP path. The public URL has no extra path when this is /.",
            envvar="MCP_HTTP_PATH",
            show_default=True,
        ),
    ] = "/",
    version: Annotated[
        bool,
        typer.Option(
            "--version",
            help="Show the version and exit.",
            callback=_version,
            is_eager=True,
        ),
    ] = False,
) -> None:
    """Run the MCP server. HTTP mode reads MCP_AUTH_TOKEN from the environment."""
    del version
    try:
        settings = load_settings(
            transport=transport.value,
            host=host,
            port=port,
            http_path=http_path,
        )
        configure_logging(settings.secret_values())
        server = build_server(settings)
    except ConfigError as exc:
        typer.echo(f"arr-mcp: {exc}", err=True)
        raise typer.Exit(code=2) from None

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
            uvicorn_config={
                "log_config": uvicorn_log_config(settings.secret_values()),
                "access_log": True,
            },
        )
        return
    server.run(transport="stdio", show_banner=False)


def main(argv: list[str] | None = None) -> None:
    app(args=argv)
