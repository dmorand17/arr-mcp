"""Radarr tools. Write tools add, search, change monitoring, and replace or delete one file."""

from __future__ import annotations

import asyncio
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
from arr_mcp.compare import compare_movies, wanted_from_ids
from arr_mcp.formatting import (
    PICK_NEWEST,
    as_dicts,
    calendar_range,
    capped_table,
    choose_profile,
    choose_root,
    clamp_int,
    drop_none,
    gib,
    library_id,
    matches,
    movie_card,
    movie_file_card,
    movie_import_card,
    movie_lookup_card,
    movie_ratings,
    movie_release,
    page_args,
    pick_rule,
    profile_card,
    profile_release_card,
    profile_rules,
    quality_name,
    release_in_profile,
    release_order,
    release_sort_key,
    smallest_pick,
    table_rows,
    truncate,
)

_AVAILABILITY = {"announced", "inCinemas", "released"}
# Radarr lookups for titles of movies not in the library, per radarr_check_movies call.
_CHECK_LOOKUPS = 25


_RELEASE_TIMEOUT = 120.0


async def _file_and_movie(
    client: ArrClient, movie_file_id: int
) -> tuple[dict[str, Any], dict[str, Any]]:
    """One movie file and the movie that holds it."""
    found = await client.get(f"/moviefile/{movie_file_id}")
    if not isinstance(found, dict) or library_id(found) is None:
        raise ToolError(f"Movie file {movie_file_id} is not in Radarr")
    movie_id = found.get("movieId")
    movie: Any = {}
    if isinstance(movie_id, int) and movie_id > 0:
        try:
            movie = await client.get(f"/movie/{movie_id}")
        except ToolError:
            movie = {}
    return found, movie if isinstance(movie, dict) else {}


def _lookup_term(tmdb_id: int | None, imdb_id: str | None) -> tuple[str, str, Any]:
    """Return the Radarr lookup term, the key to match on, and the value."""
    if (tmdb_id is None) == (imdb_id is None or not imdb_id.strip()):
        raise ToolError("Pass exactly one of tmdb_id or imdb_id")
    if tmdb_id is not None:
        return f"tmdb:{tmdb_id}", "tmdbId", tmdb_id
    wanted = imdb_id.strip().lower()
    if not (wanted.startswith("tt") and wanted[2:].isdigit()):
        raise ToolError("imdb_id must look like tt0113277")
    return f"imdb:{wanted}", "imdbId", wanted


def _search_term(term: str) -> str:
    """Let a bare imdb id work as a lookup term. Numbers stay titles (1917, 300)."""
    cleaned = term.strip()
    lowered = cleaned.lower()
    if lowered.startswith("tt") and lowered[2:].isdigit():
        return f"imdb:{lowered}"
    return cleaned


def register_radarr(
    mcp: FastMCP,
    client: ArrClient,
    *,
    default_profile: str | None = None,
    default_root: str | None = None,
) -> None:
    @mcp.tool(annotations=READ)
    async def radarr_status() -> dict[str, Any]:
        """Read-only. Radarr version plus current health checks."""
        return await system_status(client)

    @mcp.tool(annotations=READ)
    async def radarr_list_movies(
        query: str | None = None, limit: int | None = None
    ) -> dict[str, Any]:
        """Read-only. List movies already in Radarr. Filter with a title fragment or a tmdb id."""
        capped = clamp_int(limit, default=40, upper=100, label="limit")
        movies = as_dicts(await client.get("/movie"), "Movies")
        matched = [item for item in movies if matches(item, query, ("title",), ("tmdbId", "id"))]
        return capped_table(matched, capped, "movies", movie_card, total=len(movies))

    @mcp.tool(annotations=READ)
    async def radarr_check_movies(
        imdb_ids: list[str] | None = None,
        tmdb_ids: list[int] | None = None,
        missing_only: bool = False,
        lookup_titles: bool = True,
    ) -> dict[str, Any]:
        """Read-only. Check many movies against the Radarr library in one call.

        Pass IMDb ids, TMDb ids or both, up to 1000 in all, for example the ids
        of a top list found on the web. The library and the import list
        exclusions are read once. Each row has a status: have (in the library
        with a file), wanted (monitored, no file yet), unmonitored (in the
        library, no file, not monitored), excluded (on Radarr's import list
        exclusions) or notInLibrary. The summary counts each status. To fetch
        a list from MDBList and compare it in one step, use mdblist_list_movies.

        Args:
            imdb_ids: IMDb ids such as tt0113277.
            tmdb_ids: TMDb ids such as 949.
            missing_only: Return only rows that are not in the library and not
                excluded. The summary still counts every id.
            lookup_titles: Look up the title of movies not in the library, up
                to 25 per call. Exclusions are matched by tmdb id, so an IMDb id
                that was not looked up is not checked against them.
        """
        wanted = wanted_from_ids(imdb_ids, tmdb_ids)
        result = await compare_movies(
            client,
            wanted,
            lookup_limit=_CHECK_LOOKUPS if lookup_titles else 0,
            missing_only=missing_only,
        )
        return {
            "summary": result["summary"],
            "returned": len(result["rows"]),
            "movies": table_rows(result["rows"]),
        }

    @mcp.tool(annotations=READ)
    async def radarr_lookup_movie(term: str, limit: int | None = None) -> dict[str, Any]:
        """Read-only. Look up a movie by name, tmdb id or imdb id (Radarr movie/lookup).

        Use tmdb:949 for a tmdb id. A bare tt0113277 is read as an imdb id. Pass
        the tmdbId from a result to radarr_add_movie.
        """
        if not term or not term.strip():
            raise ToolError("term is required")
        capped = clamp_int(limit, default=8, upper=20, label="limit")
        found = as_dicts(
            await client.get("/movie/lookup", params={"term": _search_term(term)}), "Lookup"
        )
        return capped_table(found, capped, "results", movie_lookup_card)

    @mcp.tool(annotations=READ)
    async def radarr_list_quality_profiles() -> dict[str, Any]:
        """Read-only. Quality profiles available when adding a movie."""
        return await quality_profiles(client)

    @mcp.tool(annotations=READ)
    async def radarr_list_root_folders() -> dict[str, Any]:
        """Read-only. Root folders available when adding a movie."""
        return await root_folders(client)

    @mcp.tool(annotations=READ)
    async def radarr_queue(page: int | None = None, page_size: int | None = None) -> dict[str, Any]:
        """Read-only. Items in the Radarr download queue."""
        page_n, size_n = page_args(page, page_size)
        return await download_queue(
            client,
            parent_key="movie",
            page=page_n,
            page_size=size_n,
            include_param="includeMovie",
        )

    @mcp.tool(annotations=READ)
    async def radarr_missing(
        page: int | None = None, page_size: int | None = None
    ) -> dict[str, Any]:
        """Read-only. Monitored movies that are wanted and still missing a file."""
        page_n, size_n = page_args(page, page_size)
        params = {
            "page": page_n,
            "pageSize": size_n,
            "sortKey": "digitalRelease",
            "sortDirection": "descending",
            "monitored": True,
        }
        return await paged_cards(client, "/wanted/missing", params, "movies", movie_release)

    @mcp.tool(annotations=READ)
    async def radarr_calendar(
        days: int | None = None,
        start: str | None = None,
        end: str | None = None,
        include_unmonitored: bool = False,
    ) -> dict[str, Any]:
        """Read-only. Movies with a release in the window. Defaults to the next 7 days. Dates are YYYY-MM-DD."""
        start_day, end_day = calendar_range(days, start, end)
        payload = await client.get(
            "/calendar",
            params={
                "start": start_day,
                "end": end_day,
                "unmonitored": include_unmonitored,
            },
        )
        movies = as_dicts(payload, "Calendar")
        return {
            "start": start_day,
            "end": end_day,
            "count": len(movies),
            "movies": table_rows([movie_release(item) for item in movies]),
        }

    @mcp.tool(annotations=READ)
    async def radarr_history(
        since: str | None = None,
        until: str | None = None,
        hours: int | None = None,
        utc_offset: str | None = None,
        limit: int | None = None,
    ) -> dict[str, Any]:
        """Read-only. Movies Radarr imported from the download client, newest first.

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
            include_params={"includeMovie": True},
            card=movie_import_card,
        )

    @mcp.tool(annotations=READ)
    async def radarr_disk_space() -> dict[str, Any]:
        """Read-only. Free and total space for each Radarr root folder, with a low-space flag."""
        return await disk_space(client)

    @mcp.tool(annotations=READ)
    async def radarr_stuck_downloads() -> dict[str, Any]:
        """Read-only. Radarr queue items stuck on a warning, an import error or a failure.

        Each item has its queueId, state and Radarr's messages. Pass the
        queueId to radarr_blocklist_and_search to replace a bad release.
        """
        records = await queue_details(client, {"includeMovie": True})
        return stuck_downloads(records, parent_key="movie")

    @mcp.tool(annotations=READ)
    async def radarr_cutoff_unmet(
        page: int | None = None, page_size: int | None = None
    ) -> dict[str, Any]:
        """Read-only. Monitored movies with a file below their quality profile's cutoff."""
        page_n, size_n = page_args(page, page_size)
        params = {"page": page_n, "pageSize": size_n, "monitored": True}
        return await paged_cards(client, "/wanted/cutoff", params, "movies", movie_card)

    @mcp.tool(annotations=READ)
    async def radarr_largest_movies(
        limit: int | None = None,
        min_size_gib: float | None = None,
        rt_below: int | None = None,
    ) -> dict[str, Any]:
        """Read-only. The largest movie files in the Radarr library, largest first.

        Answers "what are my biggest movies" and, with rt_below, "which big
        movies are badly reviewed". Each row has the title, year, size in GiB
        (Radarr's GB), Rotten Tomatoes score (rtScore, 0 to 100), IMDb rating
        (0 to 10), Metacritic score (0 to 100), runtime, GiB per hour,
        quality, resolution, codec, release group, movieId and movieFileId.
        A score is null when Radarr has none for that movie. To swap one for
        a smaller copy, pass its movieId to radarr_movie_releases.

        Args:
            limit: Most movies to return. Default 25, at most 200.
            min_size_gib: Keep only files at least this big, such as 20.
            rt_below: Keep only movies whose Rotten Tomatoes score is below
                this, such as 50 for movies under 50%. Movies with no score are
                left out and counted in noRtScore.
        """
        capped = clamp_int(limit, default=25, upper=200, label="limit")
        if min_size_gib is not None and min_size_gib <= 0:
            raise ToolError("min_size_gib must be more than 0")
        if rt_below is not None and not 1 <= rt_below <= 100:
            raise ToolError("rt_below must be from 1 to 100")
        movies = as_dicts(await client.get("/movie"), "Movies")
        floor = 0 if min_size_gib is None else min_size_gib * 1024**3

        def size_of(movie: dict[str, Any]) -> float:
            movie_file = movie.get("movieFile")
            size = movie_file.get("size") if isinstance(movie_file, dict) else None
            if not (isinstance(size, int | float) and size > 0):
                size = movie.get("sizeOnDisk")
            return float(size) if isinstance(size, int | float) and size > 0 else 0.0

        sized = [
            item
            for item in movies
            if library_id(item) is not None and size_of(item) > 0 and size_of(item) >= floor
        ]
        unscored = 0
        if rt_below is not None:
            scored = []
            for item in sized:
                score = movie_ratings(item)["rtScore"]
                if score is None:
                    unscored += 1
                elif score < rt_below:
                    scored.append(item)
            sized = scored
        sized.sort(key=lambda item: -size_of(item))
        page = sized[:capped]

        async def file_for(movie: dict[str, Any]) -> dict[str, Any] | None:
            movie_file = movie.get("movieFile")
            if isinstance(movie_file, dict) and movie_file.get("id"):
                return movie_file
            # Older Radarr builds leave movieFile out of the list; read it for this row.
            files = as_dicts(
                await client.get("/moviefile", params={"movieId": library_id(movie)}),
                "Movie files",
            )
            return max(files, key=lambda item: item.get("size") or 0) if files else None

        files = await asyncio.gather(*map(file_for, page))
        total = sum(size_of(item) for item in movies if library_id(item) is not None)
        return drop_none(
            {
                "moviesInLibrary": len(movies),
                "librarySizeGiB": gib(total),
                "minSizeGiB": min_size_gib,
                "rtBelow": rt_below,
                "noRtScore": unscored if rt_below is not None else None,
                "matched": len(sized),
                "returned": len(page),
                "truncated": len(page) < len(sized),
                "movies": table_rows(
                    [
                        movie_file_card(movie, found)
                        for movie, found in zip(page, files, strict=True)
                    ]
                ),
            }
        )

    @mcp.tool(annotations=DELETE)
    async def radarr_delete_movie_file(
        movie_file_id: int, search_after: bool = False
    ) -> dict[str, Any]:
        """WRITE, DESTRUCTIVE: delete one movie file from disk through Radarr.

        Only call this after the user has named the movie whose file to
        delete. It removes the video file (to Radarr's recycle bin if one is
        set, otherwise for good) and leaves the movie in Radarr. To pick a
        smaller copy yourself, use radarr_movie_releases and
        radarr_grab_release with replace_movie_file_id instead, which keeps
        the file until a new release is accepted. search_after=true queues
        an automatic search once the file is gone; Radarr can grab a big
        release again unless the size limits in Settings > Quality rule it
        out. The result names the movie, size and path that were deleted.

        Args:
            movie_file_id: movieFileId from radarr_largest_movies.
            search_after: Queue a search for the movie after the delete.
        """
        found, movie = await _file_and_movie(client, movie_file_id)
        card = movie_file_card(movie, found)
        await client.delete(f"/moviefile/{movie_file_id}")
        result = {"deleted": True, **card}
        movie_id = found.get("movieId") or library_id(movie)
        if not search_after:
            if movie.get("monitored"):
                result["note"] = "The movie stays monitored, so Radarr may download it again."
            return result
        if not movie_id:
            return {**result, "searchQueued": False, "note": "Radarr named no movie to search"}
        command = await run_command(client, {"name": "MoviesSearch", "movieIds": [movie_id]})
        return {**result, "searchQueued": True, "commandId": command.get("commandId")}

    @mcp.tool(annotations=READ)
    async def radarr_movie_releases(
        movie_id: int,
        sort: str = "age",
        include_outside_profile: bool = False,
        limit: int | None = None,
        pick_from_newest: int | None = None,
    ) -> dict[str, Any]:
        """Read-only. Releases the indexers offer for one movie, newest first, with a pick.

        Answers "is there a smaller copy of this movie to download". Radarr
        searches its indexers, which can take a minute. Grabs nothing. A
        release is inProfile when the movie's quality profile allows its
        quality and its custom format score meets the profile's minimum.
        By default only those are listed. Rows come newest first (sort=age),
        smallest first (sort=size) or best first by Radarr's quality ranking
        (sort=quality). Each has the release name, size in GiB, GiB per
        hour, inProfile, playable, smallerThanCurrent, quality, codec (read
        from the release name), protocol, indexer, seeders, age in days and
        Radarr's first reason for not grabbing it on its own (a smaller copy
        is usually rejected as not an upgrade, which radarr_grab_release
        handles). pick looks at the newest pick_from_newest in-profile
        releases (25 by default), skips AV1 and VVC, which many players
        can't play (playable is false), and names the smallest of the rest,
        with its row number: offer that one first. pickRule states the rule.
        Hand the guid and indexerId of the row the user picks, with the
        movieId, to radarr_grab_release soon after: Radarr only keeps search
        results for a short while.

        Args:
            movie_id: Radarr movie id (movieId from radarr_largest_movies).
            sort: age (newest first, the default), size (smallest first) or quality.
            include_outside_profile: Also list releases the profile does not allow, after the rest.
            limit: Most releases to return. Default 25, at most 100. Leave it unset unless the user named a number.
            pick_from_newest: How many of the newest in-profile releases the pick looks at. Default 25, at most 100. Leave it unset unless the user named a number.
        """
        order = release_order(sort)
        capped = clamp_int(limit, default=25, upper=100, label="limit")
        newest = clamp_int(
            pick_from_newest, default=PICK_NEWEST, upper=100, label="pick_from_newest"
        )
        movie = await client.get(f"/movie/{movie_id}")
        if not isinstance(movie, dict) or library_id(movie) is None:
            raise ToolError(f"Movie {movie_id} is not in Radarr")
        profile, found = await asyncio.gather(
            profile_or_empty(client, movie.get("qualityProfileId")),
            client.get("/release", params={"movieId": movie_id}, timeout=_RELEASE_TIMEOUT),
        )
        allowed, min_score, profile_name = profile_rules(profile)
        releases = as_dicts(found, "Releases")
        current = movie.get("movieFile") if isinstance(movie.get("movieFile"), dict) else None
        current_card = movie_file_card(movie, current) if current or movie.get("hasFile") else {}
        current_size = (current or {}).get("size") or movie.get("sizeOnDisk") or None
        minutes = current_card.get("runtimeMinutes") or (
            movie.get("runtime") if isinstance(movie.get("runtime"), int) else None
        )
        cards = [
            (
                item,
                profile_release_card(
                    item, minutes, release_in_profile(item, allowed, min_score), current_size
                ),
            )
            for item in releases
        ]
        in_profile = [pair for pair in cards if pair[1]["inProfile"]]
        kept = cards if include_outside_profile else list(in_profile)
        kept.sort(key=lambda pair: (not pair[1]["inProfile"], *release_sort_key(pair[0], order)))
        page = kept[:capped]
        rows = table_rows([card for _, card in page])
        pick = smallest_pick(in_profile, page, rows, newest)
        result = drop_none(
            {
                "title": movie.get("title"),
                "year": movie.get("year"),
                "movieId": movie_id,
                "qualityProfile": profile_name,
                "minFormatScore": min_score or None,
                "current": {
                    key: value
                    for key, value in current_card.items()
                    if key in {"sizeGiB", "gibPerHour", "quality", "movieFileId"}
                }
                or None,
                "sort": order,
                "releasesFound": len(releases),
                "inProfile": len(in_profile),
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
        elif pick and pick.get("smallerThanCurrent") is False:
            result["note"] = "No in-profile release is smaller than the file on disk."
        return result

    @mcp.tool(annotations=DELETE)
    async def radarr_grab_release(
        guid: str,
        indexer_id: int,
        movie_id: int | None = None,
        replace_movie_file_id: int | None = None,
    ) -> dict[str, Any]:
        """WRITE, DESTRUCTIVE with replace_movie_file_id: download one release the user picked.

        Only call this for a release the user has chosen from
        radarr_movie_releases, passing that row's guid and indexerId and the
        movie_id. Radarr sends it to the download client. Radarr will not
        import a smaller copy over a file it ranks as good or better, so to
        replace a large file pass replace_movie_file_id as well: once Radarr
        accepts the grab, that file is deleted (to Radarr's recycle bin if
        one is set, otherwise for good) so the new copy can import in its
        place. If the download then fails, the movie has no file until
        another one comes in. Nothing is deleted when the grab fails, or
        when Radarr says the release is for another movie.

        Args:
            guid: guid of the release, from radarr_movie_releases.
            indexer_id: indexerId of the release, from radarr_movie_releases.
            movie_id: The movie the release is for, from radarr_movie_releases.
            replace_movie_file_id: The large file this release replaces.
        """
        if not guid or not guid.strip():
            raise ToolError("guid is required")
        old: dict[str, Any] | None = None
        old_movie: dict[str, Any] = {}
        if replace_movie_file_id is not None:
            old, old_movie = await _file_and_movie(client, replace_movie_file_id)
            owner = old.get("movieId") or library_id(old_movie)
            if movie_id is not None and owner and owner != movie_id:
                raise ToolError(
                    f"Movie file {replace_movie_file_id} belongs to movie {owner}, not {movie_id}"
                )
            movie_id = movie_id or owner
        body: dict[str, Any] = {"guid": guid, "indexerId": indexer_id}
        if movie_id:
            body["movieId"] = movie_id
        grabbed = await client.post("/release", json=body)
        grabbed = grabbed if isinstance(grabbed, dict) else {}
        result: dict[str, Any] = {
            "grabbed": True,
            **drop_none(
                {
                    "release": truncate(grabbed.get("title"), 120),
                    "sizeGiB": gib(grabbed.get("size")) if grabbed.get("size") else None,
                    "quality": quality_name(grabbed),
                    "indexer": grabbed.get("indexer"),
                    "protocol": grabbed.get("protocol"),
                    "movieId": movie_id,
                }
            ),
        }
        if old is None:
            return result
        mapped = {
            value
            for value in (grabbed.get("mappedMovieId"), grabbed.get("movieId"))
            if isinstance(value, int) and value > 0
        }
        card = movie_file_card(old_movie, old)
        if movie_id and mapped and movie_id not in mapped:
            return {
                **result,
                "replaced": False,
                "kept": card,
                "note": "Radarr says this release is for another movie, so the file was kept.",
            }
        await client.delete(f"/moviefile/{replace_movie_file_id}")
        return {**result, "replaced": True, "deleted": card}

    @mcp.tool(annotations=WRITE)
    async def radarr_blocklist_and_search(queue_id: int, force: bool = False) -> dict[str, Any]:
        """WRITE: replace one stuck Radarr download.

        Removes the item from the queue and from the download client,
        blocklists that release so it is not grabbed again, then queues a
        search for the movie. The movie stays in the library. Only items
        that radarr_stuck_downloads lists are accepted unless force is true.

        Args:
            queue_id: queueId from radarr_stuck_downloads.
            force: Replace the download even if it has no warning or error.
        """
        records = await queue_details(client, {"includeMovie": True})
        record = find_queue_item(records, queue_id, "Radarr")
        movie = record.get("movie") if isinstance(record.get("movie"), dict) else {}
        movie_id = record.get("movieId") or movie.get("id")
        await remove_and_blocklist(client, record, force)
        result: dict[str, Any] = {
            "removed": True,
            "blocklisted": True,
            "queueId": queue_id,
            "release": record.get("title"),
            "movieId": movie_id,
            "title": movie.get("title"),
        }
        if not movie_id:
            return {**result, "queued": False, "note": "Radarr did not say which movie this was"}
        queued = await run_command(client, {"name": "MoviesSearch", "movieIds": [movie_id]})
        return {**queued, **result}

    @mcp.tool(annotations=WRITE)
    async def radarr_set_monitored(movie_id: int, monitored: bool) -> dict[str, Any]:
        """WRITE: turn monitoring on or off for one Radarr movie.

        An unmonitored movie drops out of the missing and cutoff lists and is
        not searched for. Files are not touched.

        Args:
            movie_id: Radarr movie id from radarr_list_movies.
            monitored: True to monitor, false to stop.
        """
        movie = await client.get(f"/movie/{movie_id}")
        if not isinstance(movie, dict) or library_id(movie) is None:
            raise ToolError(f"Movie {movie_id} is not in Radarr")
        was = movie.get("monitored")
        if was != monitored:
            await client.put("/movie/editor", json={"movieIds": [movie_id], "monitored": monitored})
        return drop_none(
            {
                "movieId": movie_id,
                "title": movie.get("title"),
                "year": movie.get("year"),
                "monitored": monitored,
                "was": was,
                "changed": was != monitored,
            }
        )

    @mcp.tool(annotations=WRITE)
    async def radarr_add_movie(
        tmdb_id: int | None = None,
        imdb_id: str | None = None,
        quality_profile_id: int | None = None,
        root_folder_path: str | None = None,
        monitored: bool = True,
        minimum_availability: str = "released",
        search_for_movie: bool = False,
    ) -> dict[str, Any]:
        """WRITE: add a movie to the Radarr library.

        This changes the library. It does not delete anything. Look the movie
        up first and pass tmdb_id, or pass imdb_id instead. Omit
        quality_profile_id to take the only profile, otherwise a 1080p profile
        or one named Any. Omit root_folder_path to take the only folder,
        otherwise the accessible folder with the most free space. The result
        names the profile and folder that were used. search_for_movie queues a
        download search after the add. If the movie is already in the library,
        nothing is posted.

        Args:
            tmdb_id: TMDB id from radarr_lookup_movie. Pass this or imdb_id.
            imdb_id: IMDb id such as tt0113277. Pass this or tmdb_id.
            quality_profile_id: Id from radarr_list_quality_profiles.
            root_folder_path: Path from radarr_list_root_folders.
            monitored: Monitor the movie.
            minimum_availability: When Radarr may grab a release: announced, inCinemas, or released.
            search_for_movie: Search for the movie after adding.
        """
        availability = (minimum_availability or "released").strip()
        if availability not in _AVAILABILITY:
            allowed = ", ".join(sorted(_AVAILABILITY))
            raise ToolError(f"minimum_availability must be one of: {allowed}")
        term, key, wanted = _lookup_term(tmdb_id, imdb_id)
        found = as_dicts(await client.get("/movie/lookup", params={"term": term}), "Lookup")
        match = next(
            (
                item
                for item in found
                if (str(item.get(key) or "").lower() if key == "imdbId" else item.get(key))
                == wanted
            ),
            None,
        )
        if match is None:
            label = "tmdb id" if key == "tmdbId" else "imdb id"
            raise ToolError(f"No movie found for {label} {wanted}")
        resolved_tmdb = match.get("tmdbId")
        if not isinstance(resolved_tmdb, int):
            raise ToolError(f"Radarr returned no tmdb id for {wanted}")

        def already(movie_id: int | None, source: dict[str, Any]) -> dict[str, Any]:
            return {
                "added": False,
                "alreadyInLibrary": True,
                "id": movie_id,
                "title": source.get("title") or match.get("title"),
                "year": source.get("year") or match.get("year"),
                "tmdbId": resolved_tmdb,
            }

        existing = library_id(match)
        if existing is not None:
            return already(existing, match)
        profiles_payload, folders_payload = await asyncio.gather(
            client.get("/qualityprofile"), client.get("/rootfolder")
        )
        profiles = as_dicts(profiles_payload, "Quality profiles")
        folders = as_dicts(folders_payload, "Root folders")
        profile = choose_profile(
            profiles, quality_profile_id, default_profile, "RADARR_DEFAULT_QUALITY_PROFILE"
        )
        folder = choose_root(folders, root_folder_path, default_root, "RADARR_DEFAULT_ROOT_FOLDER")
        body: dict[str, Any] = {
            "title": match.get("title"),
            "tmdbId": resolved_tmdb,
            "qualityProfileId": profile.get("id"),
            "rootFolderPath": folder.get("path"),
            "monitored": monitored,
            "minimumAvailability": availability,
            "addOptions": {"searchForMovie": search_for_movie},
        }
        if match.get("year") is not None:
            body["year"] = match["year"]
        try:
            created = await client.post("/movie", json=body)
        except ToolError as exc:
            if "already" not in str(exc).lower():
                raise
            # Added between the lookup and the post. Report the copy in the library.
            library = as_dicts(
                await client.get("/movie", params={"tmdbId": resolved_tmdb}), "Movies"
            )
            copy = next((item for item in library if item.get("tmdbId") == resolved_tmdb), {})
            return already(library_id(copy), copy)
        created_body = created if isinstance(created, dict) else {}
        return {
            "added": True,
            "id": created_body.get("id"),
            "title": created_body.get("title") or match.get("title"),
            "year": created_body.get("year") or match.get("year"),
            "tmdbId": resolved_tmdb,
            "path": created_body.get("path"),
            "qualityProfile": profile_card(profile),
            "rootFolder": folder.get("path"),
            "monitored": monitored,
            "minimumAvailability": availability,
            "searchForMovie": search_for_movie,
            "qualityProfileDefaulted": quality_profile_id is None,
            "rootFolderDefaulted": root_folder_path is None,
        }

    @mcp.tool(annotations=WRITE)
    async def radarr_search(movie_id: int) -> dict[str, Any]:
        """WRITE: queue a Radarr search for one movie.

        This asks Radarr to search for a release. It does not delete anything
        or change settings.
        """
        return await run_command(
            client, {"name": "MoviesSearch", "movieIds": [movie_id]}, movieId=movie_id
        )
