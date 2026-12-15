"""Shared read helpers for the Sonarr and Radarr tools."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from datetime import timezone
from typing import Any

from fastmcp.exceptions import ToolError

from arr_mcp.client import ArrClient
from arr_mcp.formatting import (
    as_dicts,
    command_card,
    disk_card,
    first_row,
    history_moment,
    history_window,
    is_stuck,
    page_records,
    profile_card,
    queue_card,
    root_card,
    status_card,
    stuck_card,
    table_rows,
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
DELETE = {
    "read_only_hint": False,
    "destructive_hint": True,
    "idempotent_hint": True,
    "open_world_hint": True,
}


async def profile_or_empty(client: ArrClient, profile_id: Any) -> dict[str, Any]:
    """The quality profile for an id, or an empty dict when it cannot be read."""
    if not isinstance(profile_id, int) or profile_id <= 0:
        return {}
    try:
        profile = await client.get(f"/qualityprofile/{profile_id}")
    except ToolError:
        return {}
    return profile if isinstance(profile, dict) else {}


async def system_status(client: ArrClient) -> dict[str, Any]:
    status, health = await asyncio.gather(
        client.get("/system/status"), client.get("/health"), return_exceptions=True
    )
    if isinstance(status, BaseException):
        raise status
    if not isinstance(status, dict):
        raise ToolError(f"{client.app} status response was not an object")
    if isinstance(health, ToolError):
        card = status_card(client.app, status, [])
        card["healthError"] = str(health)
        return card
    if isinstance(health, BaseException):
        raise health
    issues = health if isinstance(health, list) else []
    return status_card(client.app, status, [item for item in issues if isinstance(item, dict)])


async def quality_profiles(client: ArrClient) -> dict[str, Any]:
    payload = await client.get("/qualityprofile")
    profiles = as_dicts(payload, "Quality profiles")
    return {"profiles": table_rows([profile_card(profile) for profile in profiles])}


async def root_folders(client: ArrClient) -> dict[str, Any]:
    payload = await client.get("/rootfolder")
    folders = as_dicts(payload, "Root folders")
    return {"rootFolders": table_rows([root_card(folder) for folder in folders])}


async def paged_cards(
    client: ArrClient,
    path: str,
    params: dict[str, Any],
    key: str,
    card: Callable[[dict[str, Any]], dict[str, Any]],
) -> dict[str, Any]:
    """One page of a paged endpoint as a table under key, with the paging fields."""
    records, paging = page_records(await client.get(path, params=params))
    return {**paging, key: table_rows([card(record) for record in records], first_row(paging))}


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
        **(extra_params or {}),
    }
    return await paged_cards(
        client, "/queue", params, "records", lambda r: queue_card(r, parent_key=parent_key)
    )


async def run_command(client: ArrClient, body: dict[str, Any], **extra: Any) -> dict[str, Any]:
    """Queue an *arr command and return its card."""
    return command_card(await client.post("/command", json=body), **extra)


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
        "imports": table_rows([card(record, zone) for _, record in page]),
    }


async def disk_space(client: ArrClient) -> dict[str, Any]:
    """Free space for each root folder, matched to the disk it sits on."""
    folders_payload, disks_payload = await asyncio.gather(
        client.get("/rootfolder"), client.get("/diskspace"), return_exceptions=True
    )
    if isinstance(folders_payload, BaseException):
        raise folders_payload
    folders = as_dicts(folders_payload, "Root folders")
    disk_error = None
    disks: list[dict[str, Any]] = []
    if isinstance(disks_payload, ToolError):
        disk_error = str(disks_payload)
    elif isinstance(disks_payload, BaseException):
        raise disks_payload
    else:
        try:
            disks = as_dicts(disks_payload, "Disk space")
        except ToolError as exc:
            disk_error = str(exc)
    cards = [disk_card(folder, disks) for folder in folders if folder.get("path")]
    result: dict[str, Any] = {
        "rootFolders": table_rows(cards),
        "anyLow": any(card.get("low") for card in cards),
        "lowMeans": "under 50 GiB or under 10% free",
    }
    if disk_error:
        result["diskSpaceError"] = disk_error
    return result


async def queue_details(client: ArrClient, include_params: dict[str, Any]) -> list[dict[str, Any]]:
    return as_dicts(await client.get("/queue/details", params=include_params), "Queue")


def stuck_downloads(records: list[dict[str, Any]], *, parent_key: str) -> dict[str, Any]:
    """Queue items with a warning or import error, one card per download."""
    cards: list[dict[str, Any]] = []
    by_download: dict[str, dict[str, Any]] = {}
    for record in records:
        if not is_stuck(record):
            continue
        card = stuck_card(record, parent_key=parent_key)
        key = str(record.get("downloadId") or "")
        if key and key in by_download:
            existing = by_download[key]
            episode = card.get("episode")
            if episode:
                existing.setdefault("episodes", [existing.pop("episode", None)])
                existing["episodes"] = [code for code in existing["episodes"] if code]
                existing["episodes"].append(episode)
                existing.pop("episodeId", None)
                existing.pop("episodeTitle", None)
            continue
        if key:
            by_download[key] = card
        cards.append(card)
    return {"queueTotal": len(records), "stuck": len(cards), "downloads": table_rows(cards)}


def find_queue_item(records: list[dict[str, Any]], queue_id: int, app: str) -> dict[str, Any]:
    for record in records:
        if record.get("id") == queue_id:
            return record
    raise ToolError(
        f"Queue item {queue_id} is not in the {app} queue. Check the stuck downloads list."
    )


async def remove_and_blocklist(client: ArrClient, record: dict[str, Any], force: bool) -> None:
    if not force and not is_stuck(record):
        raise ToolError(
            f"Queue item {record.get('id')} has no warning or import error. "
            "Pass force=true to replace a healthy download anyway."
        )
    await client.delete(
        f"/queue/{record['id']}",
        params={"removeFromClient": True, "blocklist": True, "skipRedownload": True},
    )
