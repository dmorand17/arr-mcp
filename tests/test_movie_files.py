import json

import httpx
import pytest
import respx
from fastmcp import Client

from tests.helpers import RADARR_URL, server_for, tool_data

API = f"{RADARR_URL}/api/v3"
GIB = 1024**3


def _server():
    return server_for(sonarr=None)


def movie_file(file_id, movie_id, size_gib, quality="Bluray-1080p", **extra):
    return {
        "id": file_id,
        "movieId": movie_id,
        "size": int(size_gib * GIB),
        "relativePath": f"Movie {movie_id}.mkv",
        "quality": {"quality": {"id": 7, "name": quality}},
        "mediaInfo": {"resolution": "1920x1080", "videoCodec": "x265", "runTime": "2:00:00"},
        **extra,
    }


MOVIES = [
    {
        "id": 1,
        "title": "Small",
        "year": 2001,
        "runtime": 90,
        "hasFile": True,
        "monitored": True,
        "sizeOnDisk": int(2 * GIB),
        "movieFile": movie_file(11, 1, 2),
    },
    {
        "id": 2,
        "title": "Huge",
        "year": 2002,
        "runtime": 120,
        "hasFile": True,
        "monitored": True,
        "sizeOnDisk": int(60 * GIB),
        "qualityProfileId": 7,
        "movieFile": movie_file(12, 2, 60, quality="Remux-2160p"),
    },
    {
        "id": 3,
        "title": "No File Field",
        "year": 2003,
        "runtime": 100,
        "hasFile": True,
        "sizeOnDisk": int(20 * GIB),
    },
    {"id": 4, "title": "Missing", "year": 2004, "hasFile": False, "sizeOnDisk": 0},
]


async def test_largest_movies_rank_by_size_and_read_a_missing_file():
    with respx.mock() as router:
        router.get(f"{API}/movie").mock(return_value=httpx.Response(200, json=MOVIES))
        files = router.get(f"{API}/moviefile").mock(
            return_value=httpx.Response(200, json=[movie_file(13, 3, 20)])
        )
        async with Client(_server()) as client:
            data = await tool_data(client, "radarr_largest_movies")
            big = await tool_data(client, "radarr_largest_movies", {"min_size_gib": 30})
            top = await tool_data(client, "radarr_largest_movies", {"limit": 1})
    assert data["moviesInLibrary"] == 4
    assert data["matched"] == 3
    assert data["librarySizeGiB"] == 82.0
    rows = data["movies"]
    assert [row["title"] for row in rows] == ["Huge", "No File Field", "Small"]
    assert [row["#"] for row in rows] == [1, 2, 3]
    assert rows[0]["sizeGiB"] == 60.0
    assert rows[0]["runtimeMinutes"] == 120
    assert rows[0]["gibPerHour"] == 30.0
    assert rows[0]["quality"] == "Remux-2160p"
    assert rows[0]["resolution"] == "1920x1080"
    assert rows[0]["movieId"] == 2
    assert rows[0]["movieFileId"] == 12
    assert rows[1]["movieFileId"] == 13
    assert files.calls[0].request.url.params["movieId"] == "3"
    assert [row["title"] for row in big["movies"]] == ["Huge"]
    assert top["returned"] == 1
    assert top["truncated"] is True


def rated(movie_id, title, size_gib, rt=None, imdb=None):
    ratings = {}
    if rt is not None:
        ratings["rottenTomatoes"] = {"votes": 0, "value": rt, "type": "user"}
    if imdb is not None:
        ratings["imdb"] = {"votes": 1000, "value": imdb, "type": "user"}
    return {
        "id": movie_id,
        "title": title,
        "year": 2000 + movie_id,
        "runtime": 120,
        "hasFile": True,
        "sizeOnDisk": int(size_gib * GIB),
        "movieFile": movie_file(100 + movie_id, movie_id, size_gib),
        "ratings": ratings,
    }


RATED = [
    rated(1, "Fresh Giant", 40, rt=94, imdb=8.1),
    rated(2, "Rotten Giant", 35, rt=22, imdb=5.4),
    rated(3, "Unscored Giant", 30),
    rated(4, "Borderline", 25, rt=50),
    rated(5, "Zero Means None", 20, rt=0),
    rated(6, "Small And Rotten", 3, rt=10),
    rated(7, "Rotten Mid", 12, rt=49),
]


async def test_largest_movies_show_ratings_and_filter_by_rotten_tomatoes():
    with respx.mock() as router:
        router.get(f"{API}/movie").mock(return_value=httpx.Response(200, json=RATED))
        async with Client(_server()) as client:
            every = await tool_data(client, "radarr_largest_movies")
            rotten = await tool_data(
                client, "radarr_largest_movies", {"rt_below": 50, "min_size_gib": 5}
            )
    rows = {row["title"]: row for row in every["movies"]}
    assert rows["Fresh Giant"]["rtScore"] == 94
    assert rows["Fresh Giant"]["imdbRating"] == 8.1
    assert rows["Unscored Giant"]["rtScore"] is None
    assert rows["Zero Means None"]["rtScore"] is None
    assert "rtBelow" not in every
    assert "noRtScore" not in every
    # Under 50 and at least 5 GiB, largest first. 50 itself is not below 50.
    assert [row["title"] for row in rotten["movies"]] == ["Rotten Giant", "Rotten Mid"]
    assert [row["#"] for row in rotten["movies"]] == [1, 2]
    assert rotten["rtBelow"] == 50
    assert rotten["noRtScore"] == 2
    assert rotten["matched"] == 2
    assert rotten["truncated"] is False


@pytest.mark.parametrize("bad", [0, 101])
async def test_largest_movies_refuse_a_bad_rt_cutoff(bad):
    async with Client(_server()) as client:
        result = await client.call_tool(
            "radarr_largest_movies", {"rt_below": bad}, raise_on_error=False
        )
    assert result.is_error


async def test_largest_movies_refuse_a_bad_minimum():
    async with Client(_server()) as client:
        result = await client.call_tool(
            "radarr_largest_movies", {"min_size_gib": 0}, raise_on_error=False
        )
    assert result.is_error


async def test_delete_movie_file_reports_what_it_removed_and_can_search():
    with respx.mock() as router:
        router.get(f"{API}/moviefile/12").mock(
            return_value=httpx.Response(200, json=movie_file(12, 2, 60))
        )
        router.get(f"{API}/movie/2").mock(return_value=httpx.Response(200, json=MOVIES[1]))
        removed = router.delete(f"{API}/moviefile/12").mock(return_value=httpx.Response(200))
        command = router.post(f"{API}/command").mock(
            return_value=httpx.Response(201, json={"id": 9, "name": "MoviesSearch"})
        )
        async with Client(_server()) as client:
            plain = await tool_data(client, "radarr_delete_movie_file", {"movie_file_id": 12})
            searched = await tool_data(
                client, "radarr_delete_movie_file", {"movie_file_id": 12, "search_after": True}
            )
    assert removed.call_count == 2
    assert plain["deleted"] is True
    assert plain["title"] == "Huge"
    assert plain["sizeGiB"] == 60.0
    assert plain["movieFileId"] == 12
    assert "monitored" in plain["note"]
    assert command.call_count == 1
    assert json.loads(command.calls[0].request.content) == {
        "name": "MoviesSearch",
        "movieIds": [2],
    }
    assert searched["searchQueued"] is True


async def test_delete_movie_file_refuses_an_unknown_id_and_deletes_nothing():
    with respx.mock(assert_all_called=False) as router:
        router.get(f"{API}/moviefile/99").mock(
            return_value=httpx.Response(404, json={"message": "NotFound"})
        )
        removed = router.delete(url__regex=rf"{API}/moviefile/\d+").mock(
            return_value=httpx.Response(200)
        )
        async with Client(_server()) as client:
            result = await client.call_tool(
                "radarr_delete_movie_file", {"movie_file_id": 99}, raise_on_error=False
            )
    assert result.is_error
    assert removed.call_count == 0


PROFILE = {
    "id": 7,
    "name": "MyProfile",
    "minFormatScore": 10,
    "items": [
        {"quality": {"id": 19, "name": "Remux-2160p"}, "allowed": False, "items": []},
        {
            "id": 1002,
            "name": "WEB 1080p",
            "allowed": True,
            "items": [
                {"quality": {"id": 3, "name": "WEBDL-1080p"}, "allowed": True},
                {"quality": {"id": 15, "name": "WEBRip-1080p"}, "allowed": True},
            ],
        },
        {"quality": {"id": 7, "name": "Bluray-1080p"}, "allowed": True, "items": []},
    ],
}


def offer(title, size_gib, quality_id, age_hours, score=20):
    names = {19: "Remux-2160p", 3: "WEBDL-1080p", 15: "WEBRip-1080p", 7: "Bluray-1080p"}
    return {
        "guid": f"guid-{title}",
        "indexerId": 2,
        "indexer": "Indexer",
        "title": title,
        "size": int(size_gib * GIB),
        "quality": {"quality": {"id": quality_id, "name": names[quality_id]}},
        "qualityWeight": quality_id,
        "customFormatScore": score,
        "protocol": "usenet",
        "ageHours": age_hours,
        "age": age_hours // 24,
        "rejections": [{"reason": "Not an upgrade for existing movie file"}],
    }


OFFERS = [
    offer("Old.Bluray", 9.0, 7, 4000),
    offer("New.Remux", 55.0, 19, 3),
    offer("Fresh.WEB", 6.5, 3, 10),
    offer("Tiny.WEBRip", 4.2, 15, 200),
    offer("Low.Score.WEB", 2.0, 3, 20, score=0),
]


def mock_movie(router):
    router.get(f"{API}/movie/2").mock(return_value=httpx.Response(200, json=MOVIES[1]))
    router.get(f"{API}/qualityprofile/7").mock(return_value=httpx.Response(200, json=PROFILE))


async def test_movie_releases_newest_first_in_profile_with_the_smallest_pick():
    with respx.mock() as router:
        mock_movie(router)
        search = router.get(f"{API}/release").mock(return_value=httpx.Response(200, json=OFFERS))
        async with Client(_server()) as client:
            data = await tool_data(client, "radarr_movie_releases", {"movie_id": 2})
            wide = await tool_data(
                client,
                "radarr_movie_releases",
                {"movie_id": 2, "include_outside_profile": True, "sort": "size"},
            )
    assert search.calls[0].request.url.params["movieId"] == "2"
    assert data["title"] == "Huge"
    assert data["qualityProfile"] == "MyProfile"
    assert data["minFormatScore"] == 10
    assert data["current"] == {
        "sizeGiB": 60.0,
        "gibPerHour": 30.0,
        "quality": "Remux-2160p",
        "movieFileId": 12,
    }
    assert data["releasesFound"] == 5
    assert data["inProfile"] == 3
    rows = data["releases"]
    assert [row["release"] for row in rows] == ["Fresh.WEB", "Tiny.WEBRip", "Old.Bluray"]
    assert all(row["inProfile"] for row in rows)
    assert rows[0]["smallerThanCurrent"] is True
    assert rows[0]["gibPerHour"] == 3.25
    assert rows[0]["rejection"].startswith("Not an upgrade")
    assert data["pick"]["release"] == "Tiny.WEBRip"
    assert data["pick"]["#"] == 2
    assert data["pick"]["guid"] == "guid-Tiny.WEBRip"
    assert data["pick"]["indexerId"] == 2
    assert [row["release"] for row in wide["releases"]] == [
        "Tiny.WEBRip",
        "Fresh.WEB",
        "Old.Bluray",
        "Low.Score.WEB",
        "New.Remux",
    ]
    assert wide["pick"]["release"] == "Tiny.WEBRip"


async def test_movie_releases_refuse_an_unknown_sort_without_searching():
    with respx.mock(assert_all_called=False) as router:
        search = router.get(f"{API}/release").mock(return_value=httpx.Response(200, json=[]))
        async with Client(_server()) as client:
            result = await client.call_tool(
                "radarr_movie_releases", {"movie_id": 2, "sort": "seeders"}, raise_on_error=False
            )
    assert result.is_error
    assert search.call_count == 0


async def test_grab_with_replace_grabs_then_deletes_the_large_movie_file():
    with respx.mock() as router:
        router.get(f"{API}/moviefile/12").mock(
            return_value=httpx.Response(200, json=movie_file(12, 2, 60))
        )
        router.get(f"{API}/movie/2").mock(return_value=httpx.Response(200, json=MOVIES[1]))
        grab = router.post(f"{API}/release").mock(
            return_value=httpx.Response(200, json={**OFFERS[3], "mappedMovieId": 2})
        )
        delete = router.delete(f"{API}/moviefile/12").mock(return_value=httpx.Response(200))
        async with Client(_server()) as client:
            data = await tool_data(
                client,
                "radarr_grab_release",
                {"guid": "guid-Tiny.WEBRip", "indexer_id": 2, "replace_movie_file_id": 12},
            )
    assert json.loads(grab.calls[0].request.content) == {
        "guid": "guid-Tiny.WEBRip",
        "indexerId": 2,
        "movieId": 2,
    }
    assert delete.call_count == 1
    assert data["grabbed"] is True
    assert data["replaced"] is True
    assert data["sizeGiB"] == 4.2
    assert data["deleted"]["movieFileId"] == 12
    assert data["deleted"]["title"] == "Huge"


async def test_grab_keeps_the_file_when_radarr_maps_another_movie():
    with respx.mock(assert_all_called=False) as router:
        router.get(f"{API}/moviefile/12").mock(
            return_value=httpx.Response(200, json=movie_file(12, 2, 60))
        )
        router.get(f"{API}/movie/2").mock(return_value=httpx.Response(200, json=MOVIES[1]))
        router.post(f"{API}/release").mock(
            return_value=httpx.Response(200, json={**OFFERS[3], "mappedMovieId": 5})
        )
        delete = router.delete(f"{API}/moviefile/12").mock(return_value=httpx.Response(200))
        async with Client(_server()) as client:
            data = await tool_data(
                client,
                "radarr_grab_release",
                {"guid": "guid-x", "indexer_id": 2, "replace_movie_file_id": 12},
            )
    assert delete.call_count == 0
    assert data["replaced"] is False
    assert data["kept"]["movieFileId"] == 12


async def test_grab_refuses_a_file_of_another_movie_and_grabs_nothing():
    with respx.mock(assert_all_called=False) as router:
        router.get(f"{API}/moviefile/12").mock(
            return_value=httpx.Response(200, json=movie_file(12, 2, 60))
        )
        router.get(f"{API}/movie/2").mock(return_value=httpx.Response(200, json=MOVIES[1]))
        grab = router.post(f"{API}/release").mock(return_value=httpx.Response(200, json={}))
        delete = router.delete(url__regex=rf"{API}/moviefile/\d+").mock(
            return_value=httpx.Response(200)
        )
        async with Client(_server()) as client:
            result = await client.call_tool(
                "radarr_grab_release",
                {"guid": "guid-x", "indexer_id": 2, "movie_id": 9, "replace_movie_file_id": 12},
                raise_on_error=False,
            )
    assert result.is_error
    assert grab.call_count == 0
    assert delete.call_count == 0


async def test_radarr_file_tools_are_marked_by_what_they_do():
    async with Client(_server()) as client:
        tools = {tool.name: tool for tool in await client.list_tools()}
    for name in ("radarr_largest_movies", "radarr_movie_releases"):
        assert tools[name].description.startswith("Read-only")
        assert tools[name].annotations.read_only_hint is True
    for name in ("radarr_delete_movie_file", "radarr_grab_release"):
        assert tools[name].description.startswith("WRITE, DESTRUCTIVE")
        assert tools[name].annotations.read_only_hint is False
        assert tools[name].annotations.destructive_hint is True


async def test_movie_releases_pick_skips_av1_and_looks_only_at_the_newest():
    offers = [*OFFERS, offer("Newest.Small.1080p.WEBRip.AV1-GRP", 1.0, 15, 1)]
    with respx.mock() as router:
        mock_movie(router)
        router.get(f"{API}/release").mock(return_value=httpx.Response(200, json=offers))
        async with Client(_server()) as client:
            data = await tool_data(client, "radarr_movie_releases", {"movie_id": 2})
            narrow = await tool_data(
                client, "radarr_movie_releases", {"movie_id": 2, "pick_from_newest": 2}
            )
            only_av1 = await tool_data(
                client, "radarr_movie_releases", {"movie_id": 2, "pick_from_newest": 1}
            )
    rows = data["releases"]
    assert rows[0]["release"] == "Newest.Small.1080p.WEBRip.AV1-GRP"
    assert rows[0]["codec"] == "AV1"
    assert rows[0]["playable"] is False
    assert all(row["playable"] for row in rows[1:])
    assert data["pick"]["release"] == "Tiny.WEBRip"
    assert data["pickRule"].startswith("Smallest in-profile release among the newest 25")
    assert narrow["pick"]["release"] == "Fresh.WEB"
    assert narrow["pick"]["#"] == 2
    assert "pick" not in only_av1
    assert "pick_from_newest" in only_av1["note"]
