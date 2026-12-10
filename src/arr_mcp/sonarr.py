"""Sonarr tools. Write tools are the add and the search commands."""

from __future__ import annotations

from typing import Any

from fastmcp import FastMCP
from fastmcp.exceptions import ToolError

from arr_mcp.api import READ, WRITE, download_queue, quality_profiles, root_folders, system_status
from arr_mcp.auth.identity import log_write
from arr_mcp.client import ArrClient
from arr_mcp.formatting import (
    as_dicts,
    calendar_episode,
    calendar_range,
    choose_profile,
    choose_root,
    clamp_int,
    command_card,
    library_id,
    matches,
    missing_episode,
    page_records,
    profile_card,
    series_card,
    series_lookup_card,
)

_MONITOR = {
    "all",
    "future",
    "missing",
    "existing",
    "recent",
    "pilot",
    "firstSeason",
    "lastSeason",
    "none",
}


def register_sonarr(mcp: FastMCP, client: ArrClient) -> None:
    @mcp.tool(annotations=READ)
    async def sonarr_status() -> dict[str, Any]:
        """Read-only. Sonarr version plus current health checks."""
        return await system_status(client)

    @mcp.tool(annotations=READ)
    async def sonarr_list_series(
        query: str | None = None, limit: int | None = None
    ) -> dict[str, Any]:
        """Read-only. List series already in Sonarr. Filter with a title fragment or a tvdb id."""
        capped = clamp_int(limit, default=40, upper=100, label="limit")
        series = as_dicts(await client.get("/series"), "Series")
        matched = [item for item in series if matches(item, query, ("title",), ("tvdbId", "id"))]
        page = matched[:capped]
        return {
            "total": len(series),
            "matched": len(matched),
            "returned": len(page),
            "truncated": len(page) < len(matched),
            "series": [series_card(item) for item in page],
        }

    @mcp.tool(annotations=READ)
    async def sonarr_lookup_series(term: str, limit: int | None = None) -> dict[str, Any]:
        """Read-only. Look up a series by name (Sonarr series/lookup). Use tvdbId with sonarr_add_series."""
        if not term or not term.strip():
            raise ToolError("term is required")
        capped = clamp_int(limit, default=8, upper=20, label="limit")
        found = as_dicts(
            await client.get("/series/lookup", params={"term": term.strip()}), "Lookup"
        )
        page = found[:capped]
        return {
            "matched": len(found),
            "returned": len(page),
            "truncated": len(page) < len(found),
            "results": [series_lookup_card(item) for item in page],
        }

    @mcp.tool(annotations=READ)
    async def sonarr_list_quality_profiles() -> dict[str, Any]:
        """Read-only. Quality profiles available when adding a series."""
        return await quality_profiles(client)

    @mcp.tool(annotations=READ)
    async def sonarr_list_root_folders() -> dict[str, Any]:
        """Read-only. Root folders available when adding a series."""
        return await root_folders(client)

    @mcp.tool(annotations=READ)
    async def sonarr_queue(page: int | None = None, page_size: int | None = None) -> dict[str, Any]:
        """Read-only. Items in the Sonarr download queue."""
        return await download_queue(
            client,
            parent_key="series",
            page=clamp_int(page, default=1, upper=1000, label="page"),
            page_size=clamp_int(page_size, default=20, upper=50, label="page_size"),
            include_param="includeSeries",
            extra_params={"includeEpisode": True},
        )

    @mcp.tool(annotations=READ)
    async def sonarr_missing(
        page: int | None = None, page_size: int | None = None
    ) -> dict[str, Any]:
        """Read-only. Monitored episodes that are wanted and still missing a file."""
        page_n = clamp_int(page, default=1, upper=1000, label="page")
        size_n = clamp_int(page_size, default=20, upper=50, label="page_size")
        payload = await client.get(
            "/wanted/missing",
            params={
                "page": page_n,
                "pageSize": size_n,
                "sortKey": "airDateUtc",
                "sortDirection": "descending",
                "includeSeries": True,
                "monitored": True,
            },
        )
        records, paging = page_records(payload)
        return {**paging, "episodes": [missing_episode(item) for item in records]}

    @mcp.tool(annotations=READ)
    async def sonarr_calendar(
        days: int | None = None,
        start: str | None = None,
        end: str | None = None,
        include_unmonitored: bool = False,
    ) -> dict[str, Any]:
        """Read-only. Upcoming episodes. Defaults to the next 7 days. Dates are YYYY-MM-DD."""
        start_day, end_day = calendar_range(days, start, end)
        payload = await client.get(
            "/calendar",
            params={
                "start": start_day,
                "end": end_day,
                "includeSeries": True,
                "unmonitored": include_unmonitored,
            },
        )
        episodes = as_dicts(payload, "Calendar")
        return {
            "start": start_day,
            "end": end_day,
            "count": len(episodes),
            "episodes": [calendar_episode(item) for item in episodes],
        }

    @mcp.tool(annotations=WRITE)
    async def sonarr_add_series(
        tvdb_id: int,
        quality_profile_id: int | None = None,
        root_folder_path: str | None = None,
        monitored: bool = True,
        season_folder: bool = True,
        monitor: str = "all",
        search_for_missing: bool = False,
    ) -> dict[str, Any]:
        """WRITE: add a series to the Sonarr library.

        This changes the library. It does not delete anything. Look the series
        up first and pass tvdb_id. Omit quality_profile_id to take the only
        profile, otherwise a 1080p profile or one named Any. Omit
        root_folder_path to take the only folder, otherwise the accessible
        folder with the most free space. The result names the profile and
        folder that were used. search_for_missing queues a download search
        after the add. If the series is already in the library, nothing is posted.

        Args:
            tvdb_id: TVDB id from sonarr_lookup_series.
            quality_profile_id: Id from sonarr_list_quality_profiles.
            root_folder_path: Path from sonarr_list_root_folders.
            monitored: Monitor the series.
            season_folder: Store each season in its own folder.
            monitor: Seasons to monitor: all, future, missing, existing, recent, pilot, firstSeason, lastSeason, or none.
            search_for_missing: Search for missing episodes after adding.
        """
        log_write("sonarr_add_series")
        mode = (monitor or "all").strip()
        if mode not in _MONITOR:
            allowed = ", ".join(sorted(_MONITOR))
            raise ToolError(f"monitor must be one of: {allowed}")
        found = as_dicts(
            await client.get("/series/lookup", params={"term": f"tvdb:{tvdb_id}"}),
            "Lookup",
        )
        match = next((item for item in found if item.get("tvdbId") == tvdb_id), None)
        if match is None:
            raise ToolError(f"No series found for tvdb id {tvdb_id}")
        existing = library_id(match)
        if existing is not None:
            return {
                "added": False,
                "alreadyInLibrary": True,
                "id": existing,
                "title": match.get("title"),
                "year": match.get("year"),
                "tvdbId": tvdb_id,
            }
        profiles = as_dicts(await client.get("/qualityprofile"), "Quality profiles")
        folders = as_dicts(await client.get("/rootfolder"), "Root folders")
        profile = choose_profile(profiles, quality_profile_id)
        folder = choose_root(folders, root_folder_path)
        created = await client.post(
            "/series",
            json={
                "title": match.get("title"),
                "tvdbId": tvdb_id,
                "qualityProfileId": profile.get("id"),
                "rootFolderPath": folder.get("path"),
                "monitored": monitored,
                "seasonFolder": season_folder,
                "addOptions": {
                    "monitor": mode,
                    "searchForMissingEpisodes": search_for_missing,
                },
            },
        )
        created_body = created if isinstance(created, dict) else {}
        return {
            "added": True,
            "id": created_body.get("id"),
            "title": created_body.get("title") or match.get("title"),
            "year": created_body.get("year") or match.get("year"),
            "tvdbId": tvdb_id,
            "path": created_body.get("path"),
            "qualityProfile": profile_card(profile),
            "rootFolder": folder.get("path"),
            "monitored": monitored,
            "searchForMissing": search_for_missing,
            "qualityProfileDefaulted": quality_profile_id is None,
            "rootFolderDefaulted": root_folder_path is None,
        }

    @mcp.tool(annotations=WRITE)
    async def sonarr_search(
        series_id: int | None = None, episode_id: int | None = None
    ) -> dict[str, Any]:
        """WRITE: queue a Sonarr search for one series or one episode.

        This asks Sonarr to search for releases. It does not delete anything
        or change settings.         Pass series_id or episode_id, and only one of them.
        """
        log_write("sonarr_search")
        if (series_id is None) == (episode_id is None):
            raise ToolError("Pass exactly one of series_id or episode_id")
        if episode_id is not None:
            payload = {"name": "EpisodeSearch", "episodeIds": [episode_id]}
        else:
            payload = {"name": "SeriesSearch", "seriesId": series_id}
        queued = await client.post("/command", json=payload)
        if not isinstance(queued, dict):
            queued = {}
        return command_card(queued, seriesId=series_id, episodeId=episode_id)
