"""Small async client for the Sonarr and Radarr v3 APIs."""

from __future__ import annotations

from typing import Any

import httpx
from fastmcp.exceptions import ToolError


class HttpPool:
    """One httpx client for an upstream, so calls reuse connections.

    It is built on first use, so it belongs to the event loop that is running then,
    and aclose() drops it so the next call builds a new one.
    """

    def __init__(self, timeout: float, headers: dict[str, str]) -> None:
        self._timeout = timeout
        self._headers = headers
        self._http: httpx.AsyncClient | None = None

    def client(self) -> httpx.AsyncClient:
        if self._http is None:
            self._http = httpx.AsyncClient(
                timeout=self._timeout, follow_redirects=False, headers=self._headers
            )
        return self._http

    async def aclose(self) -> None:
        http, self._http = self._http, None
        if http is not None:
            await http.aclose()


class ArrClient:
    """Call one *arr app. The API key is sent as X-Api-Key and never logged here."""

    def __init__(self, app: str, base_url: str, api_key: str, timeout: float) -> None:
        self.app = app
        self.base_url = base_url.rstrip("/")
        self._api_key = api_key
        self._timeout = timeout
        self.pool = HttpPool(timeout, {"X-Api-Key": api_key, "Accept": "application/json"})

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
        url = self._url(path)
        try:
            response = await self.pool.client().request(
                method,
                url,
                params=params,
                json=json,
                timeout=max(self._timeout, timeout or 0),
            )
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
