"""Build the FastMCP server and register whichever apps are configured."""

from __future__ import annotations

from fastmcp import FastMCP

from servarr_mcp.auth import build_auth
from servarr_mcp.client import ArrClient
from servarr_mcp.config import ConfigError, Settings
from servarr_mcp.radarr import register_radarr
from servarr_mcp.sonarr import register_sonarr

INSTRUCTIONS = (
    "Tools for the owner's Sonarr and Radarr servers. "
    "A description that starts with 'Read-only' does not change the server. "
    "A description that starts with 'WRITE' adds a title or queues a search. "
    "There are no delete tools and no indexer tools. "
    "Look up a title before adding it, and pass the tvdbId or tmdbId from that lookup. "
    "Quality profile and root folder can be omitted; the tool picks a default and reports it."
)


def build_server(settings: Settings) -> FastMCP:
    """Create the server. HTTP auth comes only from build_auth."""
    if settings.sonarr is None and settings.radarr is None:
        raise ConfigError(
            "Configure Sonarr, Radarr, or both. Set SONARR_URL and SONARR_API_KEY, "
            "and/or RADARR_URL and RADARR_API_KEY."
        )
    mcp = FastMCP(
        name="Servarr",
        instructions=INSTRUCTIONS,
        auth=build_auth(settings),
        mask_error_details=True,
    )
    if settings.sonarr is not None:
        register_sonarr(
            mcp,
            ArrClient("Sonarr", settings.sonarr.url, settings.sonarr.api_key, settings.timeout),
        )
    if settings.radarr is not None:
        register_radarr(
            mcp,
            ArrClient("Radarr", settings.radarr.url, settings.radarr.api_key, settings.timeout),
        )
    return mcp
