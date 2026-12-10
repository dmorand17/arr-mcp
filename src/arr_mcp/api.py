"""Shared read helpers for the Sonarr and Radarr tools."""

from __future__ import annotations

from typing import Any

from fastmcp.exceptions import ToolError

from arr_mcp.client import ArrClient
from arr_mcp.formatting import (
    as_dicts,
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
