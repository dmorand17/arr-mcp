import httpx
import respx
from fastmcp import Client

from tests.helpers import RADARR_KEY, RADARR_URL, SONARR_URL, server_for, tool_data

RADARR_API = f"{RADARR_URL}/api/v3"
SONARR_API = f"{SONARR_URL}/api/v3"


def _movie_import(record_id, title, date, **data):
    return {
        "id": record_id,
        "movieId": record_id,
        "eventType": "downloadFolderImported",
        "date": date,
        "sourceTitle": f"{title}.2160p.WEB-DL",
        "quality": {"quality": {"name": "WEBDL-2160p"}},
        "data": {"downloadClientName": "qBittorrent", "releaseGroup": "GRP", **data},
        "movie": {"id": record_id, "title": title, "year": 2026, "tmdbId": 1000 + record_id},
    }


async def test_radarr_history_lists_a_days_imports_newest_first():
    records = [
        _movie_import(1, "Early", "2026-12-11T15:00:00Z", size=str(4 * 1024**3)),
        _movie_import(2, "Late", "2026-12-11T22:30:00Z", size="8589934592"),
        # Before local midnight at -05:00, so not "today".
        _movie_import(3, "Yesterday", "2026-12-11T04:59:00Z"),
        # The next local day.
        _movie_import(4, "Tomorrow", "2026-12-12T05:00:00Z"),
        {**_movie_import(5, "Grab", "2026-12-11T16:00:00Z"), "eventType": "grabbed"},
    ]
    with respx.mock() as router:
        since = router.get(f"{RADARR_API}/history/since").mock(
            return_value=httpx.Response(200, json=records)
        )
        async with Client(server_for(sonarr=None)) as client:
            tools = {tool.name: tool for tool in await client.list_tools()}
            data = await tool_data(
                client, "radarr_history", {"since": "2026-12-11", "utc_offset": "-05:00"}
            )
    params = since.calls[0].request.url.params
    assert params["date"] == "2026-12-11T05:00:00Z"
    assert params["eventType"] == "3"
    assert params["includeMovie"] == "true"
    assert since.calls[0].request.headers["X-Api-Key"] == RADARR_KEY
    assert tools["radarr_history"].description.startswith("Read-only")
    assert tools["radarr_history"].annotations.read_only_hint is True
    assert data["since"] == "2026-12-11T00:00:00-05:00"
    assert data["until"] == "2026-12-12T00:00:00-05:00"
    assert data["count"] == 2
    assert [item["title"] for item in data["imports"]] == ["Late", "Early"]
    late = data["imports"][0]
    assert late == {
        "#": 1,
        "movieId": 2,
        "title": "Late",
        "year": 2026,
        "tmdbId": 1002,
        "importedAt": "2026-12-11T17:30:00-05:00",
        "quality": "WEBDL-2160p",
        "sizeGiB": 8.0,
        "release": "Late.2160p.WEB-DL",
        "releaseGroup": "GRP",
        "downloadClient": "qBittorrent",
    }
    assert data["imports"][1]["sizeGiB"] == 4.0


async def test_radarr_history_defaults_to_last_24_hours_and_caps_the_list():
    records = [_movie_import(n, f"Movie {n}", "2099-01-01T00:00:00Z") for n in range(1, 4)]
    with respx.mock() as router:
        since = router.get(f"{RADARR_API}/history/since").mock(
            return_value=httpx.Response(200, json=records)
        )
        async with Client(server_for(sonarr=None)) as client:
            data = await tool_data(client, "radarr_history", {"limit": 2})
    assert since.called
    # Future-dated records fall outside "now minus 24 hours to now".
    assert data["count"] == 0
    assert data["imports"] == []


async def test_radarr_history_window_and_limit():
    records = [_movie_import(n, f"Movie {n}", f"2026-12-0{n}T12:00:00Z") for n in range(1, 6)]
    with respx.mock() as router:
        router.get(f"{RADARR_API}/history/since").mock(
            return_value=httpx.Response(200, json=records)
        )
        async with Client(server_for(sonarr=None)) as client:
            data = await tool_data(
                client,
                "radarr_history",
                {"since": "2026-12-02", "until": "2026-12-04", "limit": 2},
            )
    assert data["count"] == 3
    assert data["returned"] == 2
    assert data["truncated"] is True
    assert [item["title"] for item in data["imports"]] == ["Movie 4", "Movie 3"]


async def test_radarr_history_rejects_bad_windows_without_calling_radarr():
    with respx.mock(assert_all_called=False) as router:
        since = router.get(f"{RADARR_API}/history/since").mock(
            return_value=httpx.Response(200, json=[])
        )
        async with Client(server_for(sonarr=None)) as client:
            results = [
                await client.call_tool("radarr_history", args, raise_on_error=False)
                for args in (
                    {"since": "yesterday"},
                    {"since": "2026-12-11", "utc_offset": "EST"},
                    {"since": "2026-12-11", "until": "2026-12-01"},
                    {"since": "2026-01-01", "until": "2026-12-01"},
                    {"until": "2026-12-01"},
                    {"hours": 0},
                )
            ]
    for result in results:
        assert result.is_error
    assert "utc_offset" in results[1].content[0].text
    assert "31 days" in results[3].content[0].text
    assert since.called is False


async def test_sonarr_history_lists_episode_imports():
    records = [
        {
            "id": 9,
            "seriesId": 7,
            "episodeId": 70,
            "eventType": "downloadFolderImported",
            "date": "2026-12-11T18:00:00Z",
            "sourceTitle": "Show.S02E03.1080p",
            "quality": {"quality": {"name": "WEBDL-1080p"}},
            "data": {"Size": "1073741824", "DownloadClientName": "SABnzbd"},
            "series": {"id": 7, "title": "Show"},
            "episode": {"id": 70, "seasonNumber": 2, "episodeNumber": 3, "title": "Pilot Two"},
        }
    ]
    with respx.mock() as router:
        since = router.get(f"{SONARR_API}/history/since").mock(
            return_value=httpx.Response(200, json=records)
        )
        async with Client(server_for(radarr=None)) as client:
            data = await tool_data(
                client,
                "sonarr_history",
                {"since": "2026-12-11T00:00:00-05:00", "until": "2026-12-12T00:00:00-05:00"},
            )
    params = since.calls[0].request.url.params
    assert params["includeSeries"] == "true"
    assert params["includeEpisode"] == "true"
    assert data["imports"] == [
        {
            "#": 1,
            "seriesId": 7,
            "series": "Show",
            "episodeId": 70,
            "episode": "S02E03",
            "episodeTitle": "Pilot Two",
            "importedAt": "2026-12-11T18:00:00+00:00",
            "quality": "WEBDL-1080p",
            "sizeGiB": 1.0,
            "release": "Show.S02E03.1080p",
            "downloadClient": "SABnzbd",
        }
    ]


async def test_server_instructions_ask_for_tables():
    async with Client(server_for()) as client:
        instructions = client.instructions
    assert "Look up a title before adding it" in instructions
    assert "as a table" in instructions
    assert "same keys" in instructions
