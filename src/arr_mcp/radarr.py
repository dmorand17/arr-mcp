"""Radarr tools. Write tools are the add and the search command."""

from __future__ import annotations

from typing import Any

from fastmcp import FastMCP
from fastmcp.exceptions import ToolError

from arr_mcp.api import READ, WRITE, download_queue, quality_profiles, root_folders, system_status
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
    movie_lookup_card,
    movie_release,
    page_records,
    profile_card,
)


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
        """Read-only. Look up a movie by name (Radarr movie/lookup). Use tmdbId with radarr_add_movie."""
        if not term or not term.strip():
            raise ToolError("term is required")
        capped = clamp_int(limit, default=8, upper=20, label="limit")
        found = as_dicts(await client.get("/movie/lookup", params={"term": term.strip()}), "Lookup")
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

    @mcp.tool(annotations=WRITE)
    async def radarr_add_movie(
        tmdb_id: int,
        quality_profile_id: int | None = None,
        root_folder_path: str | None = None,
        monitored: bool = True,
        search_for_movie: bool = False,
    ) -> dict[str, Any]:
        """WRITE: add a movie to the Radarr library.

        This changes the library. It does not delete anything. Look the movie
        up first and pass tmdb_id. Omit quality_profile_id to take the only
        profile, otherwise a 1080p profile or one named Any. Omit
        root_folder_path to take the only folder, otherwise the accessible
        folder with the most free space. The result names the profile and
        folder that were used. search_for_movie queues a download search
        after the add. If the movie is already in the library, nothing is posted.

        Args:
            tmdb_id: TMDB id from radarr_lookup_movie.
            quality_profile_id: Id from radarr_list_quality_profiles.
            root_folder_path: Path from radarr_list_root_folders.
            monitored: Monitor the movie.
            search_for_movie: Search for the movie after adding.
        """
        log_write("radarr_add_movie")
        found = as_dicts(
            await client.get("/movie/lookup", params={"term": f"tmdb:{tmdb_id}"}),
            "Lookup",
        )
        match = next((item for item in found if item.get("tmdbId") == tmdb_id), None)
        if match is None:
            raise ToolError(f"No movie found for tmdb id {tmdb_id}")
        existing = library_id(match)
        if existing is not None:
            return {
                "added": False,
                "alreadyInLibrary": True,
                "id": existing,
                "title": match.get("title"),
                "year": match.get("year"),
                "tmdbId": tmdb_id,
            }
        profiles = as_dicts(await client.get("/qualityprofile"), "Quality profiles")
        folders = as_dicts(await client.get("/rootfolder"), "Root folders")
        profile = choose_profile(profiles, quality_profile_id)
        folder = choose_root(folders, root_folder_path)
        body: dict[str, Any] = {
            "title": match.get("title"),
            "tmdbId": tmdb_id,
            "qualityProfileId": profile.get("id"),
            "rootFolderPath": folder.get("path"),
            "monitored": monitored,
            "addOptions": {"searchForMovie": search_for_movie},
        }
        if match.get("year") is not None:
            body["year"] = match["year"]
        created = await client.post("/movie", json=body)
        created_body = created if isinstance(created, dict) else {}
        return {
            "added": True,
            "id": created_body.get("id"),
            "title": created_body.get("title") or match.get("title"),
            "year": created_body.get("year") or match.get("year"),
            "tmdbId": tmdb_id,
            "path": created_body.get("path"),
            "qualityProfile": profile_card(profile),
            "rootFolder": folder.get("path"),
            "monitored": monitored,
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
