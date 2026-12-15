import json

import httpx
import respx
from fastmcp import Client

from tests.helpers import SONARR_URL, server_for, tool_data

SONARR = f"{SONARR_URL}/api/v3"
GIB = 1024**3

SERIES = {"id": 200, "title": "The Flight Attendant", "runtime": 45}


def episode(number, has_file=False):
    return {
        "id": 8000 + number,
        "seriesId": 200,
        "seasonNumber": 1,
        "episodeNumber": number,
        "title": f"Episode {number}",
        "hasFile": has_file,
    }


def release(title, size_gib, numbers, **extra):
    return {
        "guid": f"guid-{title}",
        "indexerId": 4,
        "indexer": "Indexer",
        "title": title,
        "size": int(size_gib * GIB),
        "quality": {"quality": {"name": "WEBDL-1080p"}},
        "protocol": "usenet",
        "age": extra.pop("age", 3),
        "episodeNumbers": numbers,
        **extra,
    }


RELEASES = [
    release("Show.S01E01.Tiny.H264", 0.5, [1]),
    release("Show.S01E01.AV1.1080p", 1.1, [1]),
    release("Show.S01E01.Small.H264", 1.5, [1]),
    release("Show.S01E01.Big.H264", 3.0, [1]),
    release("Show.S01E02E03.Both.H264", 2.0, [2, 3]),
    release("Show.S01.Pack.H264", 20, [], fullSeason=True),
]


def mock_season(router, episodes):
    router.get(f"{SONARR}/series").mock(return_value=httpx.Response(200, json=[SERIES]))
    router.get(f"{SONARR}/episode", params={"seriesId": "200"}).mock(
        return_value=httpx.Response(200, json=episodes)
    )


async def test_season_picks_search_once_and_pick_per_missing_episode():
    episodes = [episode(1), episode(2), episode(3, has_file=True)]
    with respx.mock() as router:
        mock_season(router, episodes)
        search = router.get(f"{SONARR}/release").mock(
            return_value=httpx.Response(200, json=RELEASES)
        )
        async with Client(server_for(radarr=None)) as client:
            data = await tool_data(
                client,
                "sonarr_season_picks",
                {"show": "Flight Attendant", "season_number": 1, "min_size_gib": 1},
            )
    assert len(search.calls) == 1
    params = search.calls[0].request.url.params
    assert (params["seriesId"], params["seasonNumber"]) == ("200", "1")
    assert data["series"] == "The Flight Attendant"
    assert data["episodes"] == 2
    assert (data["picked"], data["noPick"]) == (1, 1)
    assert data["seasonPacksSkipped"] == 1
    assert data["multiEpisodeSkipped"] == 1
    assert "1 GiB" in data["pickRule"]
    first, second = data["picks"]
    assert (first["#"], first["episode"]) == (1, "S01E01")
    assert first["release"] == "Show.S01E01.Small.H264"
    assert (first["found"], first["eligible"]) == (4, 3)
    assert first["guid"] == "guid-Show.S01E01.Small.H264"
    assert first["indexerId"] == 4
    assert second["episode"] == "S01E02"
    assert second["release"] is None
    assert second["found"] == 0
    assert set(first) == set(second)


async def test_season_picks_say_when_every_episode_has_a_file():
    with respx.mock(assert_all_called=False) as router:
        mock_season(router, [episode(1, has_file=True)])
        router.get(f"{SONARR}/series/200").mock(return_value=httpx.Response(200, json=SERIES))
        search = router.get(f"{SONARR}/release").mock(return_value=httpx.Response(200, json=[]))
        async with Client(server_for(radarr=None)) as client:
            data = await tool_data(
                client, "sonarr_season_picks", {"series_id": 200, "season_number": 1}
            )
    assert data["episodes"] == 0
    assert "already has a file" in data["note"]
    assert not search.calls


async def test_season_picks_reject_a_season_the_show_does_not_have():
    with respx.mock(assert_all_called=False) as router:
        mock_season(router, [episode(1)])
        router.get(f"{SONARR}/series/200").mock(return_value=httpx.Response(200, json=SERIES))
        async with Client(server_for(radarr=None)) as client:
            result = await client.call_tool(
                "sonarr_season_picks",
                {"series_id": 200, "season_number": 9},
                raise_on_error=False,
            )
    assert result.is_error
    assert "no season 9" in result.content[0].text


async def test_grab_releases_reports_each_release_and_keeps_going_after_a_failure():
    def respond(request):
        body = json.loads(request.content)
        if body["guid"] == "expired":
            return httpx.Response(404, json={"message": "Release not found in cache"})
        return httpx.Response(
            200,
            json={
                "title": "Show.S01E01.Small.H264",
                "size": int(1.5 * GIB),
                "quality": {"quality": {"name": "WEBDL-1080p"}},
                "indexer": "Indexer",
            },
        )

    with respx.mock() as router:
        post = router.post(f"{SONARR}/release").mock(side_effect=respond)
        async with Client(server_for(radarr=None)) as client:
            data = await tool_data(
                client,
                "sonarr_grab_releases",
                {
                    "releases": [
                        {"guid": "good", "indexer_id": 4},
                        {"guid": "expired", "indexer_id": 4},
                    ]
                },
            )
    assert len(post.calls) == 2
    assert (data["requested"], data["grabbed"], data["failed"]) == (2, 1, 1)
    good, bad = data["releases"]
    assert good["grabbed"] is True
    assert good["release"] == "Show.S01E01.Small.H264"
    assert good["sizeGiB"] == 1.5
    assert good["error"] is None
    assert bad["grabbed"] is False
    assert "not found" in bad["error"]
    assert set(good) == set(bad)


async def test_grab_releases_check_their_input_before_grabbing():
    ok = {"guid": "a", "indexer_id": 1}
    cases = {
        "empty": [],
        "too many": [{"guid": str(n), "indexer_id": 1} for n in range(26)],
        "duplicate": [ok, ok],
        "no indexer": [{"guid": "a"}],
        "blank guid": [{"guid": " ", "indexer_id": 1}],
    }
    with respx.mock(assert_all_called=False) as router:
        post = router.post(f"{SONARR}/release").mock(return_value=httpx.Response(200, json={}))
        async with Client(server_for(radarr=None)) as client:
            for name, releases in cases.items():
                result = await client.call_tool(
                    "sonarr_grab_releases", {"releases": releases}, raise_on_error=False
                )
                assert result.is_error, name
    assert not post.calls
