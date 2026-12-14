import json

import httpx
import respx
from fastmcp import Client

from arr_mcp.formatting import episode_span, runtime_minutes
from tests.helpers import SONARR_URL, server_for, tool_data

SONARR = f"{SONARR_URL}/api/v3"
GIB = 1024**3

SERIES = [
    {"id": 207, "title": "The Sopranos", "year": 1999, "monitored": True},
    {"id": 3, "title": "The Wire", "year": 2002, "monitored": True},
]
FILES = [
    {
        "id": 11,
        "seriesId": 207,
        "seasonNumber": 1,
        "relativePath": "Season 01/The Sopranos - S01E01.mkv",
        "size": int(2.5 * GIB),
        "releaseGroup": "GRP",
        "quality": {"quality": {"name": "Bluray-1080p"}},
        "mediaInfo": {"runTime": "0:59:30", "resolution": "1920x1080", "videoCodec": "x265"},
    },
    {
        "id": 12,
        "seriesId": 207,
        "seasonNumber": 1,
        "size": int(8 * GIB),
        "quality": {"quality": {"name": "Remux-1080p"}},
        "mediaInfo": {"runTime": "1:00:00", "resolution": "1920x1080", "videoCodec": "AVC"},
    },
    {
        "id": 13,
        "seriesId": 207,
        "seasonNumber": 2,
        "size": int(5 * GIB),
        "quality": {"quality": {"name": "WEBDL-1080p"}},
        "mediaInfo": {},
    },
]
EPISODES = [
    {"id": 1, "seasonNumber": 1, "episodeNumber": 1, "title": "Pilot", "episodeFileId": 11},
    {"id": 2, "seasonNumber": 1, "episodeNumber": 2, "title": "46 Long", "episodeFileId": 12},
    {"id": 3, "seasonNumber": 1, "episodeNumber": 3, "title": "Denial", "episodeFileId": 12},
    {
        "id": 4,
        "seasonNumber": 2,
        "episodeNumber": 1,
        "title": "Guy Walks into a Psychiatrist's Office",
        "episodeFileId": 13,
        "runtime": 50,
    },
    {"id": 5, "seasonNumber": 2, "episodeNumber": 2, "title": "Do Not Resuscitate"},
]


def _mock(router):
    router.get(f"{SONARR}/series").mock(return_value=httpx.Response(200, json=SERIES))
    router.get(f"{SONARR}/series/207").mock(return_value=httpx.Response(200, json=SERIES[0]))
    files = router.get(f"{SONARR}/episodefile").mock(return_value=httpx.Response(200, json=FILES))
    router.get(f"{SONARR}/episode").mock(return_value=httpx.Response(200, json=EPISODES))
    return files


async def test_episode_files_lists_every_file_in_episode_order():
    with respx.mock(assert_all_called=False) as router:
        files = _mock(router)
        async with Client(server_for(radarr=None)) as client:
            data = await tool_data(client, "sonarr_episode_files", {"show": "sopranos"})
    assert files.calls[0].request.url.params["seriesId"] == "207"
    assert data["series"] == "The Sopranos"
    assert data["fileCount"] == 3
    assert data["matched"] == 3
    assert data["totalSizeGiB"] == 15.5
    assert [row["episode"] for row in data["files"]] == ["S01E01", "S01E02-E03", "S02E01"]
    first, double, third = data["files"]
    assert first == {
        "#": 1,
        "episode": "S01E01",
        "title": "Pilot",
        "runtimeMinutes": 60,
        "sizeGiB": 2.5,
        "gibPerHour": 2.5,
        "large": False,
        "quality": "Bluray-1080p",
        "resolution": "1920x1080",
        "videoCodec": "x265",
        "releaseGroup": "GRP",
        "relativePath": "Season 01/The Sopranos - S01E01.mkv",
        "episodeFileId": 11,
    }
    assert data["largeCount"] == 2
    assert double["large"] is True
    assert third["large"] is True
    assert double["title"] == "46 Long / Denial"
    assert double["gibPerHour"] == 8.0
    assert third["runtimeMinutes"] == 50
    assert third["gibPerHour"] == 6.0
    assert set(first) == set(third)


async def test_episode_files_filters_by_size_and_season_and_sorts_by_size():
    with respx.mock() as router:
        _mock(router)
        async with Client(server_for(radarr=None)) as client:
            big = await tool_data(
                client,
                "sonarr_episode_files",
                {"series_id": 207, "min_size_gib": 5, "sort": "size"},
            )
            season_two = await tool_data(
                client, "sonarr_episode_files", {"show": "The Sopranos", "season_number": 2}
            )
            capped = await tool_data(
                client, "sonarr_episode_files", {"series_id": 207, "sort": "size", "limit": 1}
            )
    assert big["minSizeGiB"] == 5
    assert big["fileCount"] == 3
    assert big["matched"] == 2
    assert [row["episode"] for row in big["files"]] == ["S01E02-E03", "S02E01"]
    assert season_two["fileCount"] == 1
    assert [row["episode"] for row in season_two["files"]] == ["S02E01"]
    assert capped["returned"] == 1
    assert capped["truncated"] is True
    assert capped["files"][0]["sizeGiB"] == 8.0


async def test_episode_files_rejects_bad_arguments():
    with respx.mock(assert_all_called=False) as router:
        _mock(router)
        async with Client(server_for(radarr=None)) as client:
            for args in (
                {},
                {"show": "sopranos", "series_id": 207},
                {"show": "sopranos", "sort": "biggest"},
                {"show": "sopranos", "min_size_gib": -1},
                {"show": "nothing like it"},
            ):
                result = await client.call_tool("sonarr_episode_files", args, raise_on_error=False)
                assert result.is_error, args


def test_runtime_and_episode_span_helpers():
    assert runtime_minutes({"runTime": "1:02:30"}) == 62
    assert runtime_minutes({"runTime": "57:20"}) == 57
    assert runtime_minutes({"runTime": "junk"}, 45) == 45
    assert runtime_minutes(None) is None
    assert episode_span([{"episodeNumber": 4}], 3) == "S03E04"
    assert episode_span([{"episodeNumber": 2}, {"episodeNumber": 1}], 1) == "S01E01-E02"
    assert episode_span([], 1) is None


async def test_delete_episode_file_reports_what_it_removed():
    with respx.mock() as router:
        router.get(f"{SONARR}/episodefile/12").mock(return_value=httpx.Response(200, json=FILES[1]))
        episodes = router.get(f"{SONARR}/episode").mock(
            return_value=httpx.Response(200, json=EPISODES[1:3])
        )
        router.get(f"{SONARR}/series/207").mock(return_value=httpx.Response(200, json=SERIES[0]))
        removed = router.delete(f"{SONARR}/episodefile/12").mock(return_value=httpx.Response(200))
        async with Client(server_for(radarr=None)) as client:
            data = await tool_data(client, "sonarr_delete_episode_file", {"episode_file_id": 12})
    assert episodes.calls[0].request.url.params["episodeFileId"] == "12"
    assert removed.call_count == 1
    assert data["deleted"] is True
    assert data["series"] == "The Sopranos"
    assert data["episode"] == "S01E02-E03"
    assert data["sizeGiB"] == 8.0
    assert data["episodeFileId"] == 12
    assert "monitored" in data["note"]


async def test_delete_episode_file_refuses_an_unknown_id_and_deletes_nothing():
    with respx.mock(assert_all_called=False) as router:
        router.get(f"{SONARR}/episodefile/99").mock(
            return_value=httpx.Response(404, json={"message": "NotFound"})
        )
        removed = router.delete(url__regex=rf"{SONARR}/episodefile/\d+").mock(
            return_value=httpx.Response(200)
        )
        async with Client(server_for(radarr=None)) as client:
            result = await client.call_tool(
                "sonarr_delete_episode_file", {"episode_file_id": 99}, raise_on_error=False
            )
    assert result.is_error
    assert removed.call_count == 0


LIBRARY = [
    {
        "id": 207,
        "title": "The Sopranos",
        "statistics": {"sizeOnDisk": int(15.5 * GIB), "episodeFileCount": 3},
    },
    {
        "id": 3,
        "title": "The Wire",
        "runtime": 60,
        "statistics": {"sizeOnDisk": int(1 * GIB), "episodeFileCount": 2},
    },
    {
        "id": 5,
        "title": "Seinfeld",
        "runtime": 30,
        "statistics": {"sizeOnDisk": int(4 * GIB), "episodeFileCount": 2},
    },
    {
        "id": 4,
        "title": "Band of Brothers",
        "statistics": {"sizeOnDisk": int(30 * GIB), "episodeFileCount": 3},
    },
]
BAND_FILES = [
    {"id": 41, "seriesId": 4, "seasonNumber": 1, "size": int(9 * GIB)},
    {"id": 42, "seriesId": 4, "seasonNumber": 1, "size": int(1 * GIB)},
]
SEINFELD_FILES = [
    {
        "id": 51,
        "seriesId": 5,
        "seasonNumber": 1,
        "size": int(2.5 * GIB),
        "mediaInfo": {"runTime": "0:30:00"},
    },
    {
        "id": 52,
        "seriesId": 5,
        "seasonNumber": 1,
        "size": int(1.5 * GIB),
        "mediaInfo": {"runTime": "0:30:00"},
    },
]
SEINFELD_EPISODES = [
    {"id": 501, "seasonNumber": 1, "episodeNumber": 1, "title": "Pilot", "episodeFileId": 51},
    {
        "id": 502,
        "seasonNumber": 1,
        "episodeNumber": 2,
        "title": "Male Unbonding",
        "episodeFileId": 52,
    },
]
BAND_EPISODES = [
    {"id": 401, "seasonNumber": 1, "episodeNumber": 1, "title": "Currahee", "episodeFileId": 41},
]


async def test_list_series_ranks_shows_by_space_on_disk():
    with respx.mock() as router:
        router.get(f"{SONARR}/series").mock(return_value=httpx.Response(200, json=LIBRARY))
        async with Client(server_for(radarr=None)) as client:
            data = await tool_data(client, "sonarr_list_series", {"sort": "size"})
            bad = await client.call_tool(
                "sonarr_list_series", {"sort": "big"}, raise_on_error=False
            )
    assert [row["title"] for row in data["series"]] == [
        "Band of Brothers",
        "The Sopranos",
        "Seinfeld",
        "The Wire",
    ]
    assert data["series"][0]["sizeGiB"] == 30.0
    assert data["series"][0]["averageEpisodeGiB"] == 10.0
    assert data["matchedSizeGiB"] == 50.5
    assert bad.is_error


def _mock_library(router):
    router.get(f"{SONARR}/series").mock(return_value=httpx.Response(200, json=LIBRARY))
    files = {"207": FILES, "4": BAND_FILES, "5": SEINFELD_FILES}
    episodes = {"207": EPISODES, "4": BAND_EPISODES, "5": SEINFELD_EPISODES}
    scanned = router.get(f"{SONARR}/episodefile").mock(
        side_effect=lambda request: httpx.Response(200, json=files[request.url.params["seriesId"]])
    )
    router.get(f"{SONARR}/episode").mock(
        side_effect=lambda request: httpx.Response(
            200, json=episodes[request.url.params["seriesId"]]
        )
    )
    return scanned


async def test_large_episode_files_default_is_4_gib_an_hour_scaled_by_runtime():
    with respx.mock() as router:
        scanned = _mock_library(router)
        async with Client(server_for(radarr=None)) as client:
            data = await tool_data(client, "sonarr_large_episode_files")
            bad = await client.call_tool(
                "sonarr_large_episode_files", {"gib_per_hour": 0}, raise_on_error=False
            )
    ids = sorted(call.request.url.params["seriesId"] for call in scanned.calls)
    assert ids == ["207", "4", "5"]
    assert data["largeGiBPerHour"] == 4.0
    assert data["seriesScanned"] == 3
    assert data["seriesInLibrary"] == 4
    assert [(row["series"], row["episode"], row["sizeGiB"]) for row in data["files"]] == [
        ("Band of Brothers", "S01E01", 9.0),
        ("The Sopranos", "S01E02-E03", 8.0),
        ("The Sopranos", "S02E01", 5.0),
        ("Seinfeld", "S01E01", 2.5),
    ]
    assert data["files"][3]["runtimeMinutes"] == 30
    assert "large" not in data["files"][0]
    assert data["files"][0]["episodeFileId"] == 41
    assert data["files"][0]["seriesId"] == 4
    assert bad.is_error


async def test_large_episode_files_takes_a_flat_size_instead():
    with respx.mock(assert_all_called=False) as router:
        scanned = _mock_library(router)
        async with Client(server_for(radarr=None)) as client:
            data = await tool_data(client, "sonarr_large_episode_files", {"min_size_gib": 5})
    ids = sorted(call.request.url.params["seriesId"] for call in scanned.calls)
    assert ids == ["207", "4"]
    assert data["minSizeGiB"] == 5
    assert "largeGiBPerHour" not in data
    assert data["matched"] == 3
    assert data["matchedSizeGiB"] == 22.0
    assert [(row["series"], row["episode"]) for row in data["files"]] == [
        ("Band of Brothers", "S01E01"),
        ("The Sopranos", "S01E02-E03"),
        ("The Sopranos", "S02E01"),
    ]


async def test_episode_files_large_only_uses_the_per_hour_rule():
    with respx.mock(assert_all_called=False) as router:
        _mock(router)
        async with Client(server_for(radarr=None)) as client:
            data = await tool_data(
                client, "sonarr_episode_files", {"series_id": 207, "large_only": True}
            )
            stricter = await tool_data(
                client,
                "sonarr_episode_files",
                {"series_id": 207, "large_only": True, "gib_per_hour": 7},
            )
    assert [row["episode"] for row in data["files"]] == ["S01E02-E03", "S02E01"]
    assert [row["episode"] for row in stricter["files"]] == ["S01E02-E03"]


async def test_delete_episode_file_can_queue_a_redownload():
    with respx.mock() as router:
        router.get(f"{SONARR}/episodefile/12").mock(return_value=httpx.Response(200, json=FILES[1]))
        router.get(f"{SONARR}/episode").mock(return_value=httpx.Response(200, json=EPISODES[1:3]))
        router.get(f"{SONARR}/series/207").mock(return_value=httpx.Response(200, json=SERIES[0]))
        removed = router.delete(f"{SONARR}/episodefile/12").mock(return_value=httpx.Response(200))
        command = router.post(f"{SONARR}/command").mock(
            return_value=httpx.Response(201, json={"id": 77, "name": "EpisodeSearch"})
        )
        async with Client(server_for(radarr=None)) as client:
            data = await tool_data(
                client,
                "sonarr_delete_episode_file",
                {"episode_file_id": 12, "search_after": True},
            )
    assert removed.call_count == 1
    assert json.loads(command.calls[0].request.content) == {
        "name": "EpisodeSearch",
        "episodeIds": [2, 3],
    }
    assert data["deleted"] is True
    assert data["searchQueued"] is True
    assert data["episodeIds"] == [2, 3]
    assert data["commandId"] == 77
