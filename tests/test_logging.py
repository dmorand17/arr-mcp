"""Startup lines and failed-request access logs stay on stderr after Uvicorn configures logging."""

from __future__ import annotations

import logging

from uvicorn.config import Config

from arr_mcp import __version__
from arr_mcp.cli import log_startup
from arr_mcp.logging import configure_logging, uvicorn_log_config
from tests.helpers import make_settings


def test_startup_and_access_logs_survive_uvicorn(capsys):
    secret = "sekrit-token"
    configure_logging([secret])
    config = Config(
        lambda scope, receive, send: None,
        host="127.0.0.1",
        port=9,
        log_config=uvicorn_log_config([secret]),
        access_log=True,
    )
    config.configure_logging()
    logging.getLogger("arr_mcp").info("arr-mcp transport=http sonarr=http://sonarr.test")
    logging.getLogger("arr_mcp").info("arr-mcp http listening on http://0.0.0.0:8000/ auth=bearer")
    access = logging.getLogger("uvicorn.access")
    access.info('%s - "%s %s HTTP/%s" %d', "127.0.0.1:1", "POST", "/", "1.1", 200)
    access.info('%s - "%s %s HTTP/%s" %d', "127.0.0.1:2", "POST", "/", "1.1", 401)
    logging.getLogger("uvicorn.error").info("bearer %s", secret)

    captured = capsys.readouterr()
    text = captured.err + captured.out
    assert "arr-mcp transport=http" in text
    assert "arr-mcp http listening on http://0.0.0.0:8000/" in text
    assert 'POST / HTTP/1.1" 401' in text
    assert 'POST / HTTP/1.1" 200' not in text
    assert secret not in text
    assert "[redacted]" in text


def test_startup_line_names_the_version(caplog):
    caplog.set_level(logging.INFO, logger="arr_mcp")
    logging.getLogger("arr_mcp").propagate = True
    try:
        log_startup(make_settings())
    finally:
        logging.getLogger("arr_mcp").propagate = False
    assert f"arr-mcp {__version__} transport=stdio" in caplog.text
