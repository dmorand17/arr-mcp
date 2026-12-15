import json

import httpx
import respx
from fastmcp import Client

from tests.helpers import SONARR_URL, server_for, tool_data

SONARR = f"{SONARR_URL}/api/v3"
GIB = 1024**3

FILE = {
    "id": 12,
    "seriesId": 207,
    "seasonNumber": 1,
    "size": int(8 * GIB),
    "quality": {"quality": {"name": "Bluray-1080p"}},
    "mediaInfo": {"runTime": "1:00:00"},
}
EPISODE = {
    "id": 2,
    "seriesId": 207,
    "seasonNumber": 1,
    "episodeNumber": 2,
    "title": "46 Long",
    "episodeFileId": 12,
}
SERIES = {"id": 207, "title": "The Sopranos", "runtime": 55}


def release(title, size_gib, weight, **extra):
    return {
        "guid": f"guid-{title}",
        "indexerId": 4,
        "indexer": "Indexer",
        "title": title,
        "size": int(size_gib * GIB),
        "qualityWeight": weight,
        "quality": {"quality": {"name": extra.pop("quality", "WEBDL-1080p")}},
        "protocol": "torrent",
        "seeders": extra.pop("seeders", 10),
        "age": 3,
        "rejections": ["Existing file on disk is of equal or higher preference"],
        **extra,
    }


RELEASES = [
    release("Big.Remux", 30, 30, quality="Remux-1080p"),
    release("Small.720p", 1.2, 10, quality="WEBDL-720p"),
    release("Good.1080p", 3.1, 20, seeders=50),
    release("Good.1080p.Fewer", 3.0, 20, seeders=5),
    release("Season.Pack", 3.5, 20, fullSeason=True),
]


def mock_file(router):
    router.get(f"{SONARR}/episodefile/12").mock(return_value=httpx.Response(200, json=FILE))
    router.get(f"{SONARR}/episode", params={"episodeFileId": "12"}).mock(
        return_value=httpx.Response(200, json=[EPISODE])
    )
    router.get(f"{SONARR}/series/207").mock(return_value=httpx.Response(200, json=SERIES))


async def test_releases_list_smaller_copies_best_first_and_numbered():
    with respx.mock() as router:
        mock_file(router)
        search = router.get(f"{SONARR}/release").mock(
            return_value=httpx.Response(200, json=RELEASES)
        )
        async with Client(server_for(radarr=None)) as client:
            data = await tool_data(
                client, "sonarr_episode_releases", {"episode_file_id": 12, "sort": "quality"}
            )
    assert search.calls[0].request.url.params["episodeId"] == "2"
    assert data["series"] == "The Sopranos"
    assert data["episode"] == "S01E02"
    assert data["limitGiB"] == 4.0
    assert data["current"] == {
        "sizeGiB": 8.0,
        "gibPerHour": 8.0,
        "quality": "Bluray-1080p",
        "episodeFileId": 12,
    }
    assert data["releasesFound"] == 5
    assert data["seasonPacksSkipped"] == 1
    assert data["fitting"] == 3
    rows = data["releases"]
    assert [row["release"] for row in rows] == ["Good.1080p", "Good.1080p.Fewer", "Small.720p"]
    assert [row["#"] for row in rows] == [1, 2, 3]
    assert rows[0]["fits"] is True
    assert rows[0]["guid"] == "guid-Good.1080p"
    assert rows[0]["indexerId"] == 4
    assert rows[0]["gibPerHour"] == 3.1
    assert rows[0]["rejection"].startswith("Existing file")


async def test_releases_can_include_larger_and_take_an_episode_or_flat_size():
    with respx.mock() as router:
        router.get(f"{SONARR}/episode/2").mock(
            return_value=httpx.Response(200, json={**EPISODE, "runtime": 30})
        )
        router.get(f"{SONARR}/series/207").mock(return_value=httpx.Response(200, json=SERIES))
        router.get(f"{SONARR}/release").mock(return_value=httpx.Response(200, json=RELEASES))
        async with Client(server_for(radarr=None)) as client:
            half_hour = await tool_data(
                client,
                "sonarr_episode_releases",
                {"episode_id": 2, "include_larger": True, "sort": "quality"},
            )
            flat = await tool_data(
                client,
                "sonarr_episode_releases",
                {"episode_id": 2, "max_size_gib": 3.05, "sort": "quality"},
            )
    assert half_hour["limitGiB"] == 2.0
    assert [row["release"] for row in half_hour["releases"]] == [
        "Small.720p",
        "Big.Remux",
        "Good.1080p",
        "Good.1080p.Fewer",
    ]
    assert [row["fits"] for row in half_hour["releases"]] == [True, False, False, False]
    assert [row["release"] for row in flat["releases"]] == ["Good.1080p.Fewer", "Small.720p"]


async def test_releases_need_exactly_one_target():
    async with Client(server_for(radarr=None)) as client:
        result = await client.call_tool(
            "sonarr_episode_releases",
            {"episode_file_id": 12, "episode_id": 2},
            raise_on_error=False,
        )
    assert result.is_error


async def test_grab_with_replace_grabs_then_deletes_the_large_file():
    with respx.mock(assert_all_called=False) as router:
        mock_file(router)
        grab = router.post(f"{SONARR}/release").mock(
            return_value=httpx.Response(
                200, json={**RELEASES[2], "episodeIds": [2], "mappedEpisodeInfo": [{"id": 2}]}
            )
        )
        delete = router.delete(f"{SONARR}/episodefile/12").mock(return_value=httpx.Response(200))
        async with Client(server_for(radarr=None)) as client:
            data = await tool_data(
                client,
                "sonarr_grab_release",
                {"guid": "guid-Good.1080p", "indexer_id": 4, "replace_episode_file_id": 12},
            )
    assert json.loads(grab.calls[0].request.content) == {
        "guid": "guid-Good.1080p",
        "indexerId": 4,
    }
    assert delete.called
    assert data["grabbed"] is True
    assert data["release"] == "Good.1080p"
    assert data["replaced"] is True
    assert data["deleted"]["episodeFileId"] == 12


async def test_grab_keeps_the_file_when_the_release_is_for_other_episodes():
    with respx.mock(assert_all_called=False) as router:
        mock_file(router)
        router.post(f"{SONARR}/release").mock(
            return_value=httpx.Response(200, json={**RELEASES[2], "episodeIds": [9]})
        )
        delete = router.delete(f"{SONARR}/episodefile/12").mock(return_value=httpx.Response(200))
        async with Client(server_for(radarr=None)) as client:
            data = await tool_data(
                client,
                "sonarr_grab_release",
                {"guid": "guid-Good.1080p", "indexer_id": 4, "replace_episode_file_id": 12},
            )
    assert not delete.called
    assert data["replaced"] is False
    assert data["kept"]["episodeFileId"] == 12


async def test_grab_failure_deletes_nothing_and_plain_grab_keeps_files():
    with respx.mock(assert_all_called=False) as router:
        mock_file(router)
        router.post(f"{SONARR}/release").mock(
            return_value=httpx.Response(
                404, json={"message": "Couldn't find requested release in cache"}
            )
        )
        delete = router.delete(f"{SONARR}/episodefile/12").mock(return_value=httpx.Response(200))
        async with Client(server_for(radarr=None)) as client:
            failed = await client.call_tool(
                "sonarr_grab_release",
                {"guid": "old", "indexer_id": 4, "replace_episode_file_id": 12},
                raise_on_error=False,
            )
    assert failed.is_error
    assert not delete.called
    with respx.mock() as router:
        router.post(f"{SONARR}/release").mock(return_value=httpx.Response(200, json=RELEASES[1]))
        async with Client(server_for(radarr=None)) as client:
            plain = await tool_data(
                client, "sonarr_grab_release", {"guid": "guid-Small.720p", "indexer_id": 4}
            )
    assert plain == {
        "grabbed": True,
        "release": "Small.720p",
        "sizeGiB": 1.2,
        "quality": "WEBDL-720p",
        "indexer": "Indexer",
        "protocol": "torrent",
    }


PROFILE = {
    "id": 6,
    "name": "MyProfile",
    "minFormatScore": 0,
    "items": [
        {"quality": {"id": 7, "name": "Remux-1080p"}, "allowed": False, "items": []},
        {"quality": {"id": 3, "name": "WEBDL-1080p"}, "allowed": True, "items": []},
        {
            "id": 1001,
            "name": "WEB 720p",
            "allowed": True,
            "items": [{"quality": {"id": 5, "name": "WEBDL-720p"}, "allowed": True}],
        },
    ],
}


def aged(title, size_gib, quality_id, age_hours, **extra):
    names = {7: "Remux-1080p", 3: "WEBDL-1080p", 5: "WEBDL-720p", 9: "HDTV-480p"}
    item = release(title, size_gib, 10, quality=names[quality_id], **extra)
    item["quality"]["quality"]["id"] = quality_id
    item["ageHours"] = age_hours
    item["age"] = age_hours // 24
    return item


AGED = [
    aged("Old.Small.1080p", 1.5, 3, 900),
    aged("New.Remux", 3.0, 7, 2),
    aged("New.1080p", 3.5, 3, 5),
    aged("Mid.720p", 0.9, 5, 50),
    aged("Too.Big.1080p", 6.0, 3, 1),
]


async def test_releases_default_to_newest_in_profile_with_the_smallest_pick():
    with respx.mock() as router:
        router.get(f"{SONARR}/episodefile/12").mock(return_value=httpx.Response(200, json=FILE))
        router.get(f"{SONARR}/episode", params={"episodeFileId": "12"}).mock(
            return_value=httpx.Response(200, json=[EPISODE])
        )
        router.get(f"{SONARR}/series/207").mock(
            return_value=httpx.Response(200, json={**SERIES, "qualityProfileId": 6})
        )
        router.get(f"{SONARR}/qualityprofile/6").mock(
            return_value=httpx.Response(200, json=PROFILE)
        )
        router.get(f"{SONARR}/release").mock(return_value=httpx.Response(200, json=AGED))
        async with Client(server_for(radarr=None)) as client:
            data = await tool_data(client, "sonarr_episode_releases", {"episode_file_id": 12})
            wide = await tool_data(
                client,
                "sonarr_episode_releases",
                {"episode_file_id": 12, "include_outside_profile": True, "include_larger": True},
            )
    assert data["qualityProfile"] == "MyProfile"
    assert data["sort"] == "age"
    assert data["inProfile"] == 4
    rows = data["releases"]
    assert [row["release"] for row in rows] == ["New.1080p", "Mid.720p", "Old.Small.1080p"]
    assert all(row["inProfile"] and row["fits"] for row in rows)
    assert rows[0]["smallerThanCurrent"] is True
    assert data["pick"]["release"] == "Mid.720p"
    assert data["pick"]["#"] == 2
    assert data["pick"]["guid"] == "guid-Mid.720p"
    assert [row["release"] for row in wide["releases"]] == [
        "New.1080p",
        "Mid.720p",
        "Old.Small.1080p",
        "Too.Big.1080p",
        "New.Remux",
    ]
    assert wide["releases"][-1]["inProfile"] is False


async def test_releases_sort_by_size_and_refuse_an_unknown_sort():
    with respx.mock(assert_all_called=False) as router:
        mock_file(router)
        router.get(f"{SONARR}/release").mock(return_value=httpx.Response(200, json=AGED))
        async with Client(server_for(radarr=None)) as client:
            data = await tool_data(
                client, "sonarr_episode_releases", {"episode_file_id": 12, "sort": "size"}
            )
            bad = await client.call_tool(
                "sonarr_episode_releases",
                {"episode_file_id": 12, "sort": "seeders"},
                raise_on_error=False,
            )
    # No quality profile on the series, so every quality counts as in profile.
    assert [row["release"] for row in data["releases"]] == [
        "Mid.720p",
        "Old.Small.1080p",
        "New.Remux",
        "New.1080p",
    ]
    assert data["pick"]["#"] == 1
    assert bad.is_error


MIB = 1024**2


def silo(title, size_mib, quality_id, age_days, **extra):
    names = {3: "WEBDL-1080p", 5: "WEBDL-720p", 7: "Remux-1080p"}
    item = release(title, size_mib * MIB / GIB, 10, quality=names[quality_id], **extra)
    item["quality"]["quality"]["id"] = quality_id
    item["age"] = age_days
    item["ageHours"] = age_days * 24
    return item


SILO = [
    silo("Silo.S03E10.Troy.1080p.WEBRip.DS4K.AV1.Opus.5.1-heTOrico", 1331, 3, 60),
    silo("Silo.S03E10.Troy.1080p.WEBRip.Ds4k.Av1.Opus.5.1-HETORICO", 1330, 3, 60),
    silo("Silo.S03E10.Troy.1080p.WEBRip.10bit.EAC3.5.1.x265-iVy", 888, 3, 70),
    silo("Silo.S03E10.1080p.ATVP.WEB-DL.DUAL.DDP5.1.Atmos.H.264-TURG", 6144, 3, 97),
    silo("Silo.S03E10.1080p.ATVP.WEBRip.HEVC.10bit.AAC5.1-LuCY", 880, 3, 97),
    silo("Silo.S03E10.Troy.2160p.10bit.ATVP.WEB-DL.DDP5.1.HEVC-Vyndros", 3277, 7, 100),
    silo("Silo.S03E10.Troy.1080p.WEBRip.10bit.DDP5.1.x265-NEONOIR", 726, 3, 101),
]


def mock_profiled_file(router, releases):
    router.get(f"{SONARR}/episodefile/12").mock(return_value=httpx.Response(200, json=FILE))
    router.get(f"{SONARR}/episode", params={"episodeFileId": "12"}).mock(
        return_value=httpx.Response(200, json=[EPISODE])
    )
    router.get(f"{SONARR}/series/207").mock(
        return_value=httpx.Response(200, json={**SERIES, "qualityProfileId": 6})
    )
    router.get(f"{SONARR}/qualityprofile/6").mock(return_value=httpx.Response(200, json=PROFILE))
    router.get(f"{SONARR}/release").mock(return_value=httpx.Response(200, json=releases))


async def test_pick_is_the_smallest_playable_among_the_newest():
    with respx.mock() as router:
        mock_profiled_file(router, SILO)
        async with Client(server_for(radarr=None)) as client:
            data = await tool_data(client, "sonarr_episode_releases", {"episode_file_id": 12})
            narrow = await tool_data(
                client, "sonarr_episode_releases", {"episode_file_id": 12, "pick_from_newest": 3}
            )
    rows = data["releases"]
    assert [row["release"].rsplit("-", 1)[1] for row in rows] == [
        "HETORICO",
        "heTOrico",
        "iVy",
        "LuCY",
        "NEONOIR",
    ]
    assert [row["codec"] for row in rows[:3]] == ["AV1", "AV1", "HEVC"]
    assert [row["playable"] for row in rows[:3]] == [False, False, True]
    # The Remux-1080p 2160p copy is outside the profile; the 6 GiB H.264 copy is over the limit.
    assert all("Vyndros" not in row["release"] and "TURG" not in row["release"] for row in rows)
    assert data["pick"]["release"].endswith("NEONOIR")
    assert data["pick"]["codec"] == "HEVC"
    assert data["pick"]["#"] == 5
    assert data["pickRule"].startswith("Smallest in-profile release among the newest 25")
    assert "AV1" in data["pickRule"]
    # Only the newest three: both AV1 copies are skipped, so the 888 MiB x265 copy wins.
    assert narrow["pick"]["release"].endswith("x265-iVy")
    assert narrow["pick"]["#"] == 3
    assert "newest 3" in narrow["pickRule"]


async def test_pick_is_empty_when_the_newest_are_all_av1():
    with respx.mock() as router:
        mock_profiled_file(router, SILO)
        async with Client(server_for(radarr=None)) as client:
            data = await tool_data(
                client, "sonarr_episode_releases", {"episode_file_id": 12, "pick_from_newest": 2}
            )
    assert "pick" not in data
    assert "newest 2" in data["note"]
    assert "pick_from_newest" in data["note"]


def test_release_codec_reads_the_name():
    from arr_mcp.formatting import release_codec, release_playable

    cases = {
        "Show.S01E01.1080p.WEB.h264-GRP": "H.264",
        "Show.S01E01.1080p.WEB-DL.DDP5.1.H.264-GRP": "H.264",
        "Show.S01E01.720p.BluRay.x264-GRP": "H.264",
        "Show.S01E01.1080p.WEBRip.x265-GRP": "HEVC",
        "Show.S01E01.1080p.WEB.H.265-GRP": "HEVC",
        "Show.S01E01.1080p.WEBRip.HEVC.10bit-GRP": "HEVC",
        "Show.S01E01.1080p.WEBRip.AV1.Opus-GRP": "AV1",
        "Show.S01E01.1080p.WEBRip.Av1-GRP": "AV1",
        "Show.S01E01.1080p.WEB.VVC-GRP": "VVC",
        "Show.S01E01.1080p.WEB-DL-GRP": None,
        "Savvy.S01E01.1080p.WEB-DL-GRP": None,
    }
    for title, codec in cases.items():
        assert release_codec({"title": title}) == codec, title
    assert release_playable({"title": "Show.S01E01.1080p.WEB-DL-GRP"}) is True
    assert release_playable({"title": "Show.S01E01.AV1-GRP"}) is False
