"""Sonarr tools. Write tools are the add and the search commands."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from fastmcp import FastMCP
from fastmcp.exceptions import ToolError

from arr_mcp.api import (
    READ,
    WRITE,
    download_queue,
    import_history,
    quality_profiles,
    root_folders,
    system_status,
)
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
    episode_code,
    episode_import_card,
    history_moment,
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


def _pick_series(series: list[dict[str, Any]], show: str) -> dict[str, Any]:
    """Resolve a show name to one series in the library, or explain why not."""
    wanted = show.strip().casefold()
    exact = [item for item in series if str(item.get("title") or "").casefold() == wanted]
    if len(exact) == 1:
        return exact[0]
    pool = exact or [item for item in series if matches(item, show, ("title",), ())]
    if len(pool) == 1:
        return pool[0]
    if not pool:
        raise ToolError(f"No series in Sonarr matches {show.strip()!r}. Check sonarr_list_series.")
    options = "; ".join(
        f"{item.get('title')} ({item.get('year')}) id {item.get('id')}" for item in pool[:10]
    )
    more = f" and {len(pool) - 10} more" if len(pool) > 10 else ""
    raise ToolError(
        f"{len(pool)} series match {show.strip()!r}: {options}{more}. Use the full title."
    )


def _is_missing(episode: dict[str, Any], now: datetime) -> bool:
    if not episode.get("monitored") or episode.get("hasFile"):
        return False
    aired = history_moment(episode.get("airDateUtc"))
    return aired is not None and aired <= now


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

    @mcp.tool(annotations=READ)
    async def sonarr_history(
        since: str | None = None,
        until: str | None = None,
        hours: int | None = None,
        utc_offset: str | None = None,
        limit: int | None = None,
    ) -> dict[str, Any]:
        """Read-only. Episodes Sonarr imported from the download client, newest first.

        Answers "what came in today": pass today's date as since and the
        user's utc_offset. With no since, covers the last 24 hours. Each item
        has the import time, quality, size and release name. Windows are at
        most 31 days.

        Args:
            since: Start, YYYY-MM-DD or an ISO 8601 date-time. A bare date
                covers that whole day.
            until: Optional end, same formats. A bare date runs to the end of that day.
            hours: With no since, look back this many hours. Default 24, at most 744.
            utc_offset: Offset for bare dates, naive times and the reported
                times, such as -05:00. Default UTC.
            limit: Most imports to return, newest first. Default 50, at most 200.
        """
        return await import_history(
            client,
            since=since,
            until=until,
            hours=hours,
            utc_offset=utc_offset,
            limit=clamp_int(limit, default=50, upper=200, label="limit"),
            include_params={"includeSeries": True, "includeEpisode": True},
            card=episode_import_card,
        )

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
    async def sonarr_search_missing(show: str) -> dict[str, Any]:
        """WRITE: queue a Sonarr search for the missing episodes of one show.

        This asks Sonarr to search for releases. It does not delete anything
        or change settings. show is required: a title or part of one, matched
        against series already in Sonarr. An exact title wins; otherwise the
        name must match one series, and the error lists the candidates when
        it matches several. Only monitored episodes that have aired and have
        no file are searched. Nothing is queued when none are missing.

        Args:
            show: Series title, such as The Wire.
        """
        log_write("sonarr_search_missing")
        if not show or not show.strip():
            raise ToolError("show is required")
        series = _pick_series(as_dicts(await client.get("/series"), "Series"), show)
        series_id = library_id(series)
        if series_id is None:
            raise ToolError(f"Sonarr returned no id for {series.get('title')}")
        if series.get("monitored") is False:
            raise ToolError(
                f"{series.get('title')} is not monitored in Sonarr, so it has no wanted episodes"
            )
        episodes = as_dicts(
            await client.get("/episode", params={"seriesId": series_id}), "Episodes"
        )
        now = datetime.now(UTC)
        missing = sorted(
            (item for item in episodes if _is_missing(item, now) and library_id(item)),
            key=lambda item: (item.get("seasonNumber") or 0, item.get("episodeNumber") or 0),
        )
        result: dict[str, Any] = {
            "seriesId": series_id,
            "series": series.get("title"),
            "year": series.get("year"),
            "missingCount": len(missing),
            "episodes": [
                episode_code(item.get("seasonNumber"), item.get("episodeNumber"))
                for item in missing[:50]
            ],
        }
        if not missing:
            return {"queued": False, **result}
        queued = await client.post(
            "/command",
            json={"name": "EpisodeSearch", "episodeIds": [item["id"] for item in missing]},
        )
        if not isinstance(queued, dict):
            queued = {}
        return {**command_card(queued), **result}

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
