"""Check a list of movie ids against the Radarr library in one pass.

The library and Radarr's import list exclusions are each read once, then every
id is matched locally by tmdb id or imdb id. Ids that are not in the library
can have their title filled in by a Radarr lookup, up to a small limit, so a
long list does not turn into hundreds of lookups.
"""

from __future__ import annotations

import asyncio
import re
from dataclasses import dataclass
from typing import Any

from fastmcp.exceptions import ToolError

from arr_mcp.client import ArrClient
from arr_mcp.formatting import as_dicts, drop_none, library_id, movie_ratings, page_records

IMDB_ID = re.compile(r"^tt\d{5,10}$")
MAX_IDS = 1000
LOOKUP_CONCURRENCY = 4
# Reading the whole library can be slow on a large one.
LIBRARY_TIMEOUT = 120.0

HAVE = "have"
WANTED = "wanted"
UNMONITORED = "unmonitored"
EXCLUDED = "excluded"
NOT_IN_LIBRARY = "notInLibrary"


@dataclass
class Wanted:
    """One movie to check. At least one of imdb_id and tmdb_id is set."""

    imdb_id: str | None = None
    tmdb_id: int | None = None
    title: str | None = None
    year: int | None = None
    rank: int | None = None

    def key(self) -> str:
        return f"tmdb:{self.tmdb_id}" if self.tmdb_id is not None else f"imdb:{self.imdb_id}"


def clean_imdb_id(value: Any) -> str | None:
    """Lowercase tt id, or None when the value does not look like one."""
    if not isinstance(value, str):
        return None
    cleaned = value.strip().lower()
    return cleaned if IMDB_ID.match(cleaned) else None


def clean_tmdb_id(value: Any) -> int | None:
    """Positive int tmdb id from an int or a digit string, else None."""
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value if value > 0 else None
    if isinstance(value, str) and value.strip().isdigit():
        number = int(value.strip())
        return number if number > 0 else None
    return None


def wanted_from_ids(imdb_ids: list[str] | None, tmdb_ids: list[int] | None) -> list[Wanted]:
    """Validate and dedupe the ids passed to radarr_check_movies, keeping their order."""
    wanted: list[Wanted] = []
    seen: set[str] = set()
    for raw in imdb_ids or []:
        imdb = clean_imdb_id(raw)
        if imdb is None:
            raise ToolError(f"imdb id {raw!r} must look like tt0113277")
        if f"imdb:{imdb}" not in seen:
            seen.add(f"imdb:{imdb}")
            wanted.append(Wanted(imdb_id=imdb))
    for raw in tmdb_ids or []:
        tmdb = clean_tmdb_id(raw)
        if tmdb is None:
            raise ToolError(f"tmdb id {raw!r} must be a positive number")
        if f"tmdb:{tmdb}" not in seen:
            seen.add(f"tmdb:{tmdb}")
            wanted.append(Wanted(tmdb_id=tmdb))
    if not wanted:
        raise ToolError("Pass at least one id in imdb_ids or tmdb_ids")
    if len(wanted) > MAX_IDS:
        raise ToolError(f"Pass at most {MAX_IDS} ids per call")
    return wanted


async def _exclusions(client: ArrClient) -> tuple[dict[int, dict[str, Any]], bool]:
    """Radarr's import list exclusions by tmdb id, and whether they could be read.

    Older Radarr serves the whole list at /exclusions. Newer versions also page
    it at /exclusions/paged. Either way only tmdb ids are stored.
    """
    payload: Any = None
    try:
        payload = await client.get("/exclusions")
    except ToolError:
        try:
            payload = await client.get("/exclusions/paged", params={"page": 1, "pageSize": 10000})
        except ToolError:
            return {}, False
    try:
        records, _ = page_records(payload)
    except ToolError:
        return {}, False
    found: dict[int, dict[str, Any]] = {}
    for record in records:
        tmdb = clean_tmdb_id(record.get("tmdbId"))
        if tmdb is not None:
            found[tmdb] = record
    return found, True


def _status(movie: dict[str, Any]) -> str:
    if movie.get("hasFile"):
        return HAVE
    return WANTED if movie.get("monitored") else UNMONITORED


async def _lookup(client: ArrClient, item: Wanted, gate: asyncio.Semaphore) -> None:
    """Fill in a title, year and tmdb id from Radarr's lookup. Failures are ignored."""
    term = f"tmdb:{item.tmdb_id}" if item.tmdb_id is not None else f"imdb:{item.imdb_id}"
    async with gate:
        try:
            found = as_dicts(await client.get("/movie/lookup", params={"term": term}), "Lookup")
        except ToolError:
            return
    for candidate in found:
        same_tmdb = item.tmdb_id is not None and candidate.get("tmdbId") == item.tmdb_id
        same_imdb = (
            item.imdb_id is not None and str(candidate.get("imdbId") or "").lower() == item.imdb_id
        )
        if same_tmdb or same_imdb:
            item.title = item.title or candidate.get("title")
            item.year = item.year or candidate.get("year")
            item.tmdb_id = item.tmdb_id or clean_tmdb_id(candidate.get("tmdbId"))
            item.imdb_id = item.imdb_id or clean_imdb_id(candidate.get("imdbId"))
            return


def _row(item: Wanted, status: str, movie: dict[str, Any] | None) -> dict[str, Any]:
    movie = movie or {}
    return drop_none(
        {
            "rank": item.rank,
            "title": movie.get("title") or item.title,
            "year": movie.get("year") or item.year,
            "status": status,
            "monitored": movie.get("monitored") if movie else None,
            "hasFile": movie.get("hasFile") if movie else None,
            **movie_ratings(movie),
            "imdbId": clean_imdb_id(movie.get("imdbId")) or item.imdb_id,
            "tmdbId": clean_tmdb_id(movie.get("tmdbId")) or item.tmdb_id,
            "movieId": library_id(movie) if movie else None,
        }
    )


async def compare_movies(
    client: ArrClient,
    wanted: list[Wanted],
    *,
    lookup_limit: int,
    missing_only: bool = False,
) -> dict[str, Any]:
    """Match each wanted movie to the library. Returns a summary and one row per movie.

    Status is have (in the library with a file), wanted (monitored, no file),
    unmonitored (no file, not monitored), excluded (on the import list
    exclusions) or notInLibrary.
    """
    library_payload, (exclusions, exclusions_checked) = await asyncio.gather(
        client.get("/movie", timeout=LIBRARY_TIMEOUT), _exclusions(client)
    )
    library = as_dicts(library_payload, "Movies")
    by_tmdb: dict[int, dict[str, Any]] = {}
    by_imdb: dict[str, dict[str, Any]] = {}
    for movie in library:
        tmdb = clean_tmdb_id(movie.get("tmdbId"))
        imdb = clean_imdb_id(movie.get("imdbId"))
        if tmdb is not None:
            by_tmdb[tmdb] = movie
        if imdb is not None:
            by_imdb[imdb] = movie

    def find(item: Wanted) -> dict[str, Any] | None:
        if item.tmdb_id is not None and item.tmdb_id in by_tmdb:
            return by_tmdb[item.tmdb_id]
        if item.imdb_id is not None and item.imdb_id in by_imdb:
            return by_imdb[item.imdb_id]
        return None

    matched = [(item, find(item)) for item in wanted]

    # Fill in titles (and tmdb ids, which exclusions need) for movies not in the library.
    needs_lookup = [
        item
        for item, movie in matched
        if movie is None and (item.title is None or item.tmdb_id is None)
    ]
    looked_up = needs_lookup[: max(lookup_limit, 0)]
    if looked_up:
        gate = asyncio.Semaphore(LOOKUP_CONCURRENCY)
        await asyncio.gather(*(_lookup(client, item, gate) for item in looked_up))

    rows: list[dict[str, Any]] = []
    counts = {HAVE: 0, WANTED: 0, UNMONITORED: 0, EXCLUDED: 0, NOT_IN_LIBRARY: 0}
    for item, movie in matched:
        if movie is not None:
            status = _status(movie)
        elif item.tmdb_id is not None and item.tmdb_id in exclusions:
            status = EXCLUDED
            excluded = exclusions[item.tmdb_id]
            item.title = item.title or excluded.get("movieTitle") or excluded.get("title")
            item.year = item.year or excluded.get("movieYear") or excluded.get("year")
        else:
            status = NOT_IN_LIBRARY
        counts[status] += 1
        if missing_only and status != NOT_IN_LIBRARY:
            continue
        rows.append(_row(item, status, movie))

    summary: dict[str, Any] = {
        "checked": len(wanted),
        "inLibrary": counts[HAVE] + counts[WANTED] + counts[UNMONITORED],
        "have": counts[HAVE],
        "wanted": counts[WANTED],
        "unmonitored": counts[UNMONITORED],
        "excluded": counts[EXCLUDED],
        "notInLibrary": counts[NOT_IN_LIBRARY],
        "exclusionsChecked": exclusions_checked,
    }
    skipped = len(needs_lookup) - len(looked_up)
    if skipped > 0:
        summary["titlesNotLookedUp"] = skipped
    return {"summary": summary, "rows": rows}
