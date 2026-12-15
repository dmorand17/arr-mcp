"""MDBList tools: find a public movie list and compare it with the Radarr library.

IMDb and Rotten Tomatoes have no public API. MDBList (https://mdblist.com)
mirrors their top lists, and many others, with IMDb and TMDb ids, behind a free
API key. The key comes from MDBLIST_API_KEY. Without it the tools stay
registered and answer with a message saying how to set it up. They are
registered with the Radarr tools, since lists are compared with the movie library.
"""

from __future__ import annotations

import re
from typing import Any
from urllib.parse import urlsplit

import httpx
from fastmcp import FastMCP
from fastmcp.exceptions import ToolError

from arr_mcp.api import READ
from arr_mcp.client import ArrClient
from arr_mcp.compare import Wanted, clean_imdb_id, clean_tmdb_id, compare_movies
from arr_mcp.formatting import clamp_int, drop_none, table_rows

MDBLIST_URL = "https://api.mdblist.com"
PAGE_SIZE = 250
MAX_ITEMS = 1000
_NAME = re.compile(r"^[A-Za-z0-9_.-]{1,100}$")
_NO_KEY = (
    "MDBList is not set up. Get a free API key at https://mdblist.com (sign in, "
    "then Preferences, API Key), set MDBLIST_API_KEY for arr-mcp and restart it."
)


class MdblistClient:
    """Call the MDBList API. The key is sent as the apikey parameter and never logged here."""

    def __init__(self, api_key: str | None, timeout: float, base_url: str = MDBLIST_URL) -> None:
        self._api_key = api_key
        self._timeout = timeout
        self.base_url = base_url.rstrip("/")

    def __repr__(self) -> str:
        return (
            f"MdblistClient(base_url={self.base_url!r}, key={'set' if self._api_key else 'unset'})"
        )

    @property
    def configured(self) -> bool:
        return bool(self._api_key)

    def _redact(self, text: str) -> str:
        if self._api_key:
            text = text.replace(self._api_key, "[redacted]")
        return text

    async def get(
        self, path: str, params: dict[str, Any] | None = None
    ) -> tuple[Any, httpx.Headers]:
        if not self._api_key:
            raise ToolError(_NO_KEY)
        query = {**(params or {}), "apikey": self._api_key}
        try:
            async with httpx.AsyncClient(
                timeout=self._timeout,
                follow_redirects=False,
                headers={"Accept": "application/json"},
            ) as http:
                response = await http.get(f"{self.base_url}{path}", params=query)
        except httpx.TimeoutException:
            raise ToolError("MDBList timed out") from None
        except httpx.HTTPError:
            raise ToolError("Could not reach MDBList") from None
        status = response.status_code
        if status in (401, 403):
            raise ToolError("MDBList rejected the API key. Check MDBLIST_API_KEY.")
        if status == 404:
            raise ToolError("MDBList has no such list. Check the list name or id.")
        if status == 429:
            raise ToolError("MDBList's request limit for this API key is used up. Try again later.")
        if status >= 300:
            detail = ""
            try:
                body = response.json()
                if isinstance(body, dict):
                    detail = str(body.get("error") or body.get("detail") or "")
            except Exception:
                detail = ""
            detail = self._redact(detail.strip())[:300] or f"HTTP {status}"
            raise ToolError(f"MDBList returned HTTP {status}: {detail}")
        try:
            return response.json(), response.headers
        except Exception:
            raise ToolError("MDBList returned a non-JSON response") from None


def list_path(ref: str) -> tuple[str, str]:
    """API path for a list's items, and the label to report.

    Accepts a mdblist.com list URL, user/slug, or a numeric list id.
    """
    raw = (ref or "").strip()
    if not raw:
        raise ToolError("list_ref is required")
    if raw.isdigit():
        return f"/lists/{int(raw)}/items", raw
    parts = urlsplit(raw)
    if parts.scheme:
        host = (parts.hostname or "").lower()
        if parts.scheme not in {"http", "https"} or host not in {"mdblist.com", "www.mdblist.com"}:
            raise ToolError("list_ref must be a mdblist.com list URL, user/slug, or a list id")
        segments = [part for part in parts.path.split("/") if part]
        if len(segments) < 3 or segments[0] != "lists":
            raise ToolError("A list URL looks like https://mdblist.com/lists/user/list-name")
        segments = segments[1:]
    else:
        segments = [part for part in raw.split("/") if part]
    if len(segments) == 3 and segments[1] == "external":
        raise ToolError(
            "External lists can't be read here yet. Use a list made on mdblist.com, "
            "for example one from mdblist_find_lists."
        )
    if len(segments) != 2 or not all(_NAME.match(part) for part in segments):
        raise ToolError("list_ref must be a mdblist.com list URL, user/slug, or a list id")
    user, slug = segments
    return f"/lists/{user}/{slug}/items", f"{user}/{slug}"


def _year(raw: dict[str, Any]) -> int | None:
    for key in ("release_year", "year"):
        value = raw.get(key)
        if isinstance(value, int) and value > 0:
            return value
        if isinstance(value, str) and value.strip().isdigit():
            return int(value.strip())
    return None


def _ids(raw: dict[str, Any]) -> tuple[str | None, int | None]:
    ids = raw.get("ids") if isinstance(raw.get("ids"), dict) else {}
    imdb = clean_imdb_id(raw.get("imdb_id")) or clean_imdb_id(ids.get("imdb"))
    # In list items, MDBList's own id field is the TMDb id.
    tmdb = (
        clean_tmdb_id(raw.get("tmdb_id"))
        or clean_tmdb_id(ids.get("tmdb"))
        or clean_tmdb_id(raw.get("id"))
    )
    return imdb, tmdb


def _split_items(payload: Any) -> tuple[list[dict[str, Any]], int]:
    """Movie items and the number of shows in one page of list items."""
    if isinstance(payload, dict):
        movies = payload.get("movies") or []
        shows = payload.get("shows") or []
        return (
            [item for item in movies if isinstance(item, dict)],
            len(shows) if isinstance(shows, list) else 0,
        )
    if isinstance(payload, list):
        items = [item for item in payload if isinstance(item, dict)]
        movies = [item for item in items if item.get("mediatype") in (None, "movie")]
        return movies, len(items) - len(movies)
    raise ToolError("MDBList list response was not a list")


async def fetch_list_movies(
    mdb: MdblistClient, path: str, limit: int
) -> tuple[list[Wanted], int, bool]:
    """Movies on a list in list order, the number of shows skipped, and whether it was cut."""
    movies: list[Wanted] = []
    seen: set[str] = set()
    shows = 0
    offset = 0
    more = True
    while more and len(movies) < limit:
        payload, headers = await mdb.get(path, params={"limit": PAGE_SIZE, "offset": offset})
        page, page_shows = _split_items(payload)
        shows += page_shows
        fresh = 0
        for raw in page:
            imdb, tmdb = _ids(raw)
            if imdb is None and tmdb is None:
                continue
            item = Wanted(
                imdb_id=imdb,
                tmdb_id=tmdb,
                title=raw.get("title") if isinstance(raw.get("title"), str) else None,
                year=_year(raw),
                rank=raw.get("rank") if isinstance(raw.get("rank"), int) else None,
            )
            if item.key() in seen:
                continue
            seen.add(item.key())
            fresh += 1
            movies.append(item)
        returned = len(page) + page_shows
        has_more = headers.get("x-has-more")
        if has_more is not None:
            more = has_more.strip().lower() == "true"
        else:
            more = returned >= PAGE_SIZE
        if fresh == 0:
            # Nothing new on this page: the list is done, or the server ignored offset.
            more = False
        offset += returned
    truncated = len(movies) > limit or (more and len(movies) >= limit)
    return movies[:limit], shows, truncated


def _list_card(raw: dict[str, Any]) -> dict[str, Any]:
    user = raw.get("user_name") or raw.get("username")
    slug = raw.get("slug")
    ref = f"{user}/{slug}" if isinstance(user, str) and isinstance(slug, str) else None
    return drop_none(
        {
            "name": raw.get("name"),
            "owner": user,
            "mediatype": raw.get("mediatype"),
            "items": raw.get("items"),
            "likes": raw.get("likes"),
            "list": ref or raw.get("id"),
            "id": raw.get("id"),
        }
    )


def register_mdblist(mcp: FastMCP, mdb: MdblistClient, radarr: ArrClient) -> None:
    @mcp.tool(annotations=READ)
    async def mdblist_find_lists(
        query: str | None = None, limit: int | None = None
    ) -> dict[str, Any]:
        """Read-only. Find public MDBList lists, such as IMDb Top 250 or Rotten Tomatoes lists.

        With a query, searches list names, for example "imdb top 250",
        "rotten tomatoes" or "metacritic". Without one, returns MDBList's most
        liked lists. Pass a row's list value to mdblist_list_movies. Needs
        MDBLIST_API_KEY.

        Args:
            query: Words in the list name.
            limit: Most lists to return. Default 20, at most 50.
        """
        capped = clamp_int(limit, default=20, upper=50, label="limit")
        if query and query.strip():
            payload, _ = await mdb.get("/lists/search", params={"query": query.strip()})
        else:
            payload, _ = await mdb.get("/lists/top")
        if isinstance(payload, dict):
            payload = payload.get("lists") or payload.get("results") or []
        if not isinstance(payload, list):
            raise ToolError("MDBList list search response was not a list")
        found = [item for item in payload if isinstance(item, dict)]
        page = found[:capped]
        return {
            "query": (query or "").strip() or None,
            "matched": len(found),
            "returned": len(page),
            "truncated": len(page) < len(found),
            "lists": table_rows([_list_card(item) for item in page]),
        }

    @mcp.tool(annotations=READ)
    async def mdblist_list_movies(
        list_ref: str,
        limit: int | None = None,
        compare_radarr: bool = True,
        missing_only: bool = False,
    ) -> dict[str, Any]:
        """Read-only. Movies on an MDBList list, in list order, checked against Radarr.

        list_ref is a mdblist.com list URL such as
        https://mdblist.com/lists/user/list-name, the user/list-name part, or a
        list id from mdblist_find_lists. Each row has the list rank, title,
        year and IMDb and TMDb ids. With compare_radarr (the default), each row
        also has a Radarr status: have, wanted, unmonitored, excluded or
        notInLibrary, and the summary counts them. missing_only keeps just the
        movies not in Radarr and not excluded: the gaps to add. Shows on the
        list are skipped and counted. Needs MDBLIST_API_KEY.

        Args:
            list_ref: List URL, user/slug, or list id.
            limit: Most movies to read from the list. Default 250, at most 1000.
            compare_radarr: Check each movie against the Radarr library.
            missing_only: Return only movies not in Radarr. Implies compare_radarr.
        """
        capped = clamp_int(limit, default=250, upper=MAX_ITEMS, label="limit")
        path, label = list_path(list_ref)
        compare = compare_radarr or missing_only
        movies, shows, truncated = await fetch_list_movies(mdb, path, capped)
        result: dict[str, Any] = {
            "list": label,
            "moviesRead": len(movies),
            "showsSkipped": shows,
            "truncated": truncated,
        }
        if not compare:
            rows = [
                drop_none(
                    {
                        "rank": item.rank,
                        "title": item.title,
                        "year": item.year,
                        "imdbId": item.imdb_id,
                        "tmdbId": item.tmdb_id,
                    }
                )
                for item in movies
            ]
            return {**result, "returned": len(rows), "movies": table_rows(rows)}
        compared = await compare_movies(radarr, movies, lookup_limit=25, missing_only=missing_only)
        return {
            **result,
            "summary": compared["summary"],
            "returned": len(compared["rows"]),
            "movies": table_rows(compared["rows"]),
        }
