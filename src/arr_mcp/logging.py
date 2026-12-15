"""Logging setup that keeps API keys and the MCP bearer token out of logs."""

from __future__ import annotations

import logging
import sys


class SecretRedactionFilter(logging.Filter):
    """Replace known secrets in log records before they are formatted."""

    def __init__(self, secrets: list[str]) -> None:
        super().__init__()
        self._secrets = [secret for secret in secrets if secret]

    def filter(self, record: logging.LogRecord) -> bool:
        if not self._secrets:
            return True
        message = self._redact(record.getMessage())
        record.msg = message
        record.args = ()
        if record.exc_text:
            record.exc_text = self._redact(record.exc_text)
        return True

    def _redact(self, text: str) -> str:
        for secret in self._secrets:
            text = text.replace(secret, "[redacted]")
        return text

    def __repr__(self) -> str:
        return f"SecretRedactionFilter(count={len(self._secrets)})"


class FailedRequestsOnly(logging.Filter):
    """Keep Uvicorn access lines for failed requests and drop the routine ones.

    Each tool call already logs its own line, so a 200 here only repeats it with the
    Docker bridge address. A 401 or 5xx is not logged anywhere else.
    """

    def filter(self, record: logging.LogRecord) -> bool:
        args = record.args
        status = args[4] if isinstance(args, tuple) and len(args) >= 5 else None
        return not isinstance(status, int) or status >= 400


_FORMAT = "%(asctime)s %(levelname)s %(name)s %(message)s"


def _stderr_handler(secrets: list[str]) -> logging.Handler:
    handler = logging.StreamHandler(sys.stderr)
    handler.setFormatter(logging.Formatter(_FORMAT))
    handler.addFilter(SecretRedactionFilter(secrets))
    return handler


def configure_logging(secrets: list[str]) -> None:
    """Send info logs to stderr and keep HTTP client logs from dumping headers.

    The arr_mcp logger owns its handler. Uvicorn's dictConfig replaces the
    root handlers when the HTTP server starts, and this handler still emits
    the startup lines.
    """
    handler = _stderr_handler(secrets)

    root = logging.getLogger()
    root.handlers.clear()
    root.addHandler(handler)
    root.setLevel(logging.INFO)

    arr = logging.getLogger("arr_mcp")
    arr.handlers.clear()
    arr.addHandler(_stderr_handler(secrets))
    arr.setLevel(logging.INFO)
    arr.propagate = False

    for name in ("httpx", "httpcore"):
        logging.getLogger(name).setLevel(logging.WARNING)


def uvicorn_log_config(secrets: list[str]) -> dict[str, object]:
    """Uvicorn log config that keeps access logs on stderr.

    Passing this as ``log_config`` stops Uvicorn from installing its own
    config, which would otherwise drop process logs or send access lines
    through a formatter that only accepts Uvicorn's five-argument records.
    ``disable_existing_loggers`` stays false so the arr_mcp handler survives.
    """
    return {
        "version": 1,
        "disable_existing_loggers": False,
        "filters": {
            "redact": {
                "()": "arr_mcp.logging.SecretRedactionFilter",
                "secrets": secrets,
            },
            "failed_only": {"()": "arr_mcp.logging.FailedRequestsOnly"},
        },
        "formatters": {"plain": {"format": _FORMAT}},
        "handlers": {
            "stderr": {
                "class": "logging.StreamHandler",
                "stream": "ext://sys.stderr",
                "formatter": "plain",
                "filters": ["redact"],
            }
        },
        "loggers": {
            "uvicorn": {"handlers": ["stderr"], "level": "INFO", "propagate": False},
            "uvicorn.error": {"handlers": ["stderr"], "level": "INFO", "propagate": False},
            "uvicorn.access": {
                "handlers": ["stderr"],
                "level": "INFO",
                "propagate": False,
                "filters": ["failed_only"],
            },
            "arr_mcp": {"handlers": ["stderr"], "level": "INFO", "propagate": False},
        },
    }
