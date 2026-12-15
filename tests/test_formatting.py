import json

import pytest
from fastmcp.exceptions import ToolError

from arr_mcp.formatting import (
    choose_profile,
    choose_root,
    first_row,
    movie_card,
    movie_ratings,
    queue_card,
    series_card,
    series_lookup_card,
    table_rows,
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


def test_table_rows_give_every_row_the_same_columns_in_order():
    rows = table_rows(
        [
            {"title": "Heat", "year": 1995, "id": 1},
            {"title": "Alien", "quality": "Bluray-1080p", "id": 2},
            {"title": "Up", "year": 2009, "sizeGiB": 1.5, "id": 3},
        ]
    )
    assert [list(row) for row in rows] == [["#", "title", "year", "quality", "sizeGiB", "id"]] * 3
    assert [row["#"] for row in rows] == [1, 2, 3]
    assert rows[0]["quality"] is None
    assert rows[1]["year"] is None
    assert rows[2]["sizeGiB"] == 1.5
    assert table_rows([]) == []


def test_table_rows_number_from_start_and_pages_continue_the_count():
    rows = table_rows([{"title": "Heat"}, {"title": "Up"}], start=21)
    assert rows == [{"#": 21, "title": "Heat"}, {"#": 22, "title": "Up"}]
    assert first_row({"page": 2, "pageSize": 20, "total": 45}) == 21
    assert first_row({"page": 1, "pageSize": 20, "total": 3}) == 1


def test_movie_rows_lead_with_the_title_and_end_with_ids():
    card = movie_card(
        {
            "id": 3,
            "title": "The Matrix",
            "year": 1999,
            "tmdbId": 603,
            "hasFile": True,
            "sizeOnDisk": 2 * 1024**3,
            "movieFile": {"quality": {"quality": {"name": "Bluray-1080p"}}},
        }
    )
    keys = list(card)
    assert keys[:2] == ["title", "year"]
    assert keys[-2:] == ["id", "tmdbId"]
    assert card["sizeGiB"] == 2.0


def test_movie_ratings_read_radarr_scores_and_treat_zero_as_none():
    movie = {
        "ratings": {
            "imdb": {"votes": 1200, "value": 6.44, "type": "user"},
            "tmdb": {"votes": 900, "value": 6.1, "type": "user"},
            "metacritic": {"votes": 0, "value": 0, "type": "user"},
            "rottenTomatoes": {"votes": 0, "value": 42, "type": "user"},
        }
    }
    assert movie_ratings(movie) == {"rtScore": 42, "imdbRating": 6.4, "metacriticScore": None}
    unrated = {"rtScore": None, "imdbRating": None, "metacriticScore": None}
    assert movie_ratings({}) == unrated
    assert movie_ratings({"ratings": None}) == unrated
    assert movie_ratings({"ratings": {"rottenTomatoes": {"value": "85"}}}) == unrated
    assert movie_ratings({"ratings": {"rottenTomatoes": {"value": True}}}) == unrated


def test_movie_card_carries_ratings_and_drops_missing_ones():
    card = movie_card({"id": 1, "title": "Heat", "ratings": {"rottenTomatoes": {"value": 88}}})
    assert card["rtScore"] == 88
    assert "imdbRating" not in card
