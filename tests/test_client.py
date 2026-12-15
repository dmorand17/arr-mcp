import httpx
import pytest
import respx
from fastmcp.exceptions import ToolError

from arr_mcp.client import ArrClient


@pytest.fixture
def client() -> ArrClient:
    return ArrClient("Sonarr", "http://host/sonarr", "super-secret-key", timeout=5)


async def test_request_keeps_the_url_prefix_and_redacts_the_key(client: ArrClient):
    with respx.mock() as router:
        route = router.get("http://host/sonarr/api/v3/system/status").mock(
            return_value=httpx.Response(401, json={"message": "rejected super-secret-key"})
        )
        with pytest.raises(ToolError) as exc:
            await client.get("/system/status")
    assert route.calls[0].request.headers["X-Api-Key"] == "super-secret-key"
    assert "apikey" not in str(route.calls[0].request.url).lower()
    message = str(exc.value)
    assert "401" in message
    assert "super-secret-key" not in message


async def test_redirects_do_not_include_the_location_header(client: ArrClient):
    with respx.mock() as router:
        router.get("http://host/sonarr/api/v3/series").mock(
            return_value=httpx.Response(
                302, headers={"Location": "http://evil.example/super-secret-key"}
            )
        )
        with pytest.raises(ToolError) as exc:
            await client.get("/series")
    message = str(exc.value)
    assert "302" in message
    assert "super-secret-key" not in message
    assert "evil.example" not in message


async def test_calls_share_one_http_client_until_the_pool_is_closed(client: ArrClient):
    with respx.mock() as router:
        router.get("http://host/sonarr/api/v3/series").mock(
            return_value=httpx.Response(200, json=[])
        )
        await client.get("/series")
        first = client.pool.client()
        await client.get("/series")
        assert client.pool.client() is first
        await client.pool.aclose()
        assert first.is_closed
        await client.get("/series")
        assert client.pool.client() is not first
    await client.pool.aclose()
