FROM python:3.14-slim

COPY --from=ghcr.io/astral-sh/uv:0.13.13 /uv /uvx /bin/

RUN useradd --create-home --uid 10001 app
WORKDIR /app

ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_NO_DEV=1 \
    UV_PYTHON=/usr/local/bin/python \
    PATH="/app/.venv/bin:$PATH" \
    PYTHONUNBUFFERED=1 \
    MCP_TRANSPORT=http \
    MCP_HOST=0.0.0.0 \
    MCP_PORT=8000 \
    MCP_HTTP_PATH=/

COPY pyproject.toml uv.lock README.md LICENSE ./
COPY src ./src
RUN uv sync --frozen --no-dev --no-editable \
    && uv cache clean \
    && mkdir -p /var/lib/arr-mcp/oauth \
    && chown -R app:app /app /var/lib/arr-mcp

USER app
EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=3s --start-period=15s --retries=3 \
    CMD python -c "import os,socket; s=socket.create_connection(('127.0.0.1', int(os.environ.get('MCP_PORT','8000'))), 2); s.close()"

ENTRYPOINT ["arr-mcp"]
CMD ["--transport", "http", "--host", "0.0.0.0", "--port", "8000"]
