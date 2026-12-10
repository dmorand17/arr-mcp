"""Compact *arr payloads for a model, plus sensible add defaults."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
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


def choose_profile(profiles: list[dict[str, Any]], requested_id: int | None) -> dict[str, Any]:
    if not profiles:
        raise ToolError("No quality profiles are configured")
    if requested_id is not None:
        for profile in profiles:
            if profile.get("id") == requested_id:
                return profile
        options = ", ".join(f"{profile.get('id')}={profile.get('name')}" for profile in profiles)
        raise ToolError(f"Quality profile {requested_id} was not found. Available: {options}")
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


def choose_root(folders: list[dict[str, Any]], requested_path: str | None) -> dict[str, Any]:
    usable = [folder for folder in folders if folder.get("path")]
    if not usable:
        raise ToolError("No root folders are configured")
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
    return {"id": profile.get("id"), "name": profile.get("name")}


def root_card(folder: dict[str, Any]) -> dict[str, Any]:
    return drop_none(
        {
            "id": folder.get("id"),
            "path": folder.get("path"),
            "accessible": folder.get("accessible"),
            "freeSpaceGiB": gib(folder.get("freeSpace")),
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
            "id": series.get("id"),
            "title": series.get("title"),
            "year": series.get("year"),
            "tvdbId": series.get("tvdbId"),
            "status": series.get("status"),
            "monitored": series.get("monitored"),
            "network": series.get("network"),
            "episodeFileCount": stats.get("episodeFileCount"),
            "episodeCount": stats.get("episodeCount"),
            "percentOfEpisodes": stats.get("percentOfEpisodes"),
            "path": series.get("path"),
            "qualityProfileId": series.get("qualityProfileId"),
        }
    )


def series_lookup_card(series: dict[str, Any]) -> dict[str, Any]:
    existing = library_id(series)
    seasons = series.get("seasons") or []
    return drop_none(
        {
            "title": series.get("title"),
            "year": series.get("year"),
            "tvdbId": series.get("tvdbId"),
            "status": series.get("status"),
            "network": series.get("network"),
            "seasonCount": len(seasons) if isinstance(seasons, list) else None,
            "overview": truncate(series.get("overview")),
            "inLibrary": existing is not None,
            "seriesId": existing,
        }
    )


def movie_card(movie: dict[str, Any]) -> dict[str, Any]:
    movie_file = movie.get("movieFile") if isinstance(movie.get("movieFile"), dict) else None
    return drop_none(
        {
            "id": movie.get("id"),
            "title": movie.get("title"),
            "year": movie.get("year"),
            "tmdbId": movie.get("tmdbId"),
            "status": movie.get("status"),
            "monitored": movie.get("monitored"),
            "hasFile": movie.get("hasFile"),
            "quality": quality_name(movie_file),
            "sizeGiB": gib(movie.get("sizeOnDisk")),
            "path": movie.get("path"),
            "qualityProfileId": movie.get("qualityProfileId"),
        }
    )


def movie_lookup_card(movie: dict[str, Any]) -> dict[str, Any]:
    existing = library_id(movie)
    return drop_none(
        {
            "title": movie.get("title"),
            "year": movie.get("year"),
            "tmdbId": movie.get("tmdbId"),
            "imdbId": movie.get("imdbId"),
            "status": movie.get("status"),
            "studio": movie.get("studio"),
            "overview": truncate(movie.get("overview")),
            "inLibrary": existing is not None,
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
    item: dict[str, Any] = {
        "id": record.get("id"),
        "title": (parent or {}).get("title"),
        "release": record.get("title"),
        "quality": quality_name(record),
        "status": record.get("status"),
        "trackedStatus": record.get("trackedDownloadStatus"),
        "protocol": record.get("protocol"),
        "downloadClient": record.get("downloadClient"),
        "progressPercent": progress,
        "sizeLeftGiB": gib(left) if left is not None else None,
        "timeLeft": record.get("timeleft"),
    }
    if parent_key == "series":
        item["seriesId"] = record.get("seriesId") or (parent or {}).get("id")
        if episode:
            item["episodeId"] = record.get("episodeId") or episode.get("id")
            item["episode"] = episode_code(
                episode.get("seasonNumber"), episode.get("episodeNumber")
            )
            item["episodeTitle"] = episode.get("title")
    else:
        item["movieId"] = record.get("movieId") or (parent or {}).get("id")
    return drop_none(item)


def missing_episode(episode: dict[str, Any]) -> dict[str, Any]:
    series = episode.get("series") if isinstance(episode.get("series"), dict) else {}
    return drop_none(
        {
            "id": episode.get("id"),
            "seriesId": episode.get("seriesId") or series.get("id"),
            "series": series.get("title"),
            "episode": episode_code(episode.get("seasonNumber"), episode.get("episodeNumber")),
            "title": episode.get("title"),
            "airDate": episode.get("airDate") or episode.get("airDateUtc"),
        }
    )


def calendar_episode(episode: dict[str, Any]) -> dict[str, Any]:
    card = missing_episode(episode)
    card["hasFile"] = episode.get("hasFile")
    card["monitored"] = episode.get("monitored")
    return drop_none(card)


def movie_release(movie: dict[str, Any]) -> dict[str, Any]:
    return drop_none(
        {
            "id": movie.get("id"),
            "title": movie.get("title"),
            "year": movie.get("year"),
            "tmdbId": movie.get("tmdbId"),
            "status": movie.get("status"),
            "hasFile": movie.get("hasFile"),
            "monitored": movie.get("monitored"),
            "isAvailable": movie.get("isAvailable"),
            "inCinemas": movie.get("inCinemas"),
            "digitalRelease": movie.get("digitalRelease"),
            "physicalRelease": movie.get("physicalRelease"),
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
    body = payload or {}
    return drop_none(
        {
            "queued": True,
            "command": body.get("name") or body.get("commandName"),
            "commandId": body.get("id"),
            "status": body.get("status"),
            **extra,
        }
    )
