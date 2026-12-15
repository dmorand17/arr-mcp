"""Sonarr tools. Write tools are the add and the search commands."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from typing import Any

from fastmcp import FastMCP
from fastmcp.exceptions import ToolError

from arr_mcp.api import (
    DELETE,
    READ,
    WRITE,
    disk_space,
    download_queue,
    find_queue_item,
    import_history,
    paged_cards,
    profile_or_empty,
    quality_profiles,
    queue_details,
    remove_and_blocklist,
    root_folders,
    run_command,
    stuck_downloads,
    system_status,
)
from arr_mcp.client import ArrClient
from arr_mcp.formatting import (
    DEFAULT_GIB_PER_HOUR,
    PICK_NEWEST,
    as_dicts,
    calendar_episode,
    calendar_range,
    capped_table,
    choose_profile,
    choose_root,
    clamp_int,
    cutoff_episode,
    drop_none,
    episode_code,
    episode_file_card,
    episode_import_card,
    episode_span,
    file_minutes,
    gib,
    history_moment,
    large_limit_bytes,
    library_id,
    matches,
    missing_episode,
    page_args,
    pick_rule,
    profile_card,
    profile_release_card,
    profile_rules,
    quality_name,
    release_in_profile,
    release_order,
    release_size,
    release_sort_key,
    season_card,
    series_card,
    series_lookup_card,
    smallest_pick,
    table_rows,
    truncate,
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


async def _resolve_series(
    client: ArrClient, show: str | None, series_id: int | None
) -> dict[str, Any]:
    """Find one series by name or by id. Exactly one of the two must be given."""
    if (series_id is None) == (show is None or not show.strip()):
        raise ToolError("Pass exactly one of show or series_id")
    if series_id is not None:
        series = await client.get(f"/series/{series_id}")
        if not isinstance(series, dict) or library_id(series) is None:
            raise ToolError(f"Series {series_id} is not in Sonarr")
        return series
    return _pick_series(as_dicts(await client.get("/series"), "Series"), show or "")


async def _file_and_episodes(
    client: ArrClient, episode_file_id: int
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """One episode file and the episodes it holds."""
    found, held = await asyncio.gather(
        client.get(f"/episodefile/{episode_file_id}"),
        client.get("/episode", params={"episodeFileId": episode_file_id}),
    )
    if not isinstance(found, dict) or library_id(found) is None:
        raise ToolError(f"Episode file {episode_file_id} is not in Sonarr")
    return found, [item for item in held or [] if isinstance(item, dict)]


def _grabbed_card(grabbed: Any) -> dict[str, Any]:
    """What Sonarr says it sent to the download client."""
    body = grabbed if isinstance(grabbed, dict) else {}
    return drop_none(
        {
            "release": truncate(body.get("title"), 120),
            "sizeGiB": gib(body.get("size")) if body.get("size") else None,
            "quality": quality_name(body),
            "indexer": body.get("indexer"),
            "protocol": body.get("protocol"),
        }
    )


async def _series_or_empty(client: ArrClient, series_id: Any) -> dict[str, Any]:
    """The series for an id, or an empty dict when the id is missing or Sonarr fails."""
    if not isinstance(series_id, int) or series_id <= 0:
        return {}
    try:
        series = await client.get(f"/series/{series_id}")
    except ToolError:
        return {}
    return series if isinstance(series, dict) else {}


_FILE_SORTS = {"episode", "size"}
_SERIES_SORTS = {"title", "size"}
_SCAN_CONCURRENCY = 6
_RELEASE_TIMEOUT = 120.0
_GRAB_BATCH = 25
_GRAB_CONCURRENCY = 4
_PICK_KEYS = ("release", "sizeGiB", "quality", "codec", "ageDays", "guid", "indexerId")


def _size_on_disk(series: dict[str, Any]) -> int:
    stats = series.get("statistics") if isinstance(series.get("statistics"), dict) else {}
    size = stats.get("sizeOnDisk")
    return int(size) if isinstance(size, int | float) and size > 0 else 0


def _files_by_episode(episodes: list[dict[str, Any]]) -> dict[int, list[dict[str, Any]]]:
    by_file: dict[int, list[dict[str, Any]]] = {}
    for item in episodes:
        file_id = item.get("episodeFileId")
        if isinstance(file_id, int) and file_id > 0:
            by_file.setdefault(file_id, []).append(item)
    return by_file


def _is_missing(episode: dict[str, Any], now: datetime) -> bool:
    if not episode.get("monitored") or episode.get("hasFile"):
        return False
    aired = history_moment(episode.get("airDateUtc"))
    return aired is not None and aired <= now


def _missing_codes(episodes: list[dict[str, Any]], now: datetime) -> dict[int, list[str]]:
    by_season: dict[int, list[str]] = {}
    ordered = sorted(
        episodes, key=lambda item: (item.get("seasonNumber") or 0, item.get("episodeNumber") or 0)
    )
    for item in ordered:
        if not _is_missing(item, now):
            continue
        code = episode_code(item.get("seasonNumber"), item.get("episodeNumber"))
        if code:
            by_season.setdefault(int(item.get("seasonNumber") or 0), []).append(code)
    return by_season


def register_sonarr(
    mcp: FastMCP,
    client: ArrClient,
    *,
    default_profile: str | None = None,
    default_root: str | None = None,
) -> None:
    @mcp.tool(annotations=READ)
    async def sonarr_status() -> dict[str, Any]:
        """Read-only. Sonarr version plus current health checks."""
        return await system_status(client)

    @mcp.tool(annotations=READ)
    async def sonarr_list_series(
        query: str | None = None, limit: int | None = None, sort: str = "title"
    ) -> dict[str, Any]:
        """Read-only. List series already in Sonarr. Filter with a title fragment or a tvdb id.

        Answers "which shows take up the most space" with sort=size, which
        puts the largest first. Each row has the size on disk and the average
        size of one episode file in GiB.

        Args:
            query: Title fragment, tvdb id or Sonarr id.
            limit: Most series to return. Default 40, at most 100.
            sort: title (Sonarr's order) or size (largest on disk first).
        """
        order = (sort or "title").strip().casefold()
        if order not in _SERIES_SORTS:
            raise ToolError("sort must be title or size")
        capped = clamp_int(limit, default=40, upper=100, label="limit")
        series = as_dicts(await client.get("/series"), "Series")
        matched = [item for item in series if matches(item, query, ("title",), ("tvdbId", "id"))]
        if order == "size":
            matched.sort(key=lambda item: -_size_on_disk(item))
        return capped_table(
            matched,
            capped,
            "series",
            series_card,
            total=len(series),
            matchedSizeGiB=gib(sum(_size_on_disk(item) for item in matched)),
        )

    @mcp.tool(annotations=READ)
    async def sonarr_lookup_series(term: str, limit: int | None = None) -> dict[str, Any]:
        """Read-only. Look up a series by name (Sonarr series/lookup). Use tvdbId with sonarr_add_series."""
        if not term or not term.strip():
            raise ToolError("term is required")
        capped = clamp_int(limit, default=8, upper=20, label="limit")
        found = as_dicts(
            await client.get("/series/lookup", params={"term": term.strip()}), "Lookup"
        )
        return capped_table(found, capped, "results", series_lookup_card)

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
        page_n, size_n = page_args(page, page_size)
        return await download_queue(
            client,
            parent_key="series",
            page=page_n,
            page_size=size_n,
            include_param="includeSeries",
            extra_params={"includeEpisode": True},
        )

    @mcp.tool(annotations=READ)
    async def sonarr_missing(
        page: int | None = None, page_size: int | None = None
    ) -> dict[str, Any]:
        """Read-only. Monitored episodes that are wanted and still missing a file."""
        page_n, size_n = page_args(page, page_size)
        params = {
            "page": page_n,
            "pageSize": size_n,
            "sortKey": "airDateUtc",
            "sortDirection": "descending",
            "includeSeries": True,
            "monitored": True,
        }
        return await paged_cards(client, "/wanted/missing", params, "episodes", missing_episode)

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
            "episodes": table_rows([calendar_episode(item) for item in episodes]),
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

    @mcp.tool(annotations=READ)
    async def sonarr_disk_space() -> dict[str, Any]:
        """Read-only. Free and total space for each Sonarr root folder, with a low-space flag."""
        return await disk_space(client)

    @mcp.tool(annotations=READ)
    async def sonarr_stuck_downloads() -> dict[str, Any]:
        """Read-only. Sonarr queue items stuck on a warning, an import error or a failure.

        One entry per download; a season pack lists its episodes. Each has a
        queueId, state and Sonarr's messages. Pass the queueId to
        sonarr_blocklist_and_search to replace a bad release.
        """
        records = await queue_details(client, {"includeSeries": True, "includeEpisode": True})
        return stuck_downloads(records, parent_key="series")

    @mcp.tool(annotations=READ)
    async def sonarr_series_detail(
        show: str | None = None, series_id: int | None = None
    ) -> dict[str, Any]:
        """Read-only. One show's seasons with episode and file counts and missing episodes.

        Pass show (a title or part of one, matched like sonarr_search_missing)
        or series_id, not both. Missing means monitored, aired and no file.
        """
        series = await _resolve_series(client, show, series_id)
        found_id = library_id(series)
        episodes = as_dicts(await client.get("/episode", params={"seriesId": found_id}), "Episodes")
        missing = _missing_codes(episodes, datetime.now(UTC))
        seasons = sorted(
            (item for item in series.get("seasons") or [] if isinstance(item, dict)),
            key=lambda item: item.get("seasonNumber") or 0,
        )
        return {
            **series_card(series),
            "missingCount": sum(len(codes) for codes in missing.values()),
            "seasons": table_rows(
                [
                    season_card(item, missing.get(int(item.get("seasonNumber") or 0), []))
                    for item in seasons
                ]
            ),
        }

    @mcp.tool(annotations=READ)
    async def sonarr_episode_files(
        show: str | None = None,
        series_id: int | None = None,
        min_size_gib: float | None = None,
        season_number: int | None = None,
        sort: str = "episode",
        limit: int | None = None,
        large_only: bool = False,
        gib_per_hour: float = DEFAULT_GIB_PER_HOUR,
    ) -> dict[str, Any]:
        """Read-only. One show's episode files on disk with size, runtime and quality.

        Answers "which episodes of this show are large" (large_only=true) or
        "which are over 5 GB" (min_size_gib=5). Pass show (a title or part of
        one, matched like sonarr_series_detail) or series_id, not both. Each
        row has the episode code, title, runtime in minutes, size in GiB (the
        unit Sonarr shows as GB), GiB per hour, a large flag, quality,
        resolution, video codec and release group. A file is large at
        gib_per_hour per hour of runtime: by default 4 GiB for an hour-long
        episode and 2 GiB for a 30-minute one. A file that holds two episodes
        is one row, such as S01E01-E02.

        Args:
            show: Series title, such as The Sopranos.
            series_id: Sonarr series id from sonarr_list_series.
            min_size_gib: Only files at least this big, such as 5.
            season_number: Only this season, such as 2.
            sort: episode (season and episode order) or size (largest first).
            limit: Most files to return. Default 100, at most 500.
            large_only: Only files that count as large.
            gib_per_hour: GiB per hour of runtime at which a file counts as large. Default 4.
        """
        order = (sort or "episode").strip().casefold()
        if order not in _FILE_SORTS:
            raise ToolError("sort must be episode or size")
        if min_size_gib is not None and min_size_gib < 0:
            raise ToolError("min_size_gib cannot be negative")
        if gib_per_hour is None or gib_per_hour <= 0:
            raise ToolError("gib_per_hour must be more than 0")
        capped = clamp_int(limit, default=100, upper=500, label="limit")
        series = await _resolve_series(client, show, series_id)
        found_id = library_id(series)
        files_payload, episodes_payload = await asyncio.gather(
            client.get("/episodefile", params={"seriesId": found_id}),
            client.get("/episode", params={"seriesId": found_id}),
        )
        files = as_dicts(files_payload, "Episode files")
        episodes = as_dicts(episodes_payload, "Episodes")
        by_file = _files_by_episode(episodes)
        if season_number is not None:
            files = [item for item in files if item.get("seasonNumber") == season_number]
        total_bytes = sum(
            int(item["size"]) for item in files if isinstance(item.get("size"), int | float)
        )
        threshold = None if min_size_gib is None else min_size_gib * 1024**3
        runtime = series.get("runtime")
        cards = {
            id(item): episode_file_card(
                item, by_file.get(item.get("id"), []), runtime, gib_per_hour
            )
            for item in files
        }
        kept = [
            item
            for item in files
            if (
                threshold is None
                or (isinstance(item.get("size"), int | float) and item["size"] >= threshold)
            )
            and (not large_only or cards[id(item)].get("large"))
        ]
        if order == "size":
            kept.sort(key=lambda item: -(item.get("size") or 0))
        else:
            kept.sort(
                key=lambda item: (
                    item.get("seasonNumber") or 0,
                    min(
                        (ep.get("episodeNumber") or 0 for ep in by_file.get(item.get("id"), [])),
                        default=0,
                    ),
                )
            )
        page = kept[:capped]
        return drop_none(
            {
                "series": series.get("title"),
                "year": series.get("year"),
                "seriesId": found_id,
                "seasonNumber": season_number,
                "minSizeGiB": min_size_gib,
                "largeGiBPerHour": gib_per_hour,
                "largeOnly": large_only or None,
                "fileCount": len(files),
                "largeCount": sum(1 for card in cards.values() if card.get("large")),
                "totalSizeGiB": gib(total_bytes) if files else None,
                "matched": len(kept),
                "returned": len(page),
                "truncated": len(page) < len(kept),
                "files": table_rows([cards[id(item)] for item in page]),
            }
        )

    @mcp.tool(annotations=READ)
    async def sonarr_large_episode_files(
        gib_per_hour: float = DEFAULT_GIB_PER_HOUR,
        min_size_gib: float | None = None,
        limit: int | None = None,
    ) -> dict[str, Any]:
        """Read-only. Large episode files across the whole library, largest first.

        Answers "do I have any large episode files". By default a file is
        large at 4 GiB per hour of runtime: 4 GiB for an hour-long episode,
        2 GiB for a 30-minute one. Runtime comes from the file, else the
        episode, else the series; a file with none counts as an hour. Pass
        min_size_gib for one flat size instead. Shows whose total size on
        disk could not hold a large file are skipped, so it stays quick on a
        big library. Each row has the series, episode code, title, runtime,
        size in GiB (Sonarr's GB), GiB per hour, quality and episodeFileId.
        Use sonarr_episode_files for every file of one show.

        Args:
            gib_per_hour: GiB per hour of runtime at which a file counts as large. Default 4.
            min_size_gib: A flat size in GiB instead, such as 5.
            limit: Most files to return. Default 50, at most 500.
        """
        if gib_per_hour is None or gib_per_hour <= 0:
            raise ToolError("gib_per_hour must be more than 0")
        if min_size_gib is not None and min_size_gib <= 0:
            raise ToolError("min_size_gib must be more than 0")
        capped = clamp_int(limit, default=50, upper=500, label="limit")
        flat = None if min_size_gib is None else min_size_gib * 1024**3

        def floor_for(show: dict[str, Any]) -> float:
            # The smallest file that could count as large in this show. Half the
            # series runtime leaves room for short episodes and specials.
            if flat is not None:
                return flat
            runtime = show.get("runtime")
            if isinstance(runtime, int) and runtime > 0:
                return large_limit_bytes(max(runtime // 2, 1), gib_per_hour)
            return 1

        series = as_dicts(await client.get("/series"), "Series")
        candidates = [
            item
            for item in series
            if library_id(item) is not None and _size_on_disk(item) >= floor_for(item)
        ]
        gate = asyncio.Semaphore(_SCAN_CONCURRENCY)

        async def big_files(show: dict[str, Any]) -> list[dict[str, Any]]:
            show_id = library_id(show)
            floor = floor_for(show)
            async with gate:
                files = as_dicts(
                    await client.get("/episodefile", params={"seriesId": show_id}),
                    "Episode files",
                )
                sized = [
                    item
                    for item in files
                    if isinstance(item.get("size"), int | float) and item["size"] >= floor
                ]
                if not sized:
                    return []
                episodes = as_dicts(
                    await client.get("/episode", params={"seriesId": show_id}), "Episodes"
                )
            by_file = _files_by_episode(episodes)
            rows: list[dict[str, Any]] = []
            for item in sized:
                held = by_file.get(item.get("id"), [])
                if flat is None:
                    minutes = file_minutes(item, held, show.get("runtime"))
                    if item["size"] < large_limit_bytes(minutes, gib_per_hour):
                        continue
                card = episode_file_card(item, held, show.get("runtime"), gib_per_hour)
                card.pop("large", None)
                rows.append(
                    {
                        "series": show.get("title"),
                        **card,
                        "seriesId": show_id,
                        "_size": item["size"],
                    }
                )
            return rows

        found = [row for rows in await asyncio.gather(*map(big_files, candidates)) for row in rows]
        found.sort(key=lambda row: -row["_size"])
        page = found[:capped]
        total_bytes = sum(row.pop("_size") for row in found)
        return drop_none(
            {
                "largeGiBPerHour": gib_per_hour if flat is None else None,
                "minSizeGiB": min_size_gib,
                "seriesScanned": len(candidates),
                "seriesInLibrary": len(series),
                "matched": len(found),
                "matchedSizeGiB": gib(total_bytes),
                "returned": len(page),
                "truncated": len(page) < len(found),
                "files": table_rows(page),
            }
        )

    @mcp.tool(annotations=DELETE)
    async def sonarr_delete_episode_file(
        episode_file_id: int, search_after: bool = False
    ) -> dict[str, Any]:
        """WRITE, DESTRUCTIVE: delete one episode file from disk through Sonarr.

        Only call this after the user has named the file to delete. It
        removes the video file (to Sonarr's recycle bin if one is set,
        otherwise for good) and leaves the show and the episode in Sonarr.
        The episode stays monitored. To re-download a smaller copy, pass
        search_after=true, which queues a search for the episode once the
        file is gone; Sonarr can grab a big release again unless the size
        limits in Settings > Quality rule it out. The result names the
        series, episode, size and path that were deleted.

        Args:
            episode_file_id: episodeFileId from sonarr_episode_files or
                sonarr_large_episode_files.
            search_after: Queue a search for the episode after the delete.
        """
        found, episodes = await _file_and_episodes(client, episode_file_id)
        card = episode_file_card(found, episodes)
        series_id = found.get("seriesId")
        series_title = (await _series_or_empty(client, series_id)).get("title")
        await client.delete(f"/episodefile/{episode_file_id}")
        result = drop_none(
            {
                "deleted": True,
                "series": series_title,
                **card,
                "seriesId": series_id,
            }
        )
        episode_ids = sorted({item["id"] for item in episodes if library_id(item)})
        if not search_after:
            result["note"] = "The episode stays monitored, so Sonarr may download it again."
            return result
        if not episode_ids:
            return {**result, "searchQueued": False, "note": "Sonarr named no episodes to search"}
        command = await run_command(client, {"name": "EpisodeSearch", "episodeIds": episode_ids})
        return {
            **result,
            "searchQueued": True,
            "episodeIds": episode_ids,
            "commandId": command.get("commandId"),
        }

    @mcp.tool(annotations=READ)
    async def sonarr_episode_releases(
        episode_file_id: int | None = None,
        episode_id: int | None = None,
        gib_per_hour: float = DEFAULT_GIB_PER_HOUR,
        max_size_gib: float | None = None,
        include_larger: bool = False,
        sort: str = "age",
        include_outside_profile: bool = False,
        limit: int | None = None,
        pick_from_newest: int | None = None,
    ) -> dict[str, Any]:
        """Read-only. Releases the indexers offer for one episode, newest first, with a pick.

        Answers "is there a smaller copy of this episode to download". Pass
        episode_file_id (from sonarr_episode_files or
        sonarr_large_episode_files) to replace a file on disk, or episode_id
        for an episode with no file; not both. Sonarr searches its indexers,
        which can take a minute. Grabs nothing. A release is inProfile when
        the series' quality profile allows its quality and its custom format
        score meets the profile's minimum, and fits when it is under the
        large limit: gib_per_hour per hour of runtime (4 GiB for an hour,
        2 GiB for 30 minutes), or max_size_gib as one flat size. By default
        only releases that are both are listed. Season packs are left out.
        Rows come newest first (sort=age), smallest first (sort=size) or
        best first by Sonarr's quality ranking (sort=quality). Each has the
        release name, size in GiB, GiB per hour, inProfile, playable,
        smallerThanCurrent, fits, quality, codec (read from the release
        name), protocol, indexer, seeders, age in days and Sonarr's first
        reason for not grabbing it on its own. pick looks at the newest
        pick_from_newest in-profile releases (25 by default), skips AV1 and
        VVC, which many players can't play (playable is false), and names
        the smallest of the rest, with its row number: offer that one
        first. pickRule states the rule. Hand the guid and indexerId of the
        row the user picks to sonarr_grab_release soon after: Sonarr only
        keeps search results for a short while.

        Args:
            episode_file_id: The file to find a smaller copy of.
            episode_id: An episode id, for an episode with no file.
            gib_per_hour: GiB per hour of runtime under which a release fits. Default 4.
            max_size_gib: A flat size in GiB instead, such as 3.
            include_larger: Also list releases over the limit, after the ones that fit.
            sort: age (newest first, the default), size (smallest first) or quality.
            include_outside_profile: Also list releases the profile does not allow, after the rest.
            limit: Most releases to return. Default 25, at most 100. Leave it unset unless the user named a number.
            pick_from_newest: How many of the newest in-profile releases the pick looks at. Default 25, at most 100. Leave it unset unless the user named a number.
        """
        if (episode_file_id is None) == (episode_id is None):
            raise ToolError("Pass exactly one of episode_file_id or episode_id")
        if gib_per_hour is None or gib_per_hour <= 0:
            raise ToolError("gib_per_hour must be more than 0")
        if max_size_gib is not None and max_size_gib <= 0:
            raise ToolError("max_size_gib must be more than 0")
        order = release_order(sort)
        capped = clamp_int(limit, default=25, upper=100, label="limit")
        newest = clamp_int(
            pick_from_newest, default=PICK_NEWEST, upper=100, label="pick_from_newest"
        )
        current = None
        if episode_file_id is not None:
            current, episodes = await _file_and_episodes(client, episode_file_id)
        else:
            episode = await client.get(f"/episode/{episode_id}")
            if not isinstance(episode, dict) or library_id(episode) is None:
                raise ToolError(f"Episode {episode_id} is not in Sonarr")
            episodes = [episode]
        episodes.sort(key=lambda item: item.get("episodeNumber") or 0)
        if not episodes or library_id(episodes[0]) is None:
            raise ToolError("Sonarr named no episode for that file")
        first = episodes[0]
        series_id = first.get("seriesId") or (current or {}).get("seriesId")
        series = await _series_or_empty(client, series_id)
        if current is not None:
            minutes = file_minutes(current, episodes, series.get("runtime"))
        else:
            runtime = first.get("runtime")
            minutes = runtime if isinstance(runtime, int) and runtime > 0 else None
            if minutes is None and isinstance(series.get("runtime"), int):
                minutes = series["runtime"] or None
        limit_bytes = (
            max_size_gib * 1024**3
            if max_size_gib is not None
            else large_limit_bytes(minutes, gib_per_hour)
        )
        profile, payload = await asyncio.gather(
            profile_or_empty(client, series.get("qualityProfileId")),
            client.get(
                "/release", params={"episodeId": library_id(first)}, timeout=_RELEASE_TIMEOUT
            ),
        )
        allowed, min_score, profile_name = profile_rules(profile)
        found = as_dicts(payload, "Releases")
        singles = [item for item in found if not item.get("fullSeason")]
        current_size = (current or {}).get("size") or None
        cards = [
            (
                item,
                profile_release_card(
                    item,
                    minutes,
                    release_in_profile(item, allowed, min_score),
                    current_size,
                    limit_bytes,
                ),
            )
            for item in singles
        ]
        fitting = [pair for pair in cards if pair[1].get("fits")]
        in_profile = [pair for pair in cards if pair[1]["inProfile"]]
        kept = [
            pair
            for pair in cards
            if (include_outside_profile or pair[1]["inProfile"])
            and (include_larger or pair[1].get("fits"))
        ]
        kept.sort(
            key=lambda pair: (
                not pair[1]["inProfile"],
                not pair[1].get("fits"),
                *release_sort_key(pair[0], order),
            )
        )
        page = kept[:capped]
        rows = table_rows([card for _, card in page])
        pick = smallest_pick(in_profile, page, rows, newest)
        result = drop_none(
            {
                "series": series.get("title"),
                "episode": episode_span(episodes, first.get("seasonNumber")),
                "title": " / ".join(str(e["title"]) for e in episodes if e.get("title")) or None,
                "runtimeMinutes": minutes,
                "limitGiB": gib(limit_bytes),
                "qualityProfile": profile_name,
                "minFormatScore": min_score or None,
                "current": (
                    {
                        key: value
                        for key, value in episode_file_card(
                            current, episodes, series.get("runtime"), gib_per_hour
                        ).items()
                        if key in {"sizeGiB", "gibPerHour", "quality", "episodeFileId"}
                    }
                    if current is not None
                    else None
                ),
                "releasesFound": len(found),
                "seasonPacksSkipped": (len(found) - len(singles)) or None,
                "fitting": len(fitting),
                "inProfile": len(in_profile),
                "sort": order,
                "pick": pick,
                "pickRule": pick_rule(newest),
                "returned": len(page),
                "truncated": len(page) < len(kept),
                "releases": rows,
            }
        )
        if not in_profile:
            result["note"] = "No release fits the quality profile right now."
        elif pick is None:
            result["note"] = (
                f"None of the newest {newest} in-profile releases is playable on most players; "
                "raise pick_from_newest to look further back."
            )
        elif not fitting:
            result["note"] = (
                "No release under the limit right now. Sonarr can be asked again later."
            )
        elif pick and pick.get("smallerThanCurrent") is False:
            result["note"] = "No in-profile release is smaller than the file on disk."
        return result

    @mcp.tool(annotations=READ)
    async def sonarr_season_picks(
        season_number: int,
        show: str | None = None,
        series_id: int | None = None,
        min_size_gib: float | None = None,
        pick_from_newest: int | None = None,
        include_with_files: bool = False,
    ) -> dict[str, Any]:
        """Read-only. One release pick for every missing episode of a season, in one search.

        Answers "download season 2 of a show": Sonarr searches its indexers
        once for the whole season (about 15 seconds, not one search per
        episode) and this applies the same rule as sonarr_episode_releases to
        each episode. Pass show (a title or part of one) or series_id, not
        both. Grabs nothing. Each row has the episode, its title, how many
        single-episode releases were found, how many of those the series'
        quality profile allows (and min_size_gib does not rule out), and the
        pick: the smallest of the newest pick_from_newest eligible releases
        (25 by default) that is not AV1 or VVC, the newer one on a tie.
        pickRule states the rule. An episode with no pick has null release
        fields. Season packs and releases that hold several episodes are not
        considered. Hand the picks' guid and indexerId to sonarr_grab_releases
        soon after: Sonarr only keeps search results for a short while.

        Args:
            season_number: The season, such as 2. Use 0 for specials.
            show: Series title, such as The Flight Attendant.
            series_id: Sonarr series id from sonarr_list_series.
            min_size_gib: Ignore releases smaller than this, such as 1.
            pick_from_newest: How many of the newest eligible releases the pick looks at. Default 25, at most 100. Leave it unset unless the user named a number.
            include_with_files: Also pick for episodes that already have a file.
        """
        if min_size_gib is not None and min_size_gib < 0:
            raise ToolError("min_size_gib cannot be negative")
        newest = clamp_int(
            pick_from_newest, default=PICK_NEWEST, upper=100, label="pick_from_newest"
        )
        series = await _resolve_series(client, show, series_id)
        found_id = library_id(series)
        episodes = [
            item
            for item in as_dicts(
                await client.get("/episode", params={"seriesId": found_id}), "Episodes"
            )
            if item.get("seasonNumber") == season_number
        ]
        if not episodes:
            raise ToolError(f"{series.get('title')} has no season {season_number} in Sonarr")
        wanted = sorted(
            (item for item in episodes if include_with_files or not item.get("hasFile")),
            key=lambda item: item.get("episodeNumber") or 0,
        )
        result: dict[str, Any] = {
            "series": series.get("title"),
            "seriesId": found_id,
            "seasonNumber": season_number,
            "episodes": len(wanted),
        }
        if not wanted:
            return {**result, "note": "Every episode of this season already has a file."}
        profile, payload = await asyncio.gather(
            profile_or_empty(client, series.get("qualityProfileId")),
            client.get(
                "/release",
                params={"seriesId": found_id, "seasonNumber": season_number},
                timeout=_RELEASE_TIMEOUT,
            ),
        )
        allowed, min_score, profile_name = profile_rules(profile)
        found = as_dicts(payload, "Releases")
        floor = None if min_size_gib is None else min_size_gib * 1024**3
        series_runtime = series.get("runtime")
        by_episode: dict[int, list[dict[str, Any]]] = {}
        packs = multi = 0
        for item in found:
            numbers = item.get("episodeNumbers") or []
            if item.get("fullSeason"):
                packs += 1
            elif len(numbers) == 1:
                by_episode.setdefault(numbers[0], []).append(item)
            else:
                multi += 1
        rows: list[dict[str, Any]] = []
        for episode in wanted:
            number = episode.get("episodeNumber")
            runtime = episode.get("runtime")
            minutes = runtime if isinstance(runtime, int) and runtime > 0 else series_runtime
            offered = by_episode.get(number, [])
            candidates = [
                (item, profile_release_card(item, minutes, True))
                for item in offered
                if release_in_profile(item, allowed, min_score)
                and (floor is None or release_size(item) >= floor)
            ]
            pick = smallest_pick(candidates, [], [], newest) or {}
            rows.append(
                {
                    "episode": episode_code(season_number, number),
                    "title": episode.get("title"),
                    "episodeId": library_id(episode),
                    "found": len(offered),
                    "eligible": len(candidates),
                    **{key: pick.get(key) for key in _PICK_KEYS},
                }
            )
        picked = sum(1 for row in rows if row["guid"])
        rule = pick_rule(newest)
        if min_size_gib is not None:
            rule += f" Releases under {min_size_gib:g} GiB are ignored."
        return drop_none(
            {
                **result,
                "qualityProfile": profile_name,
                "minSizeGiB": min_size_gib,
                "releasesFound": len(found),
                "seasonPacksSkipped": packs or None,
                "multiEpisodeSkipped": multi or None,
                "picked": picked,
                "noPick": len(rows) - picked,
                "pickRule": rule,
                "picks": table_rows(rows),
            }
        )

    @mcp.tool(annotations=DELETE)
    async def sonarr_grab_release(
        guid: str, indexer_id: int, replace_episode_file_id: int | None = None
    ) -> dict[str, Any]:
        """WRITE, DESTRUCTIVE with replace_episode_file_id: download one release the user picked.

        Only call this for a release the user has chosen from
        sonarr_episode_releases, passing that row's guid and indexerId. Sonarr
        sends it to the download client. Sonarr usually will not import a
        smaller copy over a file it ranks as good or better, so to replace a
        large file pass replace_episode_file_id as well: once Sonarr accepts
        the grab, that file is deleted (to Sonarr's recycle bin if one is
        set, otherwise for good) so the new copy can import in its place.
        If the download then fails, the episode has no file until another
        one comes in. Nothing is deleted when the grab fails, or when Sonarr
        says the release is for other episodes than the file holds.

        Args:
            guid: guid of the release, from sonarr_episode_releases.
            indexer_id: indexerId of the release, from sonarr_episode_releases.
            replace_episode_file_id: The large file this release replaces.
        """
        if not guid or not guid.strip():
            raise ToolError("guid is required")
        old: dict[str, Any] | None = None
        old_episodes: list[dict[str, Any]] = []
        if replace_episode_file_id is not None:
            old, old_episodes = await _file_and_episodes(client, replace_episode_file_id)
        grabbed = await client.post("/release", json={"guid": guid, "indexerId": indexer_id})
        grabbed = grabbed if isinstance(grabbed, dict) else {}
        result: dict[str, Any] = {"grabbed": True, **_grabbed_card(grabbed)}
        if old is None:
            return result
        old_ids = {library_id(item) for item in old_episodes} - {None}
        new_ids = {value for value in grabbed.get("episodeIds") or [] if isinstance(value, int)} | {
            item.get("id")
            for item in grabbed.get("mappedEpisodeInfo") or []
            if isinstance(item, dict) and isinstance(item.get("id"), int)
        }
        card = episode_file_card(old, old_episodes)
        if old_ids and new_ids and not (old_ids & new_ids):
            return {
                **result,
                "replaced": False,
                "kept": card,
                "note": "Sonarr says this release is for other episodes, so the file was kept.",
            }
        await client.delete(f"/episodefile/{replace_episode_file_id}")
        return {**result, "replaced": True, "deleted": card}

    @mcp.tool(annotations=WRITE)
    async def sonarr_grab_releases(releases: list[dict[str, Any]]) -> dict[str, Any]:
        """WRITE: download several releases the user asked for, in one call.

        Use it for the picks from sonarr_season_picks when the user asked to
        download them. Each item is an object with the release's guid and its
        indexer_id (the pick's indexerId). Sonarr sends each to the download
        client. Up to 25 at a time. Nothing is deleted: to replace a file on
        disk use sonarr_grab_release with replace_episode_file_id. One
        release failing, such as a search result that has expired, does not
        stop the others: its row says grabbed false and why. Do it soon
        after the search, since Sonarr only keeps search results for a short
        while.

        Args:
            releases: List of {"guid": "...", "indexer_id": 1}.
        """
        if not releases:
            raise ToolError("releases is empty")
        if len(releases) > _GRAB_BATCH:
            raise ToolError(f"Pass at most {_GRAB_BATCH} releases at a time")
        refs: list[tuple[str, int]] = []
        for item in releases:
            guid = item.get("guid") if isinstance(item, dict) else None
            indexer = item.get("indexer_id") if isinstance(item, dict) else None
            if not isinstance(guid, str) or not guid.strip() or not isinstance(indexer, int):
                raise ToolError("Each release needs a guid and an integer indexer_id")
            refs.append((guid, indexer))
        if len({guid for guid, _ in refs}) != len(refs):
            raise ToolError("Each release can be grabbed once per call")
        gate = asyncio.Semaphore(_GRAB_CONCURRENCY)

        async def grab(ref: tuple[str, int]) -> dict[str, Any]:
            guid, indexer = ref
            async with gate:
                try:
                    grabbed = await client.post(
                        "/release", json={"guid": guid, "indexerId": indexer}
                    )
                except ToolError as exc:
                    return {
                        "grabbed": False,
                        "release": None,
                        "sizeGiB": None,
                        "quality": None,
                        "indexer": None,
                        "guid": guid,
                        "error": str(exc),
                    }
            card = _grabbed_card(grabbed)
            return {
                "grabbed": True,
                "release": card.get("release"),
                "sizeGiB": card.get("sizeGiB"),
                "quality": card.get("quality"),
                "indexer": card.get("indexer"),
                "guid": guid,
                "error": None,
            }

        rows = list(await asyncio.gather(*(grab(ref) for ref in refs)))
        done = sum(1 for row in rows if row["grabbed"])
        return {
            "requested": len(rows),
            "grabbed": done,
            "failed": len(rows) - done,
            "releases": table_rows(rows),
        }

    @mcp.tool(annotations=READ)
    async def sonarr_cutoff_unmet(
        page: int | None = None, page_size: int | None = None
    ) -> dict[str, Any]:
        """Read-only. Monitored episodes with a file below their quality profile's cutoff."""
        page_n, size_n = page_args(page, page_size)
        params = {
            "page": page_n,
            "pageSize": size_n,
            "includeSeries": True,
            "includeEpisodeFile": True,
            "monitored": True,
        }
        return await paged_cards(client, "/wanted/cutoff", params, "episodes", cutoff_episode)

    @mcp.tool(annotations=WRITE)
    async def sonarr_blocklist_and_search(queue_id: int, force: bool = False) -> dict[str, Any]:
        """WRITE: replace one stuck Sonarr download.

        Removes the download from the queue and from the download client,
        blocklists that release so it is not grabbed again, then queues a
        search for the episodes it covered (all of them, for a season pack).
        The show stays in the library. Only items that
        sonarr_stuck_downloads lists are accepted unless force is true.

        Args:
            queue_id: queueId from sonarr_stuck_downloads.
            force: Replace the download even if it has no warning or error.
        """
        records = await queue_details(client, {"includeSeries": True, "includeEpisode": True})
        record = find_queue_item(records, queue_id, "Sonarr")
        download_id = record.get("downloadId")
        siblings = [
            item
            for item in records
            if item is record or (download_id and item.get("downloadId") == download_id)
        ]
        episode_ids = sorted(
            {item["episodeId"] for item in siblings if isinstance(item.get("episodeId"), int)}
        )
        series = record.get("series") if isinstance(record.get("series"), dict) else {}
        await remove_and_blocklist(client, record, force)
        result: dict[str, Any] = {
            "removed": True,
            "blocklisted": True,
            "queueId": queue_id,
            "release": record.get("title"),
            "seriesId": record.get("seriesId") or series.get("id"),
            "series": series.get("title"),
            "episodeIds": episode_ids,
        }
        if not episode_ids:
            return {
                **result,
                "queued": False,
                "note": "Sonarr did not say which episodes these were",
            }
        queued = await run_command(client, {"name": "EpisodeSearch", "episodeIds": episode_ids})
        return {**queued, **result}

    @mcp.tool(annotations=WRITE)
    async def sonarr_set_monitored(
        series_id: int, monitored: bool, season_number: int | None = None
    ) -> dict[str, Any]:
        """WRITE: turn monitoring on or off for one Sonarr series or one season.

        With season_number, only that season changes, and Sonarr sets its
        episodes to match. Without it, the series itself changes. Unmonitored
        items are not searched for and drop out of the missing lists. Files
        are not touched.

        Args:
            series_id: Sonarr series id from sonarr_list_series or sonarr_series_detail.
            monitored: True to monitor, false to stop.
            season_number: Season to change, such as 2. Omit for the whole series.
        """
        series = await client.get(f"/series/{series_id}")
        if not isinstance(series, dict) or library_id(series) is None:
            raise ToolError(f"Series {series_id} is not in Sonarr")
        result: dict[str, Any] = {
            "seriesId": series_id,
            "series": series.get("title"),
            "seasonNumber": season_number,
            "monitored": monitored,
        }
        if season_number is None:
            was = series.get("monitored")
            if was != monitored:
                await client.put(
                    "/series/editor", json={"seriesIds": [series_id], "monitored": monitored}
                )
            return drop_none({**result, "was": was, "changed": was != monitored})
        seasons = [item for item in series.get("seasons") or [] if isinstance(item, dict)]
        season = next((item for item in seasons if item.get("seasonNumber") == season_number), None)
        if season is None:
            numbers = ", ".join(str(item.get("seasonNumber")) for item in seasons)
            raise ToolError(
                f"{series.get('title')} has no season {season_number}. Seasons: {numbers}"
            )
        was = season.get("monitored")
        if was != monitored:
            season["monitored"] = monitored
            await client.put(f"/series/{series_id}", json=series)
        return drop_none({**result, "was": was, "changed": was != monitored})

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
        profiles_payload, folders_payload = await asyncio.gather(
            client.get("/qualityprofile"), client.get("/rootfolder")
        )
        profiles = as_dicts(profiles_payload, "Quality profiles")
        folders = as_dicts(folders_payload, "Root folders")
        profile = choose_profile(
            profiles, quality_profile_id, default_profile, "SONARR_DEFAULT_QUALITY_PROFILE"
        )
        folder = choose_root(folders, root_folder_path, default_root, "SONARR_DEFAULT_ROOT_FOLDER")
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
        queued = await run_command(
            client, {"name": "EpisodeSearch", "episodeIds": [item["id"] for item in missing]}
        )
        return {**queued, **result}

    @mcp.tool(annotations=WRITE)
    async def sonarr_search(
        series_id: int | None = None, episode_id: int | None = None
    ) -> dict[str, Any]:
        """WRITE: queue a Sonarr search for one series or one episode.

        This asks Sonarr to search for releases. It does not delete anything
        or change settings. Pass series_id or episode_id, and only one of them.
        """
        if (series_id is None) == (episode_id is None):
            raise ToolError("Pass exactly one of series_id or episode_id")
        if episode_id is not None:
            payload = {"name": "EpisodeSearch", "episodeIds": [episode_id]}
        else:
            payload = {"name": "SeriesSearch", "seriesId": series_id}
        return await run_command(client, payload, seriesId=series_id, episodeId=episode_id)
