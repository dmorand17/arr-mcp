"""Compact *arr payloads for a model, plus sensible add defaults."""

from __future__ import annotations

import re
from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta, timezone
from typing import Any

from fastmcp.exceptions import ToolError

_PROFILE_PREFERENCE = (
    "hd-1080p",
    "hd - 1080p",
    "1080p",
    "ultra-hd",
    "ultrahd",
    "hd-720p",
    "hd - 720p",
    "720p",
    "any",
)


def gib(num: int | float | None) -> float | None:
    if num is None:
        return None
    return round(float(num) / 1024**3, 2)


def average_gib(total: Any, count: Any) -> float | None:
    """Average size of one file in GiB, or None without a size or a file count."""
    if not isinstance(total, int | float) or not isinstance(count, int) or count < 1:
        return None
    if total <= 0:
        return None
    return gib(total / count)


def episode_code(season: int | None, episode: int | None) -> str | None:
    if season is None or episode is None:
        return None
    return f"S{int(season):02d}E{int(episode):02d}"


def truncate(text: str | None, limit: int = 280) -> str | None:
    if not text:
        return None
    collapsed = " ".join(str(text).split())
    if len(collapsed) <= limit:
        return collapsed
    return collapsed[: limit - 3].rstrip() + "..."


def drop_none(item: dict[str, Any]) -> dict[str, Any]:
    return {key: value for key, value in item.items() if value is not None}


def table_rows(cards: list[dict[str, Any]], start: int = 1) -> list[dict[str, Any]]:
    """Number the rows and give every row the same keys, in the same order.

    Each row opens with "#", its place in the list counted from start, so the
    user can name a row by number. Cards drop empty fields, so one movie may
    have a quality and the next may not. A client laying the list out as a
    table needs one set of columns, so fill the gaps with None and keep each
    card's own key order.
    """
    order: list[str] = []
    for card in cards:
        keys = list(card)
        for index, key in enumerate(keys):
            if key in order:
                continue
            # Slot a new key in before the next key this card shares with the order.
            following = next((later for later in keys[index + 1 :] if later in order), None)
            if following is None:
                order.append(key)
            else:
                order.insert(order.index(following), key)
    return [
        {"#": number, **{key: card.get(key) for key in order if key != "#"}}
        for number, card in enumerate(cards, start=start)
    ]


def first_row(paging: dict[str, int]) -> int:
    """The number of the first row on a page of a paged list."""
    return (max(paging.get("page", 1), 1) - 1) * max(paging.get("pageSize", 0), 0) + 1


def as_dicts(payload: Any, label: str) -> list[dict[str, Any]]:
    if not isinstance(payload, list):
        raise ToolError(f"{label} response was not a list")
    return [item for item in payload if isinstance(item, dict)]


def library_id(item: dict[str, Any]) -> int | None:
    value = item.get("id")
    if isinstance(value, int) and value > 0:
        return value
    return None


def clamp_int(value: int | None, *, default: int, upper: int, label: str) -> int:
    if value is None:
        return default
    if value < 1 or value > upper:
        raise ToolError(f"{label} must be from 1 to {upper}")
    return value


def page_args(page: int | None, page_size: int | None) -> tuple[int, int]:
    """Clamp the page and page_size arguments shared by the paged tools."""
    return (
        clamp_int(page, default=1, upper=1000, label="page"),
        clamp_int(page_size, default=20, upper=50, label="page_size"),
    )


def capped_table(
    items: list[dict[str, Any]],
    cap: int,
    key: str,
    card: Callable[[dict[str, Any]], dict[str, Any]],
    **extra: Any,
) -> dict[str, Any]:
    """The first cap items as a table, with the matched, returned and truncated counts."""
    page = items[:cap]
    return {
        **extra,
        "matched": len(items),
        "returned": len(page),
        "truncated": len(page) < len(items),
        key: table_rows([card(item) for item in page]),
    }


def calendar_range(
    days: int | None,
    start: str | None,
    end: str | None,
) -> tuple[str, str]:
    span = 7 if start and end else clamp_int(days, default=7, upper=60, label="days")
    try:
        start_day = date.fromisoformat(start) if start else datetime.now(UTC).date()
        end_day = date.fromisoformat(end) if end else start_day + timedelta(days=span)
    except ValueError:
        raise ToolError("Dates must be YYYY-MM-DD") from None
    if end_day < start_day:
        raise ToolError("end date is before the start date")
    return start_day.isoformat(), end_day.isoformat()


def _parse_offset(text: str | None) -> timezone:
    if text is None or not text.strip():
        return UTC
    cleaned = text.strip().upper()
    if cleaned in {"Z", "UTC"}:
        return UTC
    try:
        parsed = datetime.fromisoformat(f"2000-01-01T00:00:00{cleaned}")
    except ValueError:
        raise ToolError("utc_offset must look like -05:00 or +01:00") from None
    if parsed.tzinfo is None:
        raise ToolError("utc_offset must look like -05:00 or +01:00")
    return timezone(parsed.utcoffset() or timedelta(0))


def _parse_moment(text: str, zone: timezone, *, end_of_day: bool) -> datetime:
    cleaned = text.strip()
    try:
        if len(cleaned) == 10:
            day = date.fromisoformat(cleaned)
            moment = datetime(day.year, day.month, day.day, tzinfo=zone)
            return moment + timedelta(days=1) if end_of_day else moment
        moment = datetime.fromisoformat(cleaned.replace("Z", "+00:00"))
    except ValueError:
        raise ToolError("since and until must be YYYY-MM-DD or an ISO 8601 date-time") from None
    return moment if moment.tzinfo is not None else moment.replace(tzinfo=zone)


def history_window(
    since: str | None,
    until: str | None,
    hours: int | None,
    utc_offset: str | None,
) -> tuple[datetime, datetime, timezone]:
    """Return the UTC start and end of a history window, plus the zone to report in.

    A bare date in since covers that whole day at utc_offset; a bare date in
    until runs to the end of that day. With no since, look back `hours`.
    """
    zone = _parse_offset(utc_offset)
    now = datetime.now(UTC)
    if since and since.strip():
        start = _parse_moment(since, zone, end_of_day=False)
        if until and until.strip():
            end = _parse_moment(until, zone, end_of_day=True)
        elif len(since.strip()) == 10:
            end = start + timedelta(days=1)
        else:
            end = now
    else:
        if until and until.strip():
            raise ToolError("Pass since along with until")
        span = clamp_int(hours, default=24, upper=24 * 31, label="hours")
        end = now
        start = now - timedelta(hours=span)
    start, end = start.astimezone(UTC), end.astimezone(UTC)
    if end <= start:
        raise ToolError("until is not after since")
    if end - start > timedelta(days=31):
        raise ToolError("The window can be at most 31 days")
    return start, end, zone


def history_moment(text: Any) -> datetime | None:
    if not isinstance(text, str) or not text:
        return None
    try:
        moment = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None
    return moment if moment.tzinfo is not None else moment.replace(tzinfo=UTC)


def _data_value(record: dict[str, Any], key: str) -> Any:
    data = record.get("data")
    if not isinstance(data, dict):
        return None
    wanted = key.casefold()
    for name, value in data.items():
        if str(name).casefold() == wanted:
            return value
    return None


def _data_int(record: dict[str, Any], key: str) -> int | None:
    value = _data_value(record, key)
    try:
        number = int(str(value))
    except TypeError, ValueError:
        return None
    return number if number > 0 else None


def _import_base(record: dict[str, Any], zone: timezone) -> dict[str, Any]:
    moment = history_moment(record.get("date"))
    client_name = _data_value(record, "downloadClientName") or _data_value(record, "downloadClient")
    return {
        "importedAt": moment.astimezone(zone).isoformat() if moment else record.get("date"),
        "quality": quality_name(record),
        "sizeGiB": gib(_data_int(record, "size")),
        "releaseGroup": _data_value(record, "releaseGroup") or None,
        "downloadClient": client_name or None,
        "release": record.get("sourceTitle"),
    }


def movie_import_card(record: dict[str, Any], zone: timezone) -> dict[str, Any]:
    movie = record.get("movie") if isinstance(record.get("movie"), dict) else {}
    return drop_none(
        {
            "title": movie.get("title"),
            "year": movie.get("year"),
            **_import_base(record, zone),
            "movieId": record.get("movieId") or movie.get("id"),
            "tmdbId": movie.get("tmdbId"),
        }
    )


def episode_import_card(record: dict[str, Any], zone: timezone) -> dict[str, Any]:
    series = record.get("series") if isinstance(record.get("series"), dict) else {}
    episode = record.get("episode") if isinstance(record.get("episode"), dict) else {}
    return drop_none(
        {
            "series": series.get("title"),
            "episode": episode_code(episode.get("seasonNumber"), episode.get("episodeNumber")),
            "episodeTitle": episode.get("title"),
            **_import_base(record, zone),
            "seriesId": record.get("seriesId") or series.get("id"),
            "episodeId": record.get("episodeId") or episode.get("id"),
        }
    )


def matches(
    item: dict[str, Any],
    query: str | None,
    text_fields: tuple[str, ...],
    id_fields: tuple[str, ...],
) -> bool:
    if query is None or not query.strip():
        return True
    needle = query.strip()
    for field in id_fields:
        if str(item.get(field) or "") == needle:
            return True
    blob = " ".join(str(item.get(field) or "") for field in text_fields).casefold()
    return needle.casefold() in blob


def page_records(payload: Any) -> tuple[list[dict[str, Any]], dict[str, int]]:
    if isinstance(payload, list):
        records = [item for item in payload if isinstance(item, dict)]
        return records, {"page": 1, "pageSize": len(records), "total": len(records)}
    if not isinstance(payload, dict):
        raise ToolError("Unexpected paged response from the server")
    raw = payload.get("records") or []
    records = [item for item in raw if isinstance(item, dict)]
    total = payload.get("totalRecords")
    return records, {
        "page": int(payload.get("page") or 1),
        "pageSize": int(payload.get("pageSize") or len(records)),
        "total": int(total if total is not None else len(records)),
    }


def choose_profile(
    profiles: list[dict[str, Any]],
    requested_id: int | None,
    configured: str | None = None,
    setting: str = "DEFAULT_QUALITY_PROFILE",
) -> dict[str, Any]:
    if not profiles:
        raise ToolError("No quality profiles are configured")
    if requested_id is not None:
        for profile in profiles:
            if profile.get("id") == requested_id:
                return profile
        options = ", ".join(f"{profile.get('id')}={profile.get('name')}" for profile in profiles)
        raise ToolError(f"Quality profile {requested_id} was not found. Available: {options}")
    if configured:
        wanted = configured.strip().casefold()
        for profile in profiles:
            if (
                str(profile.get("id")) == wanted
                or str(profile.get("name") or "").strip().casefold() == wanted
            ):
                return profile
        options = ", ".join(f"{profile.get('id')}={profile.get('name')}" for profile in profiles)
        raise ToolError(
            f"{setting} does not match any quality profile on the server. "
            f"Fix the setting or pass quality_profile_id. Available: {options}"
        )
    if len(profiles) == 1:
        return profiles[0]
    by_name = {str(profile.get("name") or "").strip().casefold(): profile for profile in profiles}
    for name in _PROFILE_PREFERENCE:
        if name in by_name:
            return by_name[name]
    for profile in profiles:
        if "1080" in str(profile.get("name") or ""):
            return profile
    options = ", ".join(f"{profile.get('id')}={profile.get('name')}" for profile in profiles)
    raise ToolError(
        "Pass quality_profile_id. More than one profile is configured and none is a clear default. "
        f"Available: {options}"
    )


def choose_root(
    folders: list[dict[str, Any]],
    requested_path: str | None,
    configured: str | None = None,
    setting: str = "DEFAULT_ROOT_FOLDER",
) -> dict[str, Any]:
    usable = [folder for folder in folders if folder.get("path")]
    if not usable:
        raise ToolError("No root folders are configured")
    if not requested_path and configured:
        wanted = configured.strip().rstrip("/")
        for folder in usable:
            if str(folder["path"]).rstrip("/") == wanted:
                return folder
        options = ", ".join(str(folder["path"]) for folder in usable)
        raise ToolError(
            f"{setting} does not match any root folder on the server. "
            f"Fix the setting or pass root_folder_path. Available: {options}"
        )
    if requested_path:
        wanted = requested_path.rstrip("/")
        for folder in usable:
            if str(folder["path"]).rstrip("/") == wanted:
                return folder
        options = ", ".join(str(folder["path"]) for folder in usable)
        raise ToolError(f"Root folder {requested_path} was not found. Available: {options}")
    accessible = [folder for folder in usable if folder.get("accessible", True)]
    pool = accessible or usable
    if len(pool) == 1:
        return pool[0]
    return max(pool, key=lambda folder: int(folder.get("freeSpace") or 0))


def profile_card(profile: dict[str, Any]) -> dict[str, Any]:
    return {"name": profile.get("name"), "id": profile.get("id")}


def root_card(folder: dict[str, Any]) -> dict[str, Any]:
    return drop_none(
        {
            "path": folder.get("path"),
            "accessible": folder.get("accessible"),
            "freeSpaceGiB": gib(folder.get("freeSpace")),
            "id": folder.get("id"),
        }
    )


def quality_name(container: dict[str, Any] | None) -> str | None:
    if not container:
        return None
    quality = container.get("quality")
    if isinstance(quality, dict):
        inner = quality.get("quality")
        if isinstance(inner, dict) and inner.get("name"):
            return str(inner["name"])
        if quality.get("name"):
            return str(quality["name"])
    return None


def series_card(series: dict[str, Any]) -> dict[str, Any]:
    stats = series.get("statistics") or {}
    return drop_none(
        {
            "title": series.get("title"),
            "year": series.get("year"),
            "status": series.get("status"),
            "network": series.get("network"),
            "monitored": series.get("monitored"),
            "episodeFileCount": stats.get("episodeFileCount"),
            "episodeCount": stats.get("episodeCount"),
            "percentOfEpisodes": stats.get("percentOfEpisodes"),
            "sizeGiB": gib(stats.get("sizeOnDisk")),
            "averageEpisodeGiB": average_gib(
                stats.get("sizeOnDisk"), stats.get("episodeFileCount")
            ),
            "qualityProfileId": series.get("qualityProfileId"),
            "path": series.get("path"),
            "id": series.get("id"),
            "tvdbId": series.get("tvdbId"),
        }
    )


def series_lookup_card(series: dict[str, Any]) -> dict[str, Any]:
    existing = library_id(series)
    seasons = series.get("seasons") or []
    return drop_none(
        {
            "title": series.get("title"),
            "year": series.get("year"),
            "status": series.get("status"),
            "network": series.get("network"),
            "seasonCount": len(seasons) if isinstance(seasons, list) else None,
            "inLibrary": existing is not None,
            "overview": truncate(series.get("overview")),
            "tvdbId": series.get("tvdbId"),
            "seriesId": existing,
        }
    )


def _score(ratings: dict[str, Any], key: str) -> float | None:
    child = ratings.get(key)
    value = child.get("value") if isinstance(child, dict) else None
    if isinstance(value, bool) or not isinstance(value, int | float) or value <= 0:
        return None
    return float(value)


def movie_ratings(movie: dict[str, Any]) -> dict[str, Any]:
    """Radarr's ratings for one movie, with None where Radarr has no score.

    rtScore is the Rotten Tomatoes critics score and metacriticScore the
    Metacritic score, both 0 to 100. imdbRating is IMDb's 0 to 10. Radarr can
    send a score of 0 for a movie the site has not rated, so 0 reads as no
    score.
    """
    ratings = movie.get("ratings") if isinstance(movie.get("ratings"), dict) else {}
    rotten = _score(ratings, "rottenTomatoes")
    imdb = _score(ratings, "imdb")
    metacritic = _score(ratings, "metacritic")
    return {
        "rtScore": round(rotten) if rotten is not None else None,
        "imdbRating": round(imdb, 1) if imdb is not None else None,
        "metacriticScore": round(metacritic) if metacritic is not None else None,
    }


def movie_card(movie: dict[str, Any]) -> dict[str, Any]:
    movie_file = movie.get("movieFile") if isinstance(movie.get("movieFile"), dict) else None
    return drop_none(
        {
            "title": movie.get("title"),
            "year": movie.get("year"),
            "status": movie.get("status"),
            "monitored": movie.get("monitored"),
            "hasFile": movie.get("hasFile"),
            **movie_ratings(movie),
            "quality": quality_name(movie_file),
            "sizeGiB": gib(movie.get("sizeOnDisk")),
            "qualityProfileId": movie.get("qualityProfileId"),
            "path": movie.get("path"),
            "id": movie.get("id"),
            "tmdbId": movie.get("tmdbId"),
        }
    )


def movie_lookup_card(movie: dict[str, Any]) -> dict[str, Any]:
    existing = library_id(movie)
    return drop_none(
        {
            "title": movie.get("title"),
            "year": movie.get("year"),
            "status": movie.get("status"),
            "studio": movie.get("studio"),
            **movie_ratings(movie),
            "inLibrary": existing is not None,
            "overview": truncate(movie.get("overview")),
            "tmdbId": movie.get("tmdbId"),
            "imdbId": movie.get("imdbId"),
            "movieId": existing,
        }
    )


def queue_card(record: dict[str, Any], *, parent_key: str) -> dict[str, Any]:
    size = record.get("size") or 0
    left = record.get("sizeleft")
    progress = None
    if size and left is not None:
        progress = round(100 * (size - left) / size, 1)
    parent = record.get(parent_key) if isinstance(record.get(parent_key), dict) else {}
    episode = record.get("episode") if isinstance(record.get("episode"), dict) else None
    item: dict[str, Any] = {"title": (parent or {}).get("title")}
    if parent_key == "series" and episode:
        item["episode"] = episode_code(episode.get("seasonNumber"), episode.get("episodeNumber"))
        item["episodeTitle"] = episode.get("title")
    item.update(
        {
            "quality": quality_name(record),
            "status": record.get("status"),
            "trackedStatus": record.get("trackedDownloadStatus"),
            "progressPercent": progress,
            "sizeLeftGiB": gib(left) if left is not None else None,
            "timeLeft": record.get("timeleft"),
            "downloadClient": record.get("downloadClient"),
            "protocol": record.get("protocol"),
            "release": record.get("title"),
            "id": record.get("id"),
        }
    )
    if parent_key == "series":
        item["seriesId"] = record.get("seriesId") or (parent or {}).get("id")
        if episode:
            item["episodeId"] = record.get("episodeId") or episode.get("id")
    else:
        item["movieId"] = record.get("movieId") or (parent or {}).get("id")
    return drop_none(item)


def missing_episode(episode: dict[str, Any], **columns: Any) -> dict[str, Any]:
    """One episode row. Extra columns go after the air date, before the ids."""
    series = episode.get("series") if isinstance(episode.get("series"), dict) else {}
    return drop_none(
        {
            "series": series.get("title"),
            "episode": episode_code(episode.get("seasonNumber"), episode.get("episodeNumber")),
            "title": episode.get("title"),
            "airDate": episode.get("airDate") or episode.get("airDateUtc"),
            **columns,
            "id": episode.get("id"),
            "seriesId": episode.get("seriesId") or series.get("id"),
        }
    )


def calendar_episode(episode: dict[str, Any]) -> dict[str, Any]:
    return missing_episode(
        episode, hasFile=episode.get("hasFile"), monitored=episode.get("monitored")
    )


def movie_release(movie: dict[str, Any]) -> dict[str, Any]:
    return drop_none(
        {
            "title": movie.get("title"),
            "year": movie.get("year"),
            "status": movie.get("status"),
            "monitored": movie.get("monitored"),
            "hasFile": movie.get("hasFile"),
            "isAvailable": movie.get("isAvailable"),
            "inCinemas": movie.get("inCinemas"),
            "digitalRelease": movie.get("digitalRelease"),
            "physicalRelease": movie.get("physicalRelease"),
            "id": movie.get("id"),
            "tmdbId": movie.get("tmdbId"),
        }
    )


def status_card(app: str, status: dict[str, Any], health: list[dict[str, Any]]) -> dict[str, Any]:
    issues = [
        drop_none(
            {
                "type": item.get("type"),
                "source": item.get("source"),
                "message": item.get("message"),
            }
        )
        for item in health
        if isinstance(item, dict)
    ]
    unhealthy = any(str(item.get("type") or "").lower() in {"warning", "error"} for item in issues)
    os_name = " ".join(part for part in (status.get("osName"), status.get("osVersion")) if part)
    return drop_none(
        {
            "app": status.get("appName") or app,
            "instanceName": status.get("instanceName"),
            "version": status.get("version"),
            "branch": status.get("branch"),
            "os": os_name or None,
            "runtime": status.get("runtimeVersion"),
            "startTime": status.get("startTime"),
            "healthy": not unhealthy,
            "health": issues,
        }
    )


def command_card(payload: dict[str, Any] | None, **extra: Any) -> dict[str, Any]:
    body = payload if isinstance(payload, dict) else {}
    return drop_none(
        {
            "queued": True,
            "command": body.get("name") or body.get("commandName"),
            "commandId": body.get("id"),
            "status": body.get("status"),
            **extra,
        }
    )


_STUCK_STATES = {"importblocked", "importfailed", "failedpending", "failed"}
_STUCK_STATUS = {"warning", "error"}


def is_stuck(record: dict[str, Any]) -> bool:
    tracked = str(record.get("trackedDownloadStatus") or "").casefold()
    state = str(record.get("trackedDownloadState") or "").casefold()
    status = str(record.get("status") or "").casefold()
    return tracked in _STUCK_STATUS or state in _STUCK_STATES or status in {"warning", "failed"}


def queue_messages(record: dict[str, Any], limit: int = 5) -> list[str]:
    lines: list[str] = []
    error = record.get("errorMessage")
    if error:
        lines.append(truncate(str(error), 200) or "")
    for item in record.get("statusMessages") or []:
        if not isinstance(item, dict):
            continue
        for message in item.get("messages") or []:
            text = truncate(str(message), 200)
            if text and text not in lines:
                lines.append(text)
    return lines[:limit]


def stuck_card(record: dict[str, Any], *, parent_key: str) -> dict[str, Any]:
    card = queue_card(record, parent_key=parent_key)
    card["queueId"] = card.pop("id", None)
    card["state"] = record.get("trackedDownloadState")
    card["messages"] = queue_messages(record)
    return drop_none(card)


def disk_card(folder: dict[str, Any], disks: list[dict[str, Any]]) -> dict[str, Any]:
    path = str(folder.get("path") or "")
    best: dict[str, Any] | None = None
    for disk in disks:
        mount = str(disk.get("path") or "")
        if not mount:
            continue
        prefix = mount if mount.endswith("/") else f"{mount}/"
        if (path == mount or path.startswith(prefix)) and (
            best is None or len(mount) > len(str(best.get("path") or ""))
        ):
            best = disk
    free = folder.get("freeSpace")
    if free is None and best is not None:
        free = best.get("freeSpace")
    total = best.get("totalSpace") if best else None
    percent = None
    if isinstance(free, int | float) and isinstance(total, int | float) and total > 0:
        percent = round(100 * free / total, 1)
    low = None
    if isinstance(free, int | float):
        low = free < 50 * 1024**3 or (percent is not None and percent < 10)
    return drop_none(
        {
            "path": path or None,
            "accessible": folder.get("accessible"),
            "disk": best.get("path") if best else None,
            "freeGiB": gib(free),
            "totalGiB": gib(total),
            "percentFree": percent,
            "low": low,
        }
    )


def season_card(season: dict[str, Any], missing: list[str]) -> dict[str, Any]:
    stats = season.get("statistics") if isinstance(season.get("statistics"), dict) else {}
    return drop_none(
        {
            "seasonNumber": season.get("seasonNumber"),
            "monitored": season.get("monitored"),
            "episodeFileCount": stats.get("episodeFileCount"),
            "episodeCount": stats.get("episodeCount"),
            "totalEpisodeCount": stats.get("totalEpisodeCount"),
            "sizeGiB": gib(stats.get("sizeOnDisk")),
            "missingCount": len(missing),
            "missing": missing or None,
        }
    )


def cutoff_episode(episode: dict[str, Any]) -> dict[str, Any]:
    episode_file = (
        episode.get("episodeFile") if isinstance(episode.get("episodeFile"), dict) else None
    )
    return missing_episode(episode, quality=quality_name(episode_file))


def runtime_minutes(media_info: dict[str, Any] | None, fallback: Any = None) -> int | None:
    """Minutes from Sonarr's mediaInfo runTime ("1:02:03" or "57:23"), else the fallback."""
    text = (media_info or {}).get("runTime")
    if isinstance(text, str) and text.strip():
        try:
            parts = [float(part) for part in text.strip().split(":")]
        except ValueError:
            parts = []
        if 1 < len(parts) <= 3:
            seconds = 0.0
            for part in parts:
                seconds = seconds * 60 + part
            if seconds > 0:
                return round(seconds / 60)
    if isinstance(fallback, int) and fallback > 0:
        return fallback
    return None


def episode_span(episodes: list[dict[str, Any]], season: int | None) -> str | None:
    """S01E01, or S01E01-E02 for a file that holds more than one episode."""
    numbers = sorted(
        int(item["episodeNumber"])
        for item in episodes
        if isinstance(item.get("episodeNumber"), int)
    )
    if season is None or not numbers:
        return None
    first = episode_code(season, numbers[0])
    if len(numbers) == 1 or numbers[-1] == numbers[0]:
        return first
    return f"{first}-E{numbers[-1]:02d}"


DEFAULT_GIB_PER_HOUR = 4.0
"""An episode counts as large at 4 GiB per hour of runtime: 4 for an hour, 2 for 30 minutes."""


def file_minutes(
    episode_file: dict[str, Any],
    episodes: list[dict[str, Any]],
    series_runtime: Any = None,
) -> int | None:
    """Runtime of a file: its own media info, else the episode's, else the series' runtime."""
    media = episode_file.get("mediaInfo") if isinstance(episode_file.get("mediaInfo"), dict) else {}
    ordered = sorted(episodes, key=lambda item: item.get("episodeNumber") or 0)
    fallback = ordered[0].get("runtime") if ordered else None
    if not (isinstance(fallback, int) and fallback > 0):
        fallback = series_runtime
    return runtime_minutes(media, fallback)


def large_limit_bytes(minutes: int | None, gib_per_hour: float = DEFAULT_GIB_PER_HOUR) -> float:
    """The size at which a file of this runtime counts as large. No runtime counts as an hour."""
    return gib_per_hour * ((minutes or 60) / 60) * 1024**3


def episode_file_card(
    episode_file: dict[str, Any],
    episodes: list[dict[str, Any]],
    series_runtime: Any = None,
    gib_per_hour: float = DEFAULT_GIB_PER_HOUR,
) -> dict[str, Any]:
    """One episode file with the episodes it holds, its size and what is in it."""
    media = episode_file.get("mediaInfo") if isinstance(episode_file.get("mediaInfo"), dict) else {}
    ordered = sorted(episodes, key=lambda item: item.get("episodeNumber") or 0)
    season = episode_file.get("seasonNumber")
    if season is None and ordered:
        season = ordered[0].get("seasonNumber")
    minutes = file_minutes(episode_file, ordered, series_runtime)
    size = episode_file.get("size")
    size_gib = gib(size) if isinstance(size, int | float) and size > 0 else None
    per_hour = None
    if size_gib is not None and minutes:
        per_hour = round(size_gib * 60 / minutes, 2)
    large = None
    if isinstance(size, int | float) and size > 0:
        large = size >= large_limit_bytes(minutes, gib_per_hour)
    titles = [str(item.get("title")) for item in ordered if item.get("title")]
    return drop_none(
        {
            "episode": episode_span(ordered, season),
            "title": " / ".join(titles) or None,
            "runtimeMinutes": minutes,
            "sizeGiB": size_gib,
            "gibPerHour": per_hour,
            "large": large,
            "quality": quality_name(episode_file),
            "resolution": media.get("resolution"),
            "videoCodec": media.get("videoCodec"),
            "releaseGroup": episode_file.get("releaseGroup") or None,
            "dateAdded": episode_file.get("dateAdded"),
            "relativePath": episode_file.get("relativePath"),
            "episodeFileId": episode_file.get("id"),
        }
    )


def release_rejection(release: dict[str, Any]) -> str | None:
    """The first reason Sonarr gives for not grabbing a release on its own."""
    for item in release.get("rejections") or []:
        text = item if isinstance(item, str) else None
        if isinstance(item, dict):
            text = item.get("reason") or item.get("message")
        if text:
            return truncate(str(text), 120)
    return None


def release_card(
    release: dict[str, Any], limit_bytes: float, minutes: int | None
) -> dict[str, Any]:
    """One release an indexer offers, with its size against the large limit."""
    size = release.get("size")
    size_ok = isinstance(size, int | float) and size > 0
    per_hour = None
    if size_ok and minutes:
        per_hour = round(float(size) / 1024**3 * 60 / minutes, 2)
    score = release.get("customFormatScore")
    return drop_none(
        {
            "release": truncate(release.get("title"), 120),
            "sizeGiB": gib(size) if size_ok else None,
            "gibPerHour": per_hour,
            "fits": (size < limit_bytes) if size_ok else None,
            "quality": quality_name(release),
            "codec": release_codec(release),
            "protocol": release.get("protocol"),
            "indexer": release.get("indexer"),
            "seeders": release.get("seeders") if release.get("protocol") == "torrent" else None,
            "ageDays": release.get("age"),
            "customFormatScore": score if isinstance(score, int) and score else None,
            "rejection": release_rejection(release),
            "guid": release.get("guid"),
            "indexerId": release.get("indexerId"),
        }
    )


def movie_file_card(movie: dict[str, Any], movie_file: dict[str, Any] | None) -> dict[str, Any]:
    """One movie's file: size, GiB per hour of runtime and what is in it."""
    movie_file = movie_file or {}
    media = movie_file.get("mediaInfo") if isinstance(movie_file.get("mediaInfo"), dict) else {}
    minutes = runtime_minutes(media, movie.get("runtime"))
    size = movie_file.get("size")
    if not (isinstance(size, int | float) and size > 0):
        size = movie.get("sizeOnDisk")
    size_gib = gib(size) if isinstance(size, int | float) and size > 0 else None
    per_hour = round(size_gib * 60 / minutes, 2) if size_gib is not None and minutes else None
    return drop_none(
        {
            "title": movie.get("title"),
            "year": movie.get("year"),
            "sizeGiB": size_gib,
            **movie_ratings(movie),
            "runtimeMinutes": minutes,
            "gibPerHour": per_hour,
            "quality": quality_name(movie_file),
            "resolution": media.get("resolution"),
            "videoCodec": media.get("videoCodec"),
            "releaseGroup": movie_file.get("releaseGroup") or None,
            "dateAdded": movie_file.get("dateAdded"),
            "relativePath": movie_file.get("relativePath"),
            "movieId": movie.get("id"),
            "movieFileId": movie_file.get("id"),
        }
    )


def profile_quality_ids(profile: dict[str, Any]) -> set[int]:
    """Ids of the qualities a quality profile allows, groups included."""
    allowed: set[int] = set()

    def walk(items: Any, parent_allowed: bool) -> None:
        for item in items or []:
            if not isinstance(item, dict):
                continue
            ok = parent_allowed or bool(item.get("allowed"))
            quality = item.get("quality")
            if ok and isinstance(quality, dict) and isinstance(quality.get("id"), int):
                allowed.add(quality["id"])
            walk(item.get("items"), ok)

    walk(profile.get("items"), False)
    return allowed


def release_quality_id(release: dict[str, Any]) -> int | None:
    quality = release.get("quality")
    inner = quality.get("quality") if isinstance(quality, dict) else None
    value = inner.get("id") if isinstance(inner, dict) else None
    return value if isinstance(value, int) else None


def age_minutes(release: dict[str, Any]) -> float:
    """How old a release is, in minutes. Unknown ages sort last."""
    for key, scale in (("ageMinutes", 1), ("ageHours", 60), ("age", 1440)):
        value = release.get(key)
        if isinstance(value, int | float):
            return float(value) * scale
    return float("inf")


def profile_release_card(
    release: dict[str, Any],
    minutes: int | None,
    in_profile: bool,
    current_size: float | None = None,
    limit_bytes: float | None = None,
) -> dict[str, Any]:
    """One release with its fit to the quality profile and, with a limit, to the size limit."""
    card = release_card(release, limit_bytes or float("inf"), minutes)
    if limit_bytes is None:
        card.pop("fits", None)
    size = release.get("size")
    smaller = None
    if current_size and isinstance(size, int | float) and size > 0:
        smaller = size < current_size
    extra = drop_none(
        {
            "inProfile": in_profile,
            "playable": release_playable(release),
            "smallerThanCurrent": smaller,
        }
    )
    ordered: dict[str, Any] = {}
    for key, value in card.items():
        ordered[key] = value
        if key == "gibPerHour":
            ordered.update(extra)
    for key, value in extra.items():
        ordered.setdefault(key, value)
    return ordered


RELEASE_SORTS = ("age", "size", "quality")
"""age: newest first (the default). size: smallest first. quality: the app's quality ranking."""


def release_order(sort: str | None) -> str:
    order = (sort or "age").strip().lower()
    if order not in RELEASE_SORTS:
        raise ToolError(f"sort must be one of: {', '.join(RELEASE_SORTS)}")
    return order


def profile_rules(profile: Any) -> tuple[set[int], int, str | None]:
    """Allowed quality ids, the minimum custom format score and the profile's name."""
    profile = profile if isinstance(profile, dict) else {}
    score = profile.get("minFormatScore")
    return (
        profile_quality_ids(profile),
        score if isinstance(score, int) else 0,
        profile.get("name"),
    )


def release_in_profile(release: dict[str, Any], allowed: set[int], min_score: int) -> bool:
    """True when the profile allows the release's quality and its custom format score.

    With no profile to go by (allowed is empty), every quality counts as allowed.
    """
    score = release.get("customFormatScore")
    score = score if isinstance(score, int) else 0
    quality_ok = not allowed or release_quality_id(release) in allowed
    return quality_ok and score >= min_score


def release_size(release: dict[str, Any]) -> float:
    """Size in bytes. Unknown sizes sort last."""
    size = release.get("size")
    return float(size) if isinstance(size, int | float) and size > 0 else float("inf")


def release_sort_key(release: dict[str, Any], order: str) -> tuple[Any, ...]:
    """Newest first for age, smallest first for size, best first for quality."""
    if order == "size":
        return (release_size(release), age_minutes(release))
    if order == "quality":
        return (
            -(release.get("qualityWeight") or 0),
            -(release.get("customFormatScore") or 0),
            -(release.get("seeders") or 0),
            release_size(release),
        )
    return (age_minutes(release), release_size(release))


PICK_NEWEST = 25
"""How many of the newest in-profile releases the pick looks at, by default."""

UNPLAYABLE_CODECS = ("AV1", "VVC")
"""Video codecs the pick skips, because many TVs, streaming sticks and older players can't
play them. H.264 and HEVC (x265, 10-bit included) count as playable. To change the rule, edit
this tuple: add "HEVC" to keep only H.264, or remove "AV1" to allow it."""

_CODEC_PATTERNS = (
    ("AV1", re.compile(r"(?<![a-z0-9])av1(?![a-z0-9])", re.IGNORECASE)),
    ("VVC", re.compile(r"(?<![a-z0-9])(?:vvc|[hx]\.?266)(?![a-z0-9])", re.IGNORECASE)),
    ("HEVC", re.compile(r"(?<![a-z0-9])(?:hevc|[hx]\.?265)(?![a-z0-9])", re.IGNORECASE)),
    ("H.264", re.compile(r"(?<![a-z0-9])(?:avc|[hx]\.?264)(?![a-z0-9])", re.IGNORECASE)),
)


def release_codec(release: dict[str, Any]) -> str | None:
    """The video codec a release name states: AV1, VVC, HEVC or H.264. None when it names none."""
    title = release.get("title")
    if not isinstance(title, str):
        return None
    for name, pattern in _CODEC_PATTERNS:
        if pattern.search(title):
            return name
    return None


def release_playable(release: dict[str, Any]) -> bool:
    """False when the release's codec is in UNPLAYABLE_CODECS. A name with no codec counts as playable."""
    return release_codec(release) not in UNPLAYABLE_CODECS


def pick_rule(newest: int) -> str:
    """The pick rule in words, for the tool result."""
    skipped = " or ".join(UNPLAYABLE_CODECS)
    return (
        f"Smallest in-profile release among the newest {newest} that is not {skipped}; "
        "the newer one on a tie."
    )


def smallest_pick(
    candidates: list[tuple[dict[str, Any], dict[str, Any]]],
    page: list[tuple[dict[str, Any], dict[str, Any]]],
    rows: list[dict[str, Any]],
    newest: int = PICK_NEWEST,
) -> dict[str, Any] | None:
    """The smallest playable release among the newest in-profile ones, with its row number.

    candidates are the in-profile releases. Only the newest `newest` of them are looked at;
    of those, releases in UNPLAYABLE_CODECS and releases of unknown size are skipped, and the
    smallest of the rest wins, the newer one on a tie.
    """
    window = sorted(candidates, key=lambda pair: (age_minutes(pair[0]), release_size(pair[0])))
    window = window[:newest]
    sized = [
        pair
        for pair in window
        if release_size(pair[0]) != float("inf") and release_playable(pair[0])
    ]
    if not sized:
        return None
    item, card = min(sized, key=lambda pair: (release_size(pair[0]), age_minutes(pair[0])))
    number = next((rows[i]["#"] for i, pair in enumerate(page) if pair[0] is item), None)
    keys = (
        "release",
        "sizeGiB",
        "gibPerHour",
        "quality",
        "codec",
        "ageDays",
        "smallerThanCurrent",
        "fits",
        "guid",
        "indexerId",
    )
    return drop_none({"#": number, **{key: card.get(key) for key in keys}})
