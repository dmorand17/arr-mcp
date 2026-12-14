import json

import httpx
import pytest
import respx
from fastmcp import Client

from arr_mcp.config import AppConfig, load_settings
from tests.helpers import RADARR_KEY, RADARR_URL, SONARR_KEY, SONARR_URL, server_for, tool_data

RADARR = f"{RADARR_URL}/api/v3"
SONARR = f"{SONARR_URL}/api/v3"
GIB = 1024**3


async def test_disk_space_matches_folders_to_disks_and_flags_low_space():
    folders = [
        {"id": 1, "path": "/mnt/big/movies", "accessible": True, "freeSpace": 900 * GIB},
        {"id": 2, "path": "/mnt/small/movies", "accessible": True, "freeSpace": 20 * GIB},
    ]
    disks = [
        {"path": "/", "freeSpace": 5 * GIB, "totalSpace": 50 * GIB},
        {"path": "/mnt/big", "freeSpace": 900 * GIB, "totalSpace": 1000 * GIB},
        {"path": "/mnt/small", "freeSpace": 20 * GIB, "totalSpace": 100 * GIB},
    ]
    with respx.mock() as router:
        router.get(f"{RADARR}/rootfolder").mock(return_value=httpx.Response(200, json=folders))
        router.get(f"{RADARR}/diskspace").mock(return_value=httpx.Response(200, json=disks))
        async with Client(server_for(sonarr=None)) as client:
            data = await tool_data(client, "radarr_disk_space")
    big, small = data["rootFolders"]
    assert big == {
        "#": 1,
        "path": "/mnt/big/movies",
        "accessible": True,
        "disk": "/mnt/big",
        "freeGiB": 900.0,
        "totalGiB": 1000.0,
        "percentFree": 90.0,
        "low": False,
    }
    assert small["disk"] == "/mnt/small"
    assert small["low"] is True
    assert data["anyLow"] is True


async def test_disk_space_still_reports_folders_when_diskspace_fails():
    with respx.mock() as router:
        router.get(f"{SONARR}/rootfolder").mock(
            return_value=httpx.Response(200, json=[{"path": "/tv", "freeSpace": 100 * GIB}])
        )
        router.get(f"{SONARR}/diskspace").mock(return_value=httpx.Response(500))
        async with Client(server_for(radarr=None)) as client:
            data = await tool_data(client, "sonarr_disk_space")
    assert data["rootFolders"] == [{"#": 1, "path": "/tv", "freeGiB": 100.0, "low": False}]
    assert "diskSpaceError" in data


RADARR_QUEUE = [
    {
        "id": 31,
        "movieId": 4,
        "downloadId": "AAA",
        "title": "Heat.1995.1080p",
        "status": "completed",
        "trackedDownloadStatus": "warning",
        "trackedDownloadState": "importPending",
        "statusMessages": [
            {"title": "Heat", "messages": ["No files found are eligible for import"]}
        ],
        "indexer": "DO-NOT-LEAK-INDEXER",
        "movie": {"id": 4, "title": "Heat"},
    },
    {
        "id": 32,
        "movieId": 5,
        "downloadId": "BBB",
        "title": "Ronin.1998.1080p",
        "status": "downloading",
        "trackedDownloadStatus": "ok",
        "trackedDownloadState": "downloading",
        "movie": {"id": 5, "title": "Ronin"},
    },
]


async def test_radarr_stuck_downloads_lists_only_problem_items():
    with respx.mock() as router:
        details = router.get(f"{RADARR}/queue/details").mock(
            return_value=httpx.Response(200, json=RADARR_QUEUE)
        )
        async with Client(server_for(sonarr=None)) as client:
            data = await tool_data(client, "radarr_stuck_downloads")
    assert details.calls[0].request.url.params["includeMovie"] == "true"
    assert data["queueTotal"] == 2
    assert data["stuck"] == 1
    item = data["downloads"][0]
    assert item["queueId"] == 31
    assert item["title"] == "Heat"
    assert item["state"] == "importPending"
    assert item["messages"] == ["No files found are eligible for import"]
    assert "DO-NOT-LEAK-INDEXER" not in json.dumps(data)


async def test_radarr_blocklist_and_search_removes_blocklists_and_searches():
    with respx.mock() as router:
        router.get(f"{RADARR}/queue/details").mock(
            return_value=httpx.Response(200, json=RADARR_QUEUE)
        )
        removed = router.delete(f"{RADARR}/queue/31").mock(return_value=httpx.Response(200))
        command = router.post(f"{RADARR}/command").mock(
            return_value=httpx.Response(201, json={"id": 9, "name": "MoviesSearch"})
        )
        async with Client(server_for(sonarr=None)) as client:
            data = await tool_data(client, "radarr_blocklist_and_search", {"queue_id": 31})
    params = removed.calls[0].request.url.params
    assert params["removeFromClient"] == "true"
    assert params["blocklist"] == "true"
    assert params["skipRedownload"] == "true"
    assert removed.calls[0].request.headers["X-Api-Key"] == RADARR_KEY
    assert json.loads(command.calls[0].request.content) == {
        "name": "MoviesSearch",
        "movieIds": [4],
    }
    assert data["removed"] is True
    assert data["blocklisted"] is True
    assert data["commandId"] == 9
    assert data["title"] == "Heat"


async def test_blocklist_refuses_healthy_or_unknown_items_without_force():
    with respx.mock(assert_all_called=False) as router:
        router.get(f"{RADARR}/queue/details").mock(
            return_value=httpx.Response(200, json=RADARR_QUEUE)
        )
        removed = router.delete(url__regex=rf"{RADARR}/queue/\d+").mock(
            return_value=httpx.Response(200)
        )
        router.post(f"{RADARR}/command").mock(
            return_value=httpx.Response(201, json={"id": 10, "name": "MoviesSearch"})
        )
        async with Client(server_for(sonarr=None)) as client:
            healthy = await client.call_tool(
                "radarr_blocklist_and_search", {"queue_id": 32}, raise_on_error=False
            )
            unknown = await client.call_tool(
                "radarr_blocklist_and_search", {"queue_id": 99}, raise_on_error=False
            )
            assert removed.called is False
            forced = await tool_data(
                client, "radarr_blocklist_and_search", {"queue_id": 32, "force": True}
            )
    assert healthy.is_error and "force" in healthy.content[0].text
    assert unknown.is_error and "not in the Radarr queue" in unknown.content[0].text
    assert forced["movieId"] == 5


SEASON_PACK = [
    {
        "id": 41 + n,
        "seriesId": 2,
        "episodeId": 200 + n,
        "downloadId": "PACK",
        "title": "The.Wire.S01.1080p",
        "status": "completed",
        "trackedDownloadStatus": "warning",
        "trackedDownloadState": "importBlocked",
        "statusMessages": [{"title": "x", "messages": ["Episode match is ambiguous"]}],
        "series": {"id": 2, "title": "The Wire"},
        "episode": {"id": 200 + n, "seasonNumber": 1, "episodeNumber": n, "title": f"E{n}"},
    }
    for n in (1, 2)
]


async def test_sonarr_stuck_downloads_groups_a_season_pack_and_replaces_it():
    with respx.mock() as router:
        router.get(f"{SONARR}/queue/details").mock(
            return_value=httpx.Response(200, json=SEASON_PACK)
        )
        removed = router.delete(f"{SONARR}/queue/42").mock(return_value=httpx.Response(200))
        command = router.post(f"{SONARR}/command").mock(
            return_value=httpx.Response(201, json={"id": 11, "name": "EpisodeSearch"})
        )
        async with Client(server_for(radarr=None)) as client:
            stuck = await tool_data(client, "sonarr_stuck_downloads")
            replaced = await tool_data(client, "sonarr_blocklist_and_search", {"queue_id": 42})
    assert stuck["stuck"] == 1
    assert stuck["downloads"][0]["episodes"] == ["S01E01", "S01E02"]
    assert removed.calls[0].request.url.params["blocklist"] == "true"
    assert json.loads(command.calls[0].request.content) == {
        "name": "EpisodeSearch",
        "episodeIds": [201, 202],
    }
    assert replaced["series"] == "The Wire"
    assert replaced["episodeIds"] == [201, 202]


SERIES = {
    "id": 2,
    "title": "The Wire",
    "year": 2002,
    "tvdbId": 79126,
    "monitored": True,
    "seasons": [
        {
            "seasonNumber": 1,
            "monitored": True,
            "statistics": {
                "episodeFileCount": 1,
                "episodeCount": 2,
                "totalEpisodeCount": 2,
                "sizeOnDisk": 2 * GIB,
            },
        },
        {"seasonNumber": 0, "monitored": False, "statistics": {"episodeCount": 0}},
    ],
}
EPISODES = [
    {
        "id": 1,
        "seasonNumber": 1,
        "episodeNumber": 1,
        "monitored": True,
        "hasFile": True,
        "airDateUtc": "2002-06-02T01:00:00Z",
    },
    {
        "id": 2,
        "seasonNumber": 1,
        "episodeNumber": 2,
        "monitored": True,
        "hasFile": False,
        "airDateUtc": "2002-06-09T01:00:00Z",
    },
]


async def test_series_detail_by_name_or_id():
    with respx.mock() as router:
        router.get(f"{SONARR}/series").mock(return_value=httpx.Response(200, json=[SERIES]))
        router.get(f"{SONARR}/series/2").mock(return_value=httpx.Response(200, json=SERIES))
        router.get(f"{SONARR}/episode").mock(return_value=httpx.Response(200, json=EPISODES))
        async with Client(server_for(radarr=None)) as client:
            by_name = await tool_data(client, "sonarr_series_detail", {"show": "wire"})
            by_id = await tool_data(client, "sonarr_series_detail", {"series_id": 2})
            both = await client.call_tool(
                "sonarr_series_detail", {"show": "wire", "series_id": 2}, raise_on_error=False
            )
    assert by_name == by_id
    assert by_name["title"] == "The Wire"
    assert by_name["missingCount"] == 1
    assert by_name["seasons"] == [
        {
            "#": 1,
            "seasonNumber": 0,
            "monitored": False,
            "episodeFileCount": None,
            "episodeCount": 0,
            "totalEpisodeCount": None,
            "sizeGiB": None,
            "missingCount": 0,
            "missing": None,
        },
        {
            "#": 2,
            "seasonNumber": 1,
            "monitored": True,
            "episodeFileCount": 1,
            "episodeCount": 2,
            "totalEpisodeCount": 2,
            "sizeGiB": 2.0,
            "missingCount": 1,
            "missing": ["S01E02"],
        },
    ]
    assert both.is_error


async def test_set_monitored_for_a_movie_a_series_and_a_season():
    with respx.mock() as router:
        router.get(f"{RADARR}/movie/4").mock(
            return_value=httpx.Response(
                200, json={"id": 4, "title": "Heat", "year": 1995, "monitored": True}
            )
        )
        movie_edit = router.put(f"{RADARR}/movie/editor").mock(
            return_value=httpx.Response(202, json=[])
        )
        router.get(f"{SONARR}/series/2").mock(return_value=httpx.Response(200, json=SERIES))
        series_edit = router.put(f"{SONARR}/series/editor").mock(
            return_value=httpx.Response(202, json=[])
        )
        season_edit = router.put(f"{SONARR}/series/2").mock(
            return_value=httpx.Response(202, json={"id": 2})
        )
        async with Client(server_for()) as client:
            movie = await tool_data(
                client, "radarr_set_monitored", {"movie_id": 4, "monitored": False}
            )
            series = await tool_data(
                client, "sonarr_set_monitored", {"series_id": 2, "monitored": False}
            )
            season = await tool_data(
                client,
                "sonarr_set_monitored",
                {"series_id": 2, "monitored": False, "season_number": 1},
            )
            same = await tool_data(
                client,
                "sonarr_set_monitored",
                {"series_id": 2, "monitored": False, "season_number": 0},
            )
            bad = await client.call_tool(
                "sonarr_set_monitored",
                {"series_id": 2, "monitored": True, "season_number": 7},
                raise_on_error=False,
            )
    assert json.loads(movie_edit.calls[0].request.content) == {
        "movieIds": [4],
        "monitored": False,
    }
    assert movie == {
        "movieId": 4,
        "title": "Heat",
        "year": 1995,
        "monitored": False,
        "was": True,
        "changed": True,
    }
    assert json.loads(series_edit.calls[0].request.content) == {
        "seriesIds": [2],
        "monitored": False,
    }
    assert series["changed"] is True
    body = json.loads(season_edit.calls[0].request.content)
    assert body["id"] == 2
    assert body["title"] == "The Wire"
    assert [item["monitored"] for item in body["seasons"]] == [False, False]
    assert season["seasonNumber"] == 1 and season["changed"] is True
    assert same["changed"] is False
    assert season_edit.call_count == 1
    assert bad.is_error and "no season 7" in bad.content[0].text


async def test_cutoff_unmet_for_both_apps():
    with respx.mock() as router:
        movies = router.get(f"{RADARR}/wanted/cutoff").mock(
            return_value=httpx.Response(
                200,
                json={
                    "page": 1,
                    "pageSize": 20,
                    "totalRecords": 1,
                    "records": [
                        {
                            "id": 4,
                            "title": "Heat",
                            "year": 1995,
                            "hasFile": True,
                            "movieFile": {"quality": {"quality": {"name": "DVD"}}},
                        }
                    ],
                },
            )
        )
        episodes = router.get(f"{SONARR}/wanted/cutoff").mock(
            return_value=httpx.Response(
                200,
                json={
                    "page": 1,
                    "pageSize": 20,
                    "totalRecords": 1,
                    "records": [
                        {
                            "id": 2,
                            "seriesId": 2,
                            "seasonNumber": 1,
                            "episodeNumber": 2,
                            "title": "The Detail",
                            "series": {"id": 2, "title": "The Wire"},
                            "episodeFile": {"quality": {"quality": {"name": "SDTV"}}},
                        }
                    ],
                },
            )
        )
        async with Client(server_for()) as client:
            radarr = await tool_data(client, "radarr_cutoff_unmet")
            sonarr = await tool_data(client, "sonarr_cutoff_unmet", {"page_size": 10})
    assert movies.calls[0].request.url.params["monitored"] == "true"
    assert episodes.calls[0].request.url.params["includeEpisodeFile"] == "true"
    assert episodes.calls[0].request.headers["X-Api-Key"] == SONARR_KEY
    assert radarr["total"] == 1
    assert radarr["movies"][0]["quality"] == "DVD"
    assert sonarr["episodes"][0] == {
        "#": 1,
        "id": 2,
        "seriesId": 2,
        "series": "The Wire",
        "episode": "S01E02",
        "title": "The Detail",
        "quality": "SDTV",
    }


PROFILES = [{"id": 1, "name": "Any"}, {"id": 4, "name": "HD-1080p"}, {"id": 7, "name": "Custom"}]
FOLDERS = [
    {"id": 1, "path": "/data/movies-a", "accessible": True, "freeSpace": 10},
    {"id": 2, "path": "/data/movies-b", "accessible": True, "freeSpace": 99},
]


def _radarr_with(profile=None, root=None):
    return server_for(
        sonarr=None,
        radarr=AppConfig(
            RADARR_URL, RADARR_KEY, default_quality_profile=profile, default_root_folder=root
        ),
    )


def _mock_add(router):
    router.get(f"{RADARR}/movie/lookup").mock(
        return_value=httpx.Response(200, json=[{"title": "Heat", "year": 1995, "tmdbId": 949}])
    )
    router.get(f"{RADARR}/qualityprofile").mock(return_value=httpx.Response(200, json=PROFILES))
    router.get(f"{RADARR}/rootfolder").mock(return_value=httpx.Response(200, json=FOLDERS))
    return router.post(f"{RADARR}/movie").mock(
        return_value=httpx.Response(201, json={"id": 15, "title": "Heat"})
    )


async def test_configured_defaults_are_used_when_the_call_names_none():
    with respx.mock() as router:
        posted = _mock_add(router)
        async with Client(_radarr_with("custom", "/data/movies-a/")) as client:
            added = await tool_data(client, "radarr_add_movie", {"tmdb_id": 949})
            explicit = await tool_data(
                client,
                "radarr_add_movie",
                {"tmdb_id": 949, "quality_profile_id": 1, "root_folder_path": "/data/movies-b"},
            )
    first = json.loads(posted.calls[0].request.content)
    assert first["qualityProfileId"] == 7
    assert first["rootFolderPath"] == "/data/movies-a"
    assert added["qualityProfile"] == {"id": 7, "name": "Custom"}
    second = json.loads(posted.calls[1].request.content)
    assert second["qualityProfileId"] == 1
    assert second["rootFolderPath"] == "/data/movies-b"
    assert explicit["rootFolder"] == "/data/movies-b"


async def test_configured_profile_id_works_and_unknown_values_fail_clearly():
    with respx.mock(assert_all_called=False) as router:
        posted = _mock_add(router)
        async with Client(_radarr_with("4")) as client:
            by_id = await tool_data(client, "radarr_add_movie", {"tmdb_id": 949})
        async with Client(_radarr_with("Nope")) as client:
            bad_profile = await client.call_tool(
                "radarr_add_movie", {"tmdb_id": 949}, raise_on_error=False
            )
        async with Client(_radarr_with(None, "/nowhere")) as client:
            bad_root = await client.call_tool(
                "radarr_add_movie", {"tmdb_id": 949}, raise_on_error=False
            )
    assert by_id["qualityProfile"]["id"] == 4
    assert by_id["rootFolder"] == "/data/movies-b"
    assert bad_profile.is_error
    assert "RADARR_DEFAULT_QUALITY_PROFILE" in bad_profile.content[0].text
    assert bad_root.is_error
    assert "RADARR_DEFAULT_ROOT_FOLDER" in bad_root.content[0].text
    assert posted.call_count == 1


def test_default_settings_load_from_the_environment(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("RADARR_URL", RADARR_URL)
    monkeypatch.setenv("RADARR_API_KEY", RADARR_KEY)
    monkeypatch.setenv("RADARR_DEFAULT_QUALITY_PROFILE", " Custom ")
    monkeypatch.setenv("RADARR_DEFAULT_ROOT_FOLDER", "/data/movies-a")
    monkeypatch.setenv("SONARR_URL", SONARR_URL)
    monkeypatch.setenv("SONARR_API_KEY", SONARR_KEY)
    monkeypatch.delenv("SONARR_DEFAULT_QUALITY_PROFILE", raising=False)
    monkeypatch.setenv("SONARR_DEFAULT_ROOT_FOLDER", "")
    settings = load_settings(transport="stdio")
    assert settings.radarr.default_quality_profile == "Custom"
    assert settings.radarr.default_root_folder == "/data/movies-a"
    assert settings.sonarr.default_quality_profile is None
    assert settings.sonarr.default_root_folder is None
