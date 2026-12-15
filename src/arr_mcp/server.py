"""Build the FastMCP server and register whichever apps are configured."""

from __future__ import annotations

import base64
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from importlib.resources import files

from fastmcp import FastMCP
from mcp.types import Icon

from arr_mcp.auth import build_auth
from arr_mcp.client import ArrClient, HttpPool
from arr_mcp.config import ConfigError, Settings
from arr_mcp.mdblist import MdblistClient, register_mdblist
from arr_mcp.radarr import register_radarr
from arr_mcp.sonarr import register_sonarr
from arr_mcp.tool_log import ToolCallLog

INSTRUCTIONS = (
    "Tools for the owner's Sonarr and Radarr servers. "
    "A description that starts with 'Read-only' does not change the server. "
    "A description that starts with 'WRITE' adds a title, queues a search, changes "
    "monitoring, replaces one stuck download, deletes one episode or movie file, or downloads "
    "one release. sonarr_delete_episode_file, radarr_delete_movie_file, and "
    "sonarr_grab_release with replace_episode_file_id or radarr_grab_release with "
    "replace_movie_file_id, are the only tools that delete from disk: call them only for a "
    "file the user has named, one file per call. Call sonarr_grab_release only for a release "
    "the user picked from sonarr_episode_releases, and radarr_grab_release only for a release "
    "the user picked from radarr_movie_releases. To download missing episodes of a season, "
    "get one pick per episode with sonarr_season_picks and, when the user asked for them to be "
    "downloaded, send them to sonarr_grab_releases in one call. "
    "No tool deletes titles from the library, "
    "and there are no indexer tools. "
    "To replace a large file, list releases with sonarr_episode_releases or "
    "radarr_movie_releases: rows come newest first, and pick names the smallest release the "
    "quality profile allows among the newest 25, skipping AV1 and VVC, which many players "
    "can't play, so offer that one first. "
    "Look up a title before adding it, and pass the tvdbId or tmdbId from that lookup. "
    "Quality profile and root folder can be omitted; the tool picks a default and reports it. "
    "To compare a top list (IMDb, Rotten Tomatoes, Metacritic and others) with the Radarr "
    "library, find it with mdblist_find_lists, then read it with mdblist_list_movies, using "
    "missing_only for the movies not yet in Radarr. For ids from anywhere else, use "
    "radarr_check_movies. "
    "When a result holds more than one movie, series, episode, lookup result, queue item, "
    "history item, season, episode file, release, quality profile, root folder or list, "
    "present it as a table with one "
    "row per item. Rows in a list share the same keys, so use them as the columns: lead with "
    "the # column, then the title, and leave ids, paths and overviews out unless the user "
    "needs them. When the user names a row by its number, use that row's ids from the result. "
    "A single item reads better as a short list."
)


def _icon() -> Icon:
    """The project icon as a data URI, so clients can show it without fetching a URL."""
    data = base64.b64encode((files("arr_mcp") / "icon.png").read_bytes()).decode()
    return Icon(src=f"data:image/png;base64,{data}", mime_type="image/png", sizes=["128x128"])


def build_server(settings: Settings) -> FastMCP:
    """Create the server. HTTP auth comes only from build_auth."""
    if settings.sonarr is None and settings.radarr is None:
        raise ConfigError(
            "Configure Sonarr, Radarr, or both. Set SONARR_URL and SONARR_API_KEY, "
            "and/or RADARR_URL and RADARR_API_KEY."
        )
    pools: list[HttpPool] = []

    @asynccontextmanager
    async def lifespan(_: FastMCP) -> AsyncIterator[None]:
        try:
            yield
        finally:
            for pool in pools:
                await pool.aclose()

    mcp = FastMCP(
        name="arr-mcp",
        instructions=INSTRUCTIONS,
        icons=[_icon()],
        auth=build_auth(settings),
        mask_error_details=True,
        lifespan=lifespan,
    )
    mcp.add_middleware(ToolCallLog())
    if settings.sonarr is not None:
        sonarr = ArrClient("Sonarr", settings.sonarr.url, settings.sonarr.api_key, settings.timeout)
        pools.append(sonarr.pool)
        register_sonarr(
            mcp,
            sonarr,
            default_profile=settings.sonarr.default_quality_profile,
            default_root=settings.sonarr.default_root_folder,
        )
    if settings.radarr is not None:
        radarr = ArrClient("Radarr", settings.radarr.url, settings.radarr.api_key, settings.timeout)
        mdblist = MdblistClient(settings.mdblist_api_key, settings.timeout)
        pools += [radarr.pool, mdblist.pool]
        register_radarr(
            mcp,
            radarr,
            default_profile=settings.radarr.default_quality_profile,
            default_root=settings.radarr.default_root_folder,
        )
        # MDBList lists are compared with the movie library, so they come with Radarr.
        register_mdblist(mcp, mdblist, radarr)
    return mcp
