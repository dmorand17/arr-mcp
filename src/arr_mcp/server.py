"""Build the FastMCP server and register whichever apps are configured."""

from __future__ import annotations

from fastmcp import FastMCP

from arr_mcp.auth import build_auth
from arr_mcp.client import ArrClient
from arr_mcp.config import ConfigError, Settings
from arr_mcp.radarr import register_radarr
from arr_mcp.sonarr import register_sonarr

INSTRUCTIONS = (
    "Tools for the owner's Sonarr and Radarr servers. "
    "A description that starts with 'Read-only' does not change the server. "
    "A description that starts with 'WRITE' adds a title, queues a search, changes "
    "monitoring, replaces one stuck download, or deletes one episode file. "
    "sonarr_delete_episode_file is the only tool that deletes from disk: call it only for a "
    "file the user has named, one file per call. No tool deletes titles from the library, "
    "and there are no indexer tools. "
    "Look up a title before adding it, and pass the tvdbId or tmdbId from that lookup. "
    "Quality profile and root folder can be omitted; the tool picks a default and reports it. "
    "When a result holds more than one movie, series, episode, lookup result, queue item, "
    "history item, season, episode file, quality profile or root folder, present it as a table with one "
    "row per item. Rows in a list share the same keys, so use them as the columns: lead with "
    "the title, and leave ids, paths and overviews out unless the user needs them. "
    "A single item reads better as a short list."
)


def build_server(settings: Settings) -> FastMCP:
    """Create the server. HTTP auth comes only from build_auth."""
    if settings.sonarr is None and settings.radarr is None:
        raise ConfigError(
            "Configure Sonarr, Radarr, or both. Set SONARR_URL and SONARR_API_KEY, "
            "and/or RADARR_URL and RADARR_API_KEY."
        )
    mcp = FastMCP(
        name="arr-mcp",
        instructions=INSTRUCTIONS,
        auth=build_auth(settings),
        mask_error_details=True,
    )
    if settings.sonarr is not None:
        register_sonarr(
            mcp,
            ArrClient("Sonarr", settings.sonarr.url, settings.sonarr.api_key, settings.timeout),
            default_profile=settings.sonarr.default_quality_profile,
            default_root=settings.sonarr.default_root_folder,
        )
    if settings.radarr is not None:
        register_radarr(
            mcp,
            ArrClient("Radarr", settings.radarr.url, settings.radarr.api_key, settings.timeout),
            default_profile=settings.radarr.default_quality_profile,
            default_root=settings.radarr.default_root_folder,
        )
    return mcp
