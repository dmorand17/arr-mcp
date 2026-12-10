import json

import pytest
from fastmcp.exceptions import ToolError

from servarr_mcp.formatting import (
    choose_profile,
    choose_root,
    queue_card,
    series_card,
    series_lookup_card,
)


def test_profile_default_prefers_1080p_then_any_then_asks():
    profiles = [
        {"id": 1, "name": "Any"},
        {"id": 4, "name": "HD-1080p"},
        {"id": 9, "name": "Remux-2160p"},
    ]
    assert choose_profile(profiles, None)["id"] == 4
    assert choose_profile(profiles, 9)["name"] == "Remux-2160p"
    assert choose_profile([{"id": 3, "name": "Kids"}], None)["id"] == 3
    with pytest.raises(ToolError, match="quality_profile_id"):
        choose_profile([{"id": 1, "name": "Kids"}, {"id": 2, "name": "Doug"}], None)
    with pytest.raises(ToolError, match="99"):
        choose_profile(profiles, 99)


def test_root_default_uses_the_fullest_accessible_disk():
    folders = [
        {"id": 1, "path": "/tv", "accessible": True, "freeSpace": 10},
        {"id": 2, "path": "/tank/tv/", "accessible": True, "freeSpace": 50},
        {"id": 3, "path": "/broken", "accessible": False, "freeSpace": 999},
    ]
    assert choose_root(folders, None)["path"] == "/tank/tv/"
    assert choose_root(folders, "/tv/")["id"] == 1
    assert choose_root([{"id": 1, "path": "/tv", "freeSpace": 1}], None)["id"] == 1
    with pytest.raises(ToolError, match="/nope"):
        choose_root(folders, "/nope")


def test_cards_stay_compact_and_skip_indexer():
    card = series_card(
        {
            "id": 1,
            "title": "Breaking Bad",
            "year": 2008,
            "tvdbId": 81189,
            "overview": "UNIQUE_OVERVIEW_TEXT",
            "images": [{"url": "http://example.test/poster.jpg"}],
            "statistics": {"episodeFileCount": 62, "episodeCount": 62, "percentOfEpisodes": 100},
        }
    )
    blob = json.dumps(card)
    assert "UNIQUE_OVERVIEW_TEXT" not in blob
    assert "poster.jpg" not in blob
    assert card["episodeFileCount"] == 62

    lookup = series_lookup_card(
        {
            "title": "Breaking Bad",
            "tvdbId": 81189,
            "overview": "A " + ("long " * 80) + "story",
            "id": 0,
        }
    )
    assert lookup["inLibrary"] is False
    assert lookup["overview"].endswith("...")

    queue = queue_card(
        {
            "id": 7,
            "title": "Release.Name",
            "indexer": "DO-NOT-LEAK-INDEXER",
            "size": 1000,
            "sizeleft": 250,
            "status": "downloading",
            "series": {"id": 1, "title": "Breaking Bad"},
            "episode": {"id": 9, "seasonNumber": 1, "episodeNumber": 1, "title": "Pilot"},
            "quality": {"quality": {"name": "Bluray-1080p"}},
        },
        parent_key="series",
    )
    assert "DO-NOT-LEAK-INDEXER" not in json.dumps(queue)
    assert queue["episode"] == "S01E01"
    assert queue["progressPercent"] == 75.0
