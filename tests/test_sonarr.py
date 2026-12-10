import json

import httpx
import pytest
import respx
from fastmcp import Client

from tests.helpers import SONARR_KEY, SONARR_URL, server_for, tool_data

API = f"{SONARR_URL}/api/v3"
SERIES = [
    {
        "id": 1,
        "title": "Breaking Bad",
        "year": 2008,
        "tvdbId": 81189,
        "status": "ended",
        "monitored": True,
        "network": "AMC",
        "path": "/tv/Breaking Bad",
        "qualityProfileId": 4,
        "overview": "UNIQUE_OVERVIEW_TEXT",
        "statistics": {"episodeFileCount": 62, "episodeCount": 62, "percentOfEpisodes": 100},
    },
    {
        "id": 2,
        "title": "The Wire",
        "year": 2002,
        "tvdbId": 79126,
        "status": "ended",
        "monitored": True,
        "statistics": {},
    },
]
PROFILES = [{"id": 1, "name": "Any"}, {"id": 4, "name": "HD-1080p"}]
FOLDERS = [
    {"id": 1, "path": "/tv", "accessible": True, "freeSpace": 10},
    {"id": 2, "path": "/tank/tv", "accessible": True, "freeSpace": 80 * 1024**3},
]


def _server():
    return server_for(radarr=None)


async def test_registered_tools_mark_writes_and_skip_radarr():
    async with Client(_server()) as client:
        tools = await client.list_tools()
    names = {tool.name for tool in tools}
    assert names == {
        "sonarr_status",
        "sonarr_list_series",
        "sonarr_lookup_series",
        "sonarr_list_quality_profiles",
        "sonarr_list_root_folders",
        "sonarr_queue",
        "sonarr_missing",
        "sonarr_calendar",
        "sonarr_add_series",
        "sonarr_search",
    }
    by_name = {tool.name: tool for tool in tools}
    for name in ("sonarr_add_series", "sonarr_search"):
        assert by_name[name].description.startswith("WRITE:")
        assert by_name[name].annotations.read_only_hint is False
        assert by_name[name].annotations.destructive_hint is False
    assert by_name["sonarr_status"].description.startswith("Read-only")
    assert by_name["sonarr_status"].annotations.read_only_hint is True


async def test_library_lookup_queue_missing_calendar_and_status():
    with respx.mock() as router:
        router.get(f"{API}/series").mock(return_value=httpx.Response(200, json=SERIES))
        router.get(f"{API}/series/lookup").mock(
            return_value=httpx.Response(
                200,
                json=[
                    {
                        "title": "Breaking Bad",
                        "year": 2008,
                        "tvdbId": 81189,
                        "overview": "A chemistry teacher.",
                        "network": "AMC",
                        "seasons": [{}, {}],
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
                            "id": 7,
                            "seriesId": 1,
                            "episodeId": 9,
                            "title": "Breaking.Bad.S01E01",
                            "status": "downloading",
                            "size": 1000,
                            "sizeleft": 250,
                            "protocol": "usenet",
                            "indexer": "DO-NOT-LEAK-INDEXER",
                            "series": {"id": 1, "title": "Breaking Bad"},
                            "episode": {
                                "id": 9,
                                "seasonNumber": 1,
                                "episodeNumber": 1,
                                "title": "Pilot",
                            },
                            "quality": {"quality": {"name": "HDTV-720p"}},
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
                        {
                            "id": 9,
                            "seriesId": 1,
                            "seasonNumber": 1,
                            "episodeNumber": 1,
                            "title": "Pilot",
                            "airDate": "2008-01-20",
                            "series": {"id": 1, "title": "Breaking Bad"},
                        }
                    ],
                },
            )
        )
        router.get(f"{API}/calendar").mock(
            return_value=httpx.Response(
                200,
                json=[
                    {
                        "id": 11,
                        "seriesId": 1,
                        "seasonNumber": 2,
                        "episodeNumber": 1,
                        "title": "Seven Thirty-Seven",
                        "airDate": "2009-03-08",
                        "hasFile": False,
                        "monitored": True,
                        "series": {"id": 1, "title": "Breaking Bad"},
                    }
                ],
            )
        )
        router.get(f"{API}/system/status").mock(
            return_value=httpx.Response(
                200,
                json={
                    "appName": "Sonarr",
                    "version": "4.0.14",
                    "osName": "linux",
                    "osVersion": "6.8",
                    "instanceName": "Sonarr",
                },
            )
        )
        router.get(f"{API}/health").mock(
            return_value=httpx.Response(
                200,
                json=[{"type": "warning", "source": "UpdateCheck", "message": "update available"}],
            )
        )
        async with Client(_server()) as client:
            listed = await tool_data(client, "sonarr_list_series", {"query": "break"})
            lookup = await tool_data(client, "sonarr_lookup_series", {"term": "breaking bad"})
            profiles = await tool_data(client, "sonarr_list_quality_profiles")
            folders = await tool_data(client, "sonarr_list_root_folders")
            queue = await tool_data(client, "sonarr_queue")
            missing = await tool_data(client, "sonarr_missing")
            calendar = await tool_data(
                client, "sonarr_calendar", {"start": "2009-03-01", "end": "2009-03-31"}
            )
            status = await tool_data(client, "sonarr_status")
        calls = list(router.calls)

    assert listed["matched"] == 1
    assert listed["series"][0]["tvdbId"] == 81189
    assert "UNIQUE_OVERVIEW_TEXT" not in json.dumps(listed)
    assert lookup["results"][0]["inLibrary"] is False
    assert profiles["profiles"][1]["name"] == "HD-1080p"
    assert folders["rootFolders"][1]["path"] == "/tank/tv"
    assert "DO-NOT-LEAK-INDEXER" not in json.dumps(queue)
    assert queue["records"][0]["episode"] == "S01E01"
    assert missing["episodes"][0]["series"] == "Breaking Bad"
    assert calendar["episodes"][0]["hasFile"] is False
    assert status["healthy"] is False
    assert status["version"] == "4.0.14"
    for call in calls:
        assert call.request.headers["X-Api-Key"] == SONARR_KEY
        assert SONARR_KEY not in str(call.request.url)


async def test_add_series_defaults_profile_and_does_not_search():
    with respx.mock() as router:
        router.get(f"{API}/series/lookup").mock(
            return_value=httpx.Response(
                200,
                json=[{"title": "Breaking Bad", "year": 2008, "tvdbId": 81189}],
            )
        )
        router.get(f"{API}/qualityprofile").mock(return_value=httpx.Response(200, json=PROFILES))
        router.get(f"{API}/rootfolder").mock(return_value=httpx.Response(200, json=FOLDERS))
        posted = router.post(f"{API}/series").mock(
            return_value=httpx.Response(
                201,
                json={
                    "id": 12,
                    "title": "Breaking Bad",
                    "year": 2008,
                    "path": "/tank/tv/Breaking Bad",
                },
            )
        )
        async with Client(_server()) as client:
            added = await tool_data(client, "sonarr_add_series", {"tvdb_id": 81189})
    body = json.loads(posted.calls[0].request.content)
    assert body["qualityProfileId"] == 4
    assert body["rootFolderPath"] == "/tank/tv"
    assert body["addOptions"] == {"monitor": "all", "searchForMissingEpisodes": False}
    assert "languageProfileId" not in body
    assert added["added"] is True
    assert added["qualityProfileDefaulted"] is True
    assert added["rootFolder"] == "/tank/tv"


async def test_add_is_a_noop_when_the_series_is_already_in_the_library():
    with respx.mock(assert_all_called=False) as router:
        router.get(f"{API}/series/lookup").mock(
            return_value=httpx.Response(
                200, json=[{"id": 5, "title": "Breaking Bad", "tvdbId": 81189}]
            )
        )
        posted = router.post(f"{API}/series").mock(return_value=httpx.Response(500))
        async with Client(_server()) as client:
            added = await tool_data(client, "sonarr_add_series", {"tvdb_id": 81189})
    assert posted.called is False
    assert added["alreadyInLibrary"] is True
    assert added["id"] == 5


async def test_search_commands_and_api_errors_hide_the_key():
    with respx.mock() as router:
        episode = router.post(f"{API}/command").mock(
            return_value=httpx.Response(
                201, json={"id": 3, "name": "EpisodeSearch", "status": "queued"}
            )
        )
        async with Client(_server()) as client:
            queued = await tool_data(client, "sonarr_search", {"episode_id": 9})
            with pytest.raises(Exception) as both:
                await client.call_tool("sonarr_search", {"series_id": 1, "episode_id": 9})
        body = json.loads(episode.calls[0].request.content)
        assert body == {"name": "EpisodeSearch", "episodeIds": [9]}
        assert queued["commandId"] == 3
        assert both.value is not None

    with respx.mock() as router:
        router.post(f"{API}/command").mock(
            return_value=httpx.Response(
                201, json={"id": 4, "name": "SeriesSearch", "status": "queued"}
            )
        )
        async with Client(_server()) as client:
            queued = await tool_data(client, "sonarr_search", {"series_id": 1})
        assert json.loads(router.calls[0].request.content)["seriesId"] == 1
        assert queued["seriesId"] == 1

    with respx.mock() as router:
        router.get(f"{API}/series").mock(
            return_value=httpx.Response(401, json={"message": f"bad {SONARR_KEY}"})
        )
        async with Client(_server()) as client:
            result = await client.call_tool("sonarr_list_series", {}, raise_on_error=False)
    assert result.is_error
    text = result.content[0].text
    assert "401" in text
    assert SONARR_KEY not in text
