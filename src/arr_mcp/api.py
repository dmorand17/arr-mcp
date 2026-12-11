"""Shared read helpers for the Sonarr and Radarr tools."""

from __future__ import annotations

from collections.abc import Callable
from datetime import timezone
from typing import Any

from fastmcp.exceptions import ToolError

from arr_mcp.client import ArrClient
from arr_mcp.formatting import (
    as_dicts,
    history_moment,
    history_window,
    page_records,
    profile_card,
    queue_card,
    root_card,
    status_card,
)

READ = {
    "read_only_hint": True,
    "destructive_hint": False,
    "idempotent_hint": True,
    "open_world_hint": True,
}
WRITE = {
    "read_only_hint": False,
    "destructive_hint": False,
    "idempotent_hint": False,
    "open_world_hint": True,
}


async def system_status(client: ArrClient) -> dict[str, Any]:
    status = await client.get("/system/status")
    if not isinstance(status, dict):
        raise ToolError(f"{client.app} status response was not an object")
    try:
        health = await client.get("/health")
    except ToolError as exc:
        card = status_card(client.app, status, [])
        card["healthError"] = str(exc)
        return card
    issues = health if isinstance(health, list) else []
    return status_card(client.app, status, [item for item in issues if isinstance(item, dict)])


async def quality_profiles(client: ArrClient) -> dict[str, Any]:
    payload = await client.get("/qualityprofile")
    profiles = as_dicts(payload, "Quality profiles")
    return {"profiles": [profile_card(profile) for profile in profiles]}


async def root_folders(client: ArrClient) -> dict[str, Any]:
    payload = await client.get("/rootfolder")
    folders = as_dicts(payload, "Root folders")
    return {"rootFolders": [root_card(folder) for folder in folders]}


async def download_queue(
    client: ArrClient,
    *,
    parent_key: str,
    page: int,
    page_size: int,
    include_param: str,
    extra_params: dict[str, Any] | None = None,
) -> dict[str, Any]:
    params: dict[str, Any] = {
        "page": page,
        "pageSize": page_size,
        include_param: True,
    }
    if extra_params:
        params.update(extra_params)
    payload = await client.get("/queue", params=params)
    records, paging = page_records(payload)
    return {**paging, "records": [queue_card(record, parent_key=parent_key) for record in records]}


# downloadFolderImported is 3 in both Radarr's and Sonarr's history event enums.
_IMPORTED_EVENT = 3


async def import_history(
    client: ArrClient,
    *,
    since: str | None,
    until: str | None,
    hours: int | None,
    utc_offset: str | None,
    limit: int,
    include_params: dict[str, Any],
    card: Callable[[dict[str, Any], timezone], dict[str, Any]],
) -> dict[str, Any]:
    """Files imported from the download client in a window, newest first."""
    start, end, zone = history_window(since, until, hours, utc_offset)
    payload = await client.get(
        "/history/since",
        params={
            "date": start.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "eventType": _IMPORTED_EVENT,
            **include_params,
        },
    )
    records = as_dicts(payload, "History")
    picked: list[tuple[Any, dict[str, Any]]] = []
    for record in records:
        if str(record.get("eventType") or "").casefold() != "downloadfolderimported":
            continue
        moment = history_moment(record.get("date"))
        if moment is not None and not (start <= moment < end):
            continue
        picked.append((moment, record))
    picked.sort(key=lambda pair: pair[0].timestamp() if pair[0] else 0, reverse=True)
    page = picked[:limit]
    return {
        "since": start.astimezone(zone).isoformat(),
        "until": end.astimezone(zone).isoformat(),
        "count": len(picked),
        "returned": len(page),
        "truncated": len(page) < len(picked),
        "imports": [card(record, zone) for _, record in page],
    }
