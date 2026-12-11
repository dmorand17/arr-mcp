"""Radarr tools. Write tools are the add and the search command."""

from __future__ import annotations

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
    calendar_range,
    choose_profile,
    choose_root,
    clamp_int,
    command_card,
    library_id,
    matches,
    movie_card,
    movie_import_card,
    movie_lookup_card,
    movie_release,
    page_records,
    profile_card,
)

_AVAILABILITY = {"announced", "inCinemas", "released"}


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


def register_radarr(mcp: FastMCP, client: ArrClient) -> None:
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
        page = matched[:capped]
        return {
            "total": len(movies),
            "matched": len(matched),
            "returned": len(page),
            "truncated": len(page) < len(matched),
            "movies": [movie_card(item) for item in page],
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
        page = found[:capped]
        return {
            "matched": len(found),
            "returned": len(page),
            "truncated": len(page) < len(found),
            "results": [movie_lookup_card(item) for item in page],
        }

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
        return await download_queue(
            client,
            parent_key="movie",
            page=clamp_int(page, default=1, upper=1000, label="page"),
            page_size=clamp_int(page_size, default=20, upper=50, label="page_size"),
            include_param="includeMovie",
        )

    @mcp.tool(annotations=READ)
    async def radarr_missing(
        page: int | None = None, page_size: int | None = None
    ) -> dict[str, Any]:
        """Read-only. Monitored movies that are wanted and still missing a file."""
        page_n = clamp_int(page, default=1, upper=1000, label="page")
        size_n = clamp_int(page_size, default=20, upper=50, label="page_size")
        payload = await client.get(
            "/wanted/missing",
            params={
                "page": page_n,
                "pageSize": size_n,
                "sortKey": "digitalRelease",
                "sortDirection": "descending",
                "monitored": True,
            },
        )
        records, paging = page_records(payload)
        return {**paging, "movies": [movie_release(item) for item in records]}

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
            "movies": [movie_release(item) for item in movies],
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
        log_write("radarr_add_movie")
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
        profiles = as_dicts(await client.get("/qualityprofile"), "Quality profiles")
        folders = as_dicts(await client.get("/rootfolder"), "Root folders")
        profile = choose_profile(profiles, quality_profile_id)
        folder = choose_root(folders, root_folder_path)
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
        log_write("radarr_search")
        queued = await client.post(
            "/command", json={"name": "MoviesSearch", "movieIds": [movie_id]}
        )
        if not isinstance(queued, dict):
            queued = {}
        return command_card(queued, movieId=movie_id)
