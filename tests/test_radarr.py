import json

import httpx
import respx
from fastmcp import Client

from tests.helpers import RADARR_KEY, RADARR_URL, server_for, tool_data

API = f"{RADARR_URL}/api/v3"
PROFILES = [{"id": 1, "name": "Any"}, {"id": 4, "name": "HD-1080p"}]
FOLDERS = [{"id": 1, "path": "/movies", "accessible": True, "freeSpace": 20}]


def _server():
    return server_for(sonarr=None)


async def test_only_radarr_tools_are_registered():
    async with Client(_server()) as client:
        names = {tool.name for tool in await client.list_tools()}
    assert "radarr_add_movie" in names
    assert "radarr_search" in names
    assert not any(name.startswith("sonarr_") for name in names)
    async with Client(_server()) as client:
        tools = {tool.name: tool for tool in await client.list_tools()}
    assert tools["radarr_add_movie"].description.startswith("WRITE:")
    assert tools["radarr_search"].description.startswith("WRITE:")
    assert tools["radarr_status"].annotations.read_only_hint is True


async def test_library_lookup_queue_missing_calendar_and_status():
    with respx.mock() as router:
        router.get(f"{API}/movie").mock(
            return_value=httpx.Response(
                200,
                json=[
                    {
                        "id": 3,
                        "title": "The Matrix",
                        "year": 1999,
                        "tmdbId": 603,
                        "status": "released",
                        "monitored": True,
                        "hasFile": True,
                        "sizeOnDisk": 2 * 1024**3,
                        "path": "/movies/The Matrix (1999)",
                        "qualityProfileId": 4,
                        "movieFile": {"quality": {"quality": {"name": "Bluray-1080p"}}},
                        "overview": "UNIQUE_MOVIE_OVERVIEW",
                    }
                ],
            )
        )
        router.get(f"{API}/movie/lookup").mock(
            return_value=httpx.Response(
                200,
                json=[
                    {
                        "title": "Heat",
                        "year": 1995,
                        "tmdbId": 949,
                        "imdbId": "tt0113277",
                        "status": "released",
                    }
                ],
            )
        )
        router.get(f"{API}/qualityprofile").mock(return_value=httpx.Response(200, json=PROFILES))
        router.get(f"{API}/rootfolder").mock(return_value=httpx.Response(200, json=FOLDERS))
        router.get(f"{API}/queue").mock(
            return_value=httpx.Response(
                200,
                json={
                    "page": 1,
                    "pageSize": 20,
                    "totalRecords": 1,
                    "records": [
                        {
                            "id": 8,
                            "movieId": 3,
                            "title": "The.Matrix.1999",
                            "status": "downloading",
                            "size": 200,
                            "sizeleft": 100,
                            "indexer": "DO-NOT-LEAK-INDEXER",
                            "movie": {"id": 3, "title": "The Matrix"},
                        }
                    ],
                },
            )
        )
        router.get(f"{API}/wanted/missing").mock(
            return_value=httpx.Response(
                200,
                json={
                    "page": 1,
                    "pageSize": 20,
                    "totalRecords": 1,
                    "records": [
                        {"id": 4, "title": "Heat", "year": 1995, "tmdbId": 949, "hasFile": False}
                    ],
                },
            )
        )
        router.get(f"{API}/calendar").mock(
            return_value=httpx.Response(
                200,
                json=[
                    {
                        "id": 4,
                        "title": "Heat",
                        "year": 1995,
                        "tmdbId": 949,
                        "digitalRelease": "1996-01-01",
                    }
                ],
            )
        )
        router.get(f"{API}/system/status").mock(
            return_value=httpx.Response(
                200, json={"appName": "Radarr", "version": "5.17.0", "osName": "linux"}
            )
        )
        router.get(f"{API}/health").mock(return_value=httpx.Response(200, json=[]))
        async with Client(_server()) as client:
            movies = await tool_data(client, "radarr_list_movies", {"query": "matrix"})
            lookup = await tool_data(client, "radarr_lookup_movie", {"term": "heat"})
            queue = await tool_data(client, "radarr_queue")
            missing = await tool_data(client, "radarr_missing")
            calendar = await tool_data(
                client, "radarr_calendar", {"start": "1996-01-01", "end": "1996-02-01"}
            )
            status = await tool_data(client, "radarr_status")
            profiles = await tool_data(client, "radarr_list_quality_profiles")
            folders = await tool_data(client, "radarr_list_root_folders")
        calls = list(router.calls)

    assert movies["movies"][0]["tmdbId"] == 603
    assert movies["movies"][0]["quality"] == "Bluray-1080p"
    assert "UNIQUE_MOVIE_OVERVIEW" not in json.dumps(movies)
    assert lookup["results"][0]["inLibrary"] is False
    assert lookup["results"][0]["tmdbId"] == 949
    assert "DO-NOT-LEAK-INDEXER" not in json.dumps(queue)
    assert queue["records"][0]["title"] == "The Matrix"
    assert missing["movies"][0]["tmdbId"] == 949
    assert calendar["movies"][0]["digitalRelease"] == "1996-01-01"
    assert status["healthy"] is True
    assert profiles["profiles"][0]["name"] == "Any"
    assert folders["rootFolders"][0]["path"] == "/movies"
    for call in calls:
        assert call.request.headers["X-Api-Key"] == RADARR_KEY


async def test_add_movie_and_search():
    with respx.mock() as router:
        router.get(f"{API}/movie/lookup").mock(
            return_value=httpx.Response(200, json=[{"title": "Heat", "year": 1995, "tmdbId": 949}])
        )
        router.get(f"{API}/qualityprofile").mock(return_value=httpx.Response(200, json=PROFILES))
        router.get(f"{API}/rootfolder").mock(return_value=httpx.Response(200, json=FOLDERS))
        posted = router.post(f"{API}/movie").mock(
            return_value=httpx.Response(
                201, json={"id": 15, "title": "Heat", "year": 1995, "path": "/movies/Heat (1995)"}
            )
        )
        command = router.post(f"{API}/command").mock(
            return_value=httpx.Response(
                201, json={"id": 6, "name": "MoviesSearch", "status": "queued"}
            )
        )
        async with Client(_server()) as client:
            added = await tool_data(
                client, "radarr_add_movie", {"tmdb_id": 949, "search_for_movie": True}
            )
            queued = await tool_data(client, "radarr_search", {"movie_id": 15})
    body = json.loads(posted.calls[0].request.content)
    assert body["tmdbId"] == 949
    assert body["year"] == 1995
    assert body["qualityProfileId"] == 4
    assert body["rootFolderPath"] == "/movies"
    assert body["addOptions"] == {"searchForMovie": True}
    assert body["minimumAvailability"] == "released"
    assert added["added"] is True
    assert added["minimumAvailability"] == "released"
    assert added["searchForMovie"] is True
    assert json.loads(command.calls[0].request.content) == {
        "name": "MoviesSearch",
        "movieIds": [15],
    }
    assert queued["movieId"] == 15


async def test_existing_movie_is_not_posted_again():
    with respx.mock(assert_all_called=False) as router:
        router.get(f"{API}/movie/lookup").mock(
            return_value=httpx.Response(
                200, json=[{"id": 3, "title": "The Matrix", "tmdbId": 603, "year": 1999}]
            )
        )
        posted = router.post(f"{API}/movie").mock(return_value=httpx.Response(500))
        async with Client(_server()) as client:
            added = await tool_data(client, "radarr_add_movie", {"tmdb_id": 603})
    assert posted.called is False
    assert added == {
        "added": False,
        "alreadyInLibrary": True,
        "id": 3,
        "title": "The Matrix",
        "year": 1999,
        "tmdbId": 603,
    }


async def test_add_movie_by_imdb_id_with_availability():
    with respx.mock() as router:
        lookup = router.get(f"{API}/movie/lookup").mock(
            return_value=httpx.Response(
                200,
                json=[{"title": "Heat", "year": 1995, "tmdbId": 949, "imdbId": "tt0113277"}],
            )
        )
        router.get(f"{API}/qualityprofile").mock(return_value=httpx.Response(200, json=PROFILES))
        router.get(f"{API}/rootfolder").mock(return_value=httpx.Response(200, json=FOLDERS))
        posted = router.post(f"{API}/movie").mock(
            return_value=httpx.Response(201, json={"id": 15, "title": "Heat", "year": 1995})
        )
        async with Client(_server()) as client:
            added = await tool_data(
                client,
                "radarr_add_movie",
                {
                    "imdb_id": "TT0113277",
                    "quality_profile_id": 1,
                    "minimum_availability": "inCinemas",
                    "monitored": False,
                },
            )
    assert lookup.calls[0].request.url.params["term"] == "imdb:tt0113277"
    body = json.loads(posted.calls[0].request.content)
    assert body["tmdbId"] == 949
    assert body["qualityProfileId"] == 1
    assert body["minimumAvailability"] == "inCinemas"
    assert body["monitored"] is False
    assert body["addOptions"] == {"searchForMovie": False}
    assert added["tmdbId"] == 949
    assert added["qualityProfileDefaulted"] is False


async def test_add_movie_rejects_bad_arguments_without_calling_radarr():
    with respx.mock(assert_all_called=False) as router:
        lookup = router.get(f"{API}/movie/lookup").mock(return_value=httpx.Response(200, json=[]))
        async with Client(_server()) as client:
            both = await client.call_tool(
                "radarr_add_movie", {"tmdb_id": 949, "imdb_id": "tt0113277"}, raise_on_error=False
            )
            neither = await client.call_tool("radarr_add_movie", {}, raise_on_error=False)
            bad_imdb = await client.call_tool(
                "radarr_add_movie", {"imdb_id": "heat"}, raise_on_error=False
            )
            bad_availability = await client.call_tool(
                "radarr_add_movie",
                {"tmdb_id": 949, "minimum_availability": "tba"},
                raise_on_error=False,
            )
    for result in (both, neither, bad_imdb, bad_availability):
        assert result.is_error
    assert "exactly one" in both.content[0].text
    assert "minimum_availability" in bad_availability.content[0].text
    assert lookup.called is False


async def test_add_movie_reports_a_copy_added_after_the_lookup():
    with respx.mock() as router:
        router.get(f"{API}/movie/lookup").mock(
            return_value=httpx.Response(200, json=[{"title": "Heat", "year": 1995, "tmdbId": 949}])
        )
        router.get(f"{API}/qualityprofile").mock(return_value=httpx.Response(200, json=PROFILES))
        router.get(f"{API}/rootfolder").mock(return_value=httpx.Response(200, json=FOLDERS))
        router.post(f"{API}/movie").mock(
            return_value=httpx.Response(
                400,
                json=[
                    {"propertyName": "TmdbId", "errorMessage": "This movie has already been added"}
                ],
            )
        )
        library = router.get(f"{API}/movie", params={"tmdbId": "949"}).mock(
            return_value=httpx.Response(
                200, json=[{"id": 21, "title": "Heat", "year": 1995, "tmdbId": 949}]
            )
        )
        async with Client(_server()) as client:
            added = await tool_data(client, "radarr_add_movie", {"tmdb_id": 949})
    assert library.called
    assert added == {
        "added": False,
        "alreadyInLibrary": True,
        "id": 21,
        "title": "Heat",
        "year": 1995,
        "tmdbId": 949,
    }


async def test_lookup_reads_a_bare_imdb_id_and_keeps_numeric_titles():
    with respx.mock() as router:
        lookup = router.get(f"{API}/movie/lookup").mock(return_value=httpx.Response(200, json=[]))
        async with Client(_server()) as client:
            await tool_data(client, "radarr_lookup_movie", {"term": " tt0113277 "})
            await tool_data(client, "radarr_lookup_movie", {"term": "1917"})
    terms = [call.request.url.params["term"] for call in lookup.calls]
    assert terms == ["imdb:tt0113277", "1917"]


async def test_list_movies_rows_share_one_set_of_columns():
    with respx.mock() as router:
        router.get(f"{API}/movie").mock(
            return_value=httpx.Response(
                200,
                json=[
                    {
                        "id": 3,
                        "title": "The Matrix",
                        "year": 1999,
                        "tmdbId": 603,
                        "hasFile": True,
                        "sizeOnDisk": 2 * 1024**3,
                        "movieFile": {"quality": {"quality": {"name": "Bluray-1080p"}}},
                    },
                    {"id": 4, "title": "Heat", "year": 1995, "tmdbId": 949, "hasFile": False},
                ],
            )
        )
        async with Client(_server()) as client:
            listed = await tool_data(client, "radarr_list_movies")
    matrix, heat = listed["movies"]
    assert list(matrix) == list(heat)
    assert list(matrix)[:2] == ["#", "title"]
    assert (matrix["#"], heat["#"]) == (1, 2)
    assert heat["quality"] is None
    assert heat["sizeGiB"] is None
    assert heat["tmdbId"] == 949
