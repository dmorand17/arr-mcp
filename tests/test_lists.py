"""radarr_check_movies and the MDBList list tools, with Radarr and MDBList mocked."""

from __future__ import annotations

import httpx
import pytest
import respx
from fastmcp import Client

from arr_mcp.config import load_settings
from arr_mcp.mdblist import MDBLIST_URL, list_path
from tests.helpers import RADARR_KEY, RADARR_URL, server_for, tool_data

API = f"{RADARR_URL}/api/v3"
MDB_KEY = "mdblist-test-api-key-0123"

LIBRARY = [
    {
        "id": 1,
        "title": "The Shawshank Redemption",
        "year": 1994,
        "tmdbId": 278,
        "imdbId": "tt0111161",
        "monitored": True,
        "hasFile": True,
        "ratings": {
            "imdb": {"votes": 3000000, "value": 9.3, "type": "user"},
            "rottenTomatoes": {"votes": 0, "value": 89, "type": "user"},
        },
    },
    {
        "id": 2,
        "title": "The Godfather",
        "year": 1972,
        "tmdbId": 238,
        "imdbId": "tt0068646",
        "monitored": True,
        "hasFile": False,
    },
    {
        "id": 3,
        "title": "12 Angry Men",
        "year": 1957,
        "tmdbId": 389,
        "imdbId": "tt0050083",
        "monitored": False,
        "hasFile": False,
    },
]
EXCLUSIONS = [{"id": 9, "tmdbId": 155, "movieTitle": "The Dark Knight", "movieYear": 2008}]


def _radarr_server(**overrides):
    return server_for(sonarr=None, **overrides)


def _mock_library(router, exclusions=EXCLUSIONS):
    router.get(f"{API}/movie").mock(return_value=httpx.Response(200, json=LIBRARY))
    if exclusions is None:
        router.get(f"{API}/exclusions").mock(return_value=httpx.Response(404, json={}))
        router.get(f"{API}/exclusions/paged").mock(return_value=httpx.Response(404, json={}))
    else:
        router.get(f"{API}/exclusions").mock(return_value=httpx.Response(200, json=exclusions))


def _lookup(request: httpx.Request) -> httpx.Response:
    term = request.url.params.get("term")
    known = {
        "imdb:tt0468569": {"title": "The Dark Knight", "year": 2008, "tmdbId": 155},
        "imdb:tt0167260": {
            "title": "The Return of the King",
            "year": 2003,
            "tmdbId": 122,
            "imdbId": "tt0167260",
        },
        "tmdb:424": {"title": "Schindler's List", "year": 1993, "tmdbId": 424},
    }
    hit = known.get(term)
    if hit and term.startswith("imdb:"):
        hit = {**hit, "imdbId": term.removeprefix("imdb:")}
    return httpx.Response(200, json=[hit] if hit else [])


async def test_check_movies_reports_each_status_once_per_id():
    with respx.mock() as router:
        _mock_library(router)
        lookup = router.get(f"{API}/movie/lookup").mock(side_effect=_lookup)
        async with Client(_radarr_server()) as client:
            data = await tool_data(
                client,
                "radarr_check_movies",
                {
                    "imdb_ids": ["tt0111161", "TT0068646", "tt0468569", "tt0167260", "tt0111161"],
                    "tmdb_ids": [389, 424],
                },
            )
    rows = {row["title"]: row for row in data["movies"]}
    assert rows["The Shawshank Redemption"]["status"] == "have"
    assert rows["The Godfather"]["status"] == "wanted"
    assert rows["12 Angry Men"]["status"] == "unmonitored"
    assert rows["The Dark Knight"]["status"] == "excluded"
    assert rows["The Return of the King"]["status"] == "notInLibrary"
    assert rows["Schindler's List"]["status"] == "notInLibrary"
    assert rows["The Godfather"]["movieId"] == 2
    assert rows["The Shawshank Redemption"]["rtScore"] == 89
    assert rows["The Shawshank Redemption"]["imdbRating"] == 9.3
    assert rows["The Godfather"]["rtScore"] is None
    assert [row["#"] for row in data["movies"]] == list(range(1, 7))
    assert set(data["movies"][0]) == set(data["movies"][-1])
    assert data["summary"] == {
        "checked": 6,
        "inLibrary": 3,
        "have": 1,
        "wanted": 1,
        "unmonitored": 1,
        "excluded": 1,
        "notInLibrary": 2,
        "exclusionsChecked": True,
    }
    # Only movies outside the library are looked up.
    assert lookup.call_count == 3


async def test_check_movies_missing_only_and_no_lookups():
    with respx.mock(assert_all_called=False) as router:
        _mock_library(router, exclusions=None)
        lookup = router.get(f"{API}/movie/lookup").mock(side_effect=_lookup)
        async with Client(_radarr_server()) as client:
            data = await tool_data(
                client,
                "radarr_check_movies",
                {
                    "imdb_ids": ["tt0111161", "tt0468569"],
                    "missing_only": True,
                    "lookup_titles": False,
                },
            )
    assert lookup.call_count == 0
    assert data["returned"] == 1
    assert data["movies"][0]["imdbId"] == "tt0468569"
    assert data["movies"][0]["status"] == "notInLibrary"
    assert data["summary"]["exclusionsChecked"] is False
    assert data["summary"]["titlesNotLookedUp"] == 1


async def test_check_movies_reads_paged_exclusions_on_newer_radarr():
    with respx.mock() as router:
        router.get(f"{API}/movie").mock(return_value=httpx.Response(200, json=LIBRARY))
        router.get(f"{API}/exclusions").mock(return_value=httpx.Response(404, json={}))
        router.get(f"{API}/exclusions/paged").mock(
            return_value=httpx.Response(
                200, json={"page": 1, "pageSize": 10000, "totalRecords": 1, "records": EXCLUSIONS}
            )
        )
        router.get(f"{API}/movie/lookup").mock(return_value=httpx.Response(200, json=[]))
        async with Client(_radarr_server()) as client:
            data = await tool_data(client, "radarr_check_movies", {"tmdb_ids": [155]})
    assert data["movies"][0]["status"] == "excluded"
    assert data["movies"][0]["title"] == "The Dark Knight"


async def test_check_movies_rejects_bad_ids():
    async with Client(_radarr_server()) as client:
        result = await client.call_tool(
            "radarr_check_movies", {"imdb_ids": ["0111161"]}, raise_on_error=False
        )
        assert result.is_error
        assert "tt0113277" in result.content[0].text
        empty = await client.call_tool("radarr_check_movies", {}, raise_on_error=False)
        assert empty.is_error


async def test_mdblist_tools_explain_a_missing_key():
    async with Client(_radarr_server()) as client:
        tools = {tool.name: tool for tool in await client.list_tools()}
        assert tools["mdblist_list_movies"].description.startswith("Read-only.")
        assert tools["mdblist_find_lists"].annotations.read_only_hint is True
        assert tools["radarr_check_movies"].description.startswith("Read-only.")
        result = await client.call_tool(
            "mdblist_find_lists", {"query": "imdb top 250"}, raise_on_error=False
        )
    assert result.is_error
    assert "MDBLIST_API_KEY" in result.content[0].text


async def test_mdblist_find_lists_search_and_top():
    with respx.mock() as router:
        search = router.get(f"{MDBLIST_URL}/lists/search").mock(
            return_value=httpx.Response(
                200,
                json=[
                    {
                        "id": 2194,
                        "name": "IMDb Top 250",
                        "slug": "imdb-top-250",
                        "user_name": "someuser",
                        "mediatype": "movie",
                        "items": 250,
                        "likes": 900,
                    }
                ],
            )
        )
        router.get(f"{MDBLIST_URL}/lists/top").mock(
            return_value=httpx.Response(
                200, json=[{"id": 1, "name": "Top", "slug": "top", "user_name": "a"}]
            )
        )
        async with Client(_radarr_server(mdblist_api_key=MDB_KEY)) as client:
            found = await tool_data(client, "mdblist_find_lists", {"query": " imdb top 250 "})
            top = await tool_data(client, "mdblist_find_lists")
    assert search.calls[0].request.url.params["query"] == "imdb top 250"
    assert search.calls[0].request.url.params["apikey"] == MDB_KEY
    assert found["lists"][0]["list"] == "someuser/imdb-top-250"
    assert found["lists"][0]["#"] == 1
    assert top["lists"][0]["name"] == "Top"


def _list_pages(request: httpx.Request) -> httpx.Response:
    offset = int(request.url.params.get("offset", "0"))
    if offset == 0:
        movies = [
            {
                "id": 278,
                "rank": 1,
                "title": "The Shawshank Redemption",
                "imdb_id": "tt0111161",
                "release_year": 1994,
                "mediatype": "movie",
            },
            {
                "id": 155,
                "rank": 2,
                "title": "The Dark Knight",
                "imdb_id": "tt0468569",
                "release_year": 2008,
                "mediatype": "movie",
            },
            {
                "id": 424,
                "rank": 3,
                "title": "Schindler's List",
                "imdb_id": "tt0108052",
                "release_year": 1993,
                "mediatype": "movie",
            },
        ]
        body = {"movies": movies, "shows": [{"id": 1, "title": "A Show", "mediatype": "show"}]}
        return httpx.Response(200, json=body, headers={"X-Has-More": "true"})
    movies = [
        {
            "id": 238,
            "rank": 4,
            "title": "The Godfather",
            "imdb_id": "tt0068646",
            "release_year": 1972,
            "mediatype": "movie",
        },
    ]
    return httpx.Response(
        200, json={"movies": movies, "shows": []}, headers={"X-Has-More": "false"}
    )


async def test_mdblist_list_movies_compares_with_radarr():
    with respx.mock(assert_all_called=False) as router:
        _mock_library(router)
        router.get(f"{API}/movie/lookup").mock(side_effect=_lookup)
        items = router.get(f"{MDBLIST_URL}/lists/someuser/imdb-top-250/items").mock(
            side_effect=_list_pages
        )
        async with Client(_radarr_server(mdblist_api_key=MDB_KEY)) as client:
            data = await tool_data(
                client,
                "mdblist_list_movies",
                {"list_ref": "https://mdblist.com/lists/someuser/imdb-top-250/"},
            )
            gaps = await tool_data(
                client,
                "mdblist_list_movies",
                {"list_ref": "someuser/imdb-top-250", "missing_only": True},
            )
    assert items.call_count == 4
    assert data["list"] == "someuser/imdb-top-250"
    assert data["moviesRead"] == 4
    assert data["showsSkipped"] == 1
    assert data["truncated"] is False
    assert [row["rank"] for row in data["movies"]] == [1, 2, 3, 4]
    statuses = {row["title"]: row["status"] for row in data["movies"]}
    assert statuses == {
        "The Shawshank Redemption": "have",
        "The Dark Knight": "excluded",
        "Schindler's List": "notInLibrary",
        "The Godfather": "wanted",
    }
    assert data["summary"]["notInLibrary"] == 1
    assert [row["title"] for row in gaps["movies"]] == ["Schindler's List"]
    assert gaps["summary"]["checked"] == 4


async def test_mdblist_list_movies_alone_with_a_limit():
    def bare_list(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json=[
                {"id": 278, "rank": 1, "title": "A", "imdb_id": "tt0111161", "mediatype": "movie"},
                {"id": 2, "rank": 2, "title": "B", "imdb_id": "tt0000002", "mediatype": "movie"},
                {"id": 3, "rank": 3, "title": "C", "imdb_id": "tt0000003", "mediatype": "movie"},
            ],
        )

    with respx.mock(assert_all_called=False) as router:
        router.get(f"{MDBLIST_URL}/lists/77/items").mock(side_effect=bare_list)
        movies = router.get(f"{API}/movie")
        async with Client(_radarr_server(mdblist_api_key=MDB_KEY)) as client:
            data = await tool_data(
                client,
                "mdblist_list_movies",
                {"list_ref": "77", "limit": 2, "compare_radarr": False},
            )
    assert data["moviesRead"] == 2
    assert data["truncated"] is True
    assert "summary" not in data
    assert [row["title"] for row in data["movies"]] == ["A", "B"]
    assert movies.call_count == 0


async def test_mdblist_tools_come_with_radarr_only():
    async with Client(server_for(radarr=None)) as client:
        names = {tool.name for tool in await client.list_tools()}
    assert not any(name.startswith("mdblist_") for name in names)


async def test_mdblist_bad_key_is_named_and_never_echoed():
    with respx.mock() as router:
        router.get(f"{MDBLIST_URL}/lists/search").mock(
            return_value=httpx.Response(403, json={"error": f"bad key {MDB_KEY}"})
        )
        router.get(f"{MDBLIST_URL}/lists/top").mock(
            return_value=httpx.Response(500, json={"error": f"oops {MDB_KEY}"})
        )
        async with Client(_radarr_server(mdblist_api_key=MDB_KEY)) as client:
            rejected = await client.call_tool(
                "mdblist_find_lists", {"query": "x"}, raise_on_error=False
            )
            failed = await client.call_tool("mdblist_find_lists", {}, raise_on_error=False)
    assert rejected.is_error
    assert "MDBLIST_API_KEY" in rejected.content[0].text
    assert failed.is_error
    for result in (rejected, failed):
        assert MDB_KEY not in result.content[0].text


@pytest.mark.parametrize(
    ("ref", "path"),
    [
        ("https://mdblist.com/lists/user/top-250", "/lists/user/top-250/items"),
        ("https://www.mdblist.com/lists/user/top-250?sort=rank", "/lists/user/top-250/items"),
        ("user/top-250", "/lists/user/top-250/items"),
        ("1234", "/lists/1234/items"),
    ],
)
def test_list_path_accepts_urls_slugs_and_ids(ref, path):
    assert list_path(ref)[0] == path


@pytest.mark.parametrize(
    "ref",
    [
        "",
        "https://example.com/lists/user/top",
        "https://mdblist.com/lists/user/external/2868",
        "user/../../admin",
        "user/slug/extra",
        "ftp://mdblist.com/lists/a/b",
    ],
)
def test_list_path_rejects_other_input(ref):
    from fastmcp.exceptions import ToolError

    with pytest.raises(ToolError):
        list_path(ref)


def test_mdblist_key_is_loaded_and_redacted(monkeypatch):
    for name in ("SONARR_URL", "SONARR_API_KEY", "MCP_OAUTH_PROVIDER", "MCP_TRANSPORT"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("RADARR_URL", RADARR_URL)
    monkeypatch.setenv("RADARR_API_KEY", RADARR_KEY)
    monkeypatch.setenv("MDBLIST_API_KEY", MDB_KEY)
    settings = load_settings()
    assert settings.mdblist_api_key == MDB_KEY
    assert MDB_KEY in settings.secret_values()
    assert MDB_KEY not in repr(settings)
    assert "mdblist=set" in repr(settings)
