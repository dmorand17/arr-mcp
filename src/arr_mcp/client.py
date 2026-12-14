"""Small async client for the Sonarr and Radarr v3 APIs."""

from __future__ import annotations

from typing import Any

import httpx
from fastmcp.exceptions import ToolError


class ArrClient:
    """Call one *arr app. The API key is sent as X-Api-Key and never logged here."""

    def __init__(self, app: str, base_url: str, api_key: str, timeout: float) -> None:
        self.app = app
        self.base_url = base_url.rstrip("/")
        self._api_key = api_key
        self._timeout = timeout

    def __repr__(self) -> str:
        return f"ArrClient(app={self.app!r}, base_url={self.base_url!r})"

    def _url(self, path: str) -> str:
        if not path.startswith("/"):
            path = f"/{path}"
        if not path.startswith("/api/"):
            path = f"/api/v3{path}"
        return f"{self.base_url}{path}"

    def _redact(self, text: str) -> str:
        if self._api_key:
            text = text.replace(self._api_key, "[redacted]")
        return text

    def _detail(self, response: httpx.Response) -> str:
        message = ""
        try:
            body = response.json()
        except Exception:
            body = None
        if isinstance(body, dict):
            raw = body.get("message") or body.get("error") or body.get("title")
            if raw:
                message = str(raw)
        elif isinstance(body, list):
            parts: list[str] = []
            for item in body:
                if not isinstance(item, dict):
                    continue
                text = item.get("errorMessage") or item.get("message")
                prop = item.get("propertyName")
                if text and prop:
                    parts.append(f"{prop}: {text}")
                elif text:
                    parts.append(str(text))
            message = "; ".join(parts)
        message = self._redact(message.strip()) or f"HTTP {response.status_code}"
        return message[:500]

    async def _request(
        self,
        method: str,
        path: str,
        *,
        params: dict[str, Any] | None = None,
        json: dict[str, Any] | None = None,
        timeout: float | None = None,
    ) -> Any:
        headers = {"X-Api-Key": self._api_key, "Accept": "application/json"}
        url = self._url(path)
        try:
            async with httpx.AsyncClient(
                timeout=max(self._timeout, timeout or 0),
                follow_redirects=False,
                headers=headers,
            ) as http:
                response = await http.request(method, url, params=params, json=json)
        except httpx.TimeoutException:
            raise ToolError(f"{self.app} timed out at {self.base_url}") from None
        except httpx.HTTPError:
            raise ToolError(f"Could not reach {self.app} at {self.base_url}") from None

        if 300 <= response.status_code < 400:
            raise ToolError(
                f"{self.app} returned HTTP {response.status_code} for {path}. Check the base URL."
            )
        if response.status_code >= 400:
            raise ToolError(
                f"{self.app} returned HTTP {response.status_code}: {self._detail(response)}"
            )
        if response.status_code == 204 or not response.content:
            return None
        try:
            return response.json()
        except Exception:
            raise ToolError(f"{self.app} returned a non-JSON response") from None

    async def get(
        self, path: str, params: dict[str, Any] | None = None, timeout: float | None = None
    ) -> Any:
        """GET a path. timeout raises the client's own timeout for one slow call."""
        return await self._request("GET", path, params=params, timeout=timeout)

    async def post(self, path: str, json: dict[str, Any]) -> Any:
        return await self._request("POST", path, json=json)

    async def put(self, path: str, json: dict[str, Any]) -> Any:
        return await self._request("PUT", path, json=json)

    async def delete(self, path: str, params: dict[str, Any] | None = None) -> Any:
        return await self._request("DELETE", path, params=params)
