"""Start the real server on stdio and streamable HTTP and list its tools."""

from __future__ import annotations

import os
import socket
import subprocess
import sys
import time
from pathlib import Path

import httpx
from fastmcp import Client
from fastmcp.client.transports import StdioTransport

from arr_mcp import __version__
from tests.helpers import RADARR_KEY, SONARR_KEY, TOKEN

ROOT = Path(__file__).resolve().parents[1]


def _env(**extra: str) -> dict[str, str]:
    env = {
        "PATH": os.environ.get("PATH", ""),
        "HOME": os.environ.get("HOME", "/tmp"),
        "LANG": os.environ.get("LANG", "C.UTF-8"),
        "PYTHONUNBUFFERED": "1",
        "SONARR_URL": "http://sonarr.test",
        "SONARR_API_KEY": SONARR_KEY,
        "RADARR_URL": "http://radarr.test",
        "RADARR_API_KEY": RADARR_KEY,
    }
    if os.environ.get("VIRTUAL_ENV"):
        env["VIRTUAL_ENV"] = os.environ["VIRTUAL_ENV"]
    env.update(extra)
    return env


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("0.0.0.0", 0))
        return sock.getsockname()[1]


def _secrets_absent(text: str) -> None:
    assert TOKEN not in text
    assert SONARR_KEY not in text
    assert RADARR_KEY not in text


def _wait_until(predicate, proc: subprocess.Popen[str], log_path: Path, timeout: float = 30) -> str:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if proc.poll() is not None:
            raise AssertionError(
                f"server exited {proc.returncode}: {log_path.read_text(errors='replace')}"
            )
        text = log_path.read_text(errors="replace") if log_path.exists() else ""
        if predicate(text):
            return text
        time.sleep(0.1)
    raise AssertionError(f"timed out\n{log_path.read_text(errors='replace')}")


def _stop(proc: subprocess.Popen[str]) -> None:
    if proc.poll() is not None:
        return
    proc.terminate()
    try:
        proc.wait(timeout=5)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.wait(timeout=5)


async def test_stdio_lists_tools(tmp_path: Path):
    log_path = tmp_path / "stdio.log"
    transport = StdioTransport(
        command=sys.executable,
        args=["-m", "arr_mcp"],
        env=_env(MCP_AUTH_TOKEN=TOKEN, MCP_TRANSPORT="stdio"),
        cwd=str(ROOT),
        keep_alive=False,
        log_file=log_path,
    )
    async with Client(transport, init_timeout=20) as client:
        names = {tool.name for tool in await client.list_tools()}
    assert "sonarr_status" in names
    assert "radarr_add_movie" in names
    assert len(names) == 48
    _secrets_absent(log_path.read_text(errors="replace"))


async def test_http_root_lists_tools_and_rejects_missing_bearer(tmp_path: Path):
    port = _free_port()
    log_path = tmp_path / "http.log"
    handle = log_path.open("w")
    proc = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "arr_mcp",
            "--transport",
            "http",
            "--host",
            "0.0.0.0",
            "--port",
            str(port),
        ],
        env=_env(MCP_AUTH_TOKEN=TOKEN),
        cwd=ROOT,
        stdout=handle,
        stderr=subprocess.STDOUT,
        text=True,
    )
    try:

        def _ready(text: str) -> bool:
            if f"http://0.0.0.0:{port}/" not in text:
                return False
            try:
                with socket.create_connection(("127.0.0.1", port), 0.2):
                    return True
            except OSError:
                return False

        text = _wait_until(_ready, proc, log_path)
        assert f"arr-mcp {__version__} transport=http" in text
        assert f"arr-mcp http listening on http://0.0.0.0:{port}/" in text
        assert f"http://0.0.0.0:{port}/mcp" not in text
        _secrets_absent(text)
        async with httpx.AsyncClient(timeout=5) as http:
            base = f"http://127.0.0.1:{port}/"
            missing = await http.post(base, content=b"{}")
            wrong = await http.post(
                base,
                headers={"Authorization": "Bearer " + ("nope" * 8)},
                content=b"{}",
            )
            # JSON streamable HTTP is POST. GET is not an MCP call.
            get_root = await http.get(base)
            other = await http.post(f"http://127.0.0.1:{port}/mcp", content=b"{}")
        assert missing.status_code == 401
        assert wrong.status_code == 401
        assert get_root.status_code in {401, 405}
        assert other.status_code == 404
        async with Client(base, auth=TOKEN, init_timeout=20) as client:
            names = {tool.name for tool in await client.list_tools()}
        assert "sonarr_queue" in names
        assert "radarr_calendar" in names
        handle.flush()
        access = log_path.read_text(errors="replace")
        assert "POST /" in access
        _secrets_absent(access)
    finally:
        handle.close()
        _stop(proc)


async def test_http_path_can_be_overridden(tmp_path: Path):
    port = _free_port()
    log_path = tmp_path / "custom.log"
    handle = log_path.open("w")
    proc = subprocess.Popen(
        [sys.executable, "-m", "arr_mcp", "--host", "0.0.0.0", "--port", str(port)],
        env=_env(MCP_AUTH_TOKEN=TOKEN, MCP_TRANSPORT="http", MCP_HTTP_PATH="/custom"),
        cwd=ROOT,
        stdout=handle,
        stderr=subprocess.STDOUT,
        text=True,
    )
    try:

        def _ready(text: str) -> bool:
            if f"http://0.0.0.0:{port}/custom" not in text:
                return False
            try:
                with socket.create_connection(("127.0.0.1", port), 0.2):
                    return True
            except OSError:
                return False

        _wait_until(_ready, proc, log_path)
        async with httpx.AsyncClient(timeout=5) as http:
            root = await http.post(f"http://127.0.0.1:{port}/", content=b"{}")
            guarded = await http.post(f"http://127.0.0.1:{port}/custom", content=b"{}")
        assert root.status_code == 404
        assert guarded.status_code == 401
        async with Client(f"http://127.0.0.1:{port}/custom", auth=TOKEN, init_timeout=20) as client:
            names = {tool.name for tool in await client.list_tools()}
        assert "sonarr_lookup_series" in names
    finally:
        handle.close()
        _stop(proc)


def test_http_refuses_to_start_without_a_token(tmp_path: Path):
    log_path = tmp_path / "refuse.log"
    with log_path.open("w") as handle:
        completed = subprocess.run(
            [
                sys.executable,
                "-m",
                "arr_mcp",
                "--transport",
                "http",
                "--host",
                "0.0.0.0",
                "--port",
                "8765",
            ],
            env=_env(),
            cwd=ROOT,
            stdout=handle,
            stderr=subprocess.STDOUT,
            text=True,
            timeout=20,
            check=False,
        )
    text = log_path.read_text(errors="replace")
    assert completed.returncode == 2
    assert "MCP_AUTH_TOKEN" in text
    assert SONARR_KEY not in text
    assert RADARR_KEY not in text
