"""Startup lines and Uvicorn access logs stay on stderr after Uvicorn configures logging."""

from __future__ import annotations

import logging

from uvicorn.config import Config

from arr_mcp.logging import configure_logging, uvicorn_log_config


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
    logging.getLogger("uvicorn.access").info(
        '%s - "%s %s HTTP/%s" %d',
        "127.0.0.1:1",
        "POST",
        "/",
        "1.1",
        200,
    )
    logging.getLogger("uvicorn.error").info("bearer %s", secret)

    captured = capsys.readouterr()
    text = captured.err + captured.out
    assert "arr-mcp transport=http" in text
    assert "arr-mcp http listening on http://0.0.0.0:8000/" in text
    assert 'POST / HTTP/1.1" 200' in text
    assert secret not in text
    assert "[redacted]" in text
