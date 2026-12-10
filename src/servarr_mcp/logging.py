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


def configure_logging(secrets: list[str]) -> None:
    """Send info logs to stderr and keep HTTP client logs from dumping headers."""
    handler = logging.StreamHandler(sys.stderr)
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s %(message)s"))
    handler.addFilter(SecretRedactionFilter(secrets))

    root = logging.getLogger()
    root.handlers.clear()
    root.addHandler(handler)
    root.setLevel(logging.INFO)

    for name in ("httpx", "httpcore"):
        logging.getLogger(name).setLevel(logging.WARNING)
    for name in ("uvicorn", "uvicorn.error", "uvicorn.access"):
        logging.getLogger(name).setLevel(logging.INFO)
        logging.getLogger(name).addFilter(SecretRedactionFilter(secrets))
