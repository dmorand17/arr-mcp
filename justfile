# Common commands. Run `just` to list them.

# The app reads .env itself via --env-file, so just doesn't load it too.
set dotenv-load := false

env_file := if path_exists(".env") == "true" { "--env-file .env" } else { "" }

default:
    @just --list

# Install dependencies from the lockfile, including dev tools
sync:
    uv sync --locked --extra dev

# Refresh uv.lock after changing dependencies
lock:
    uv lock

# Run the server, loading .env when present (e.g. `just run --transport http`)
run *args:
    uv run {{env_file}} arr-mcp {{args}}

# Run the tests; extra args pass through (e.g. `just test -k radarr`)
test *args:
    uv run pytest {{args}}

# Lint and check formatting, no changes
lint:
    uv run ruff check
    uv run ruff format --check

# Apply lint autofixes and formatting
fmt:
    uv run ruff check --fix
    uv run ruff format

# Validate docker-compose.yml interpolation with placeholder secrets
compose-config:
    MCP_AUTH_TOKEN=ci SONARR_API_KEY=ci RADARR_API_KEY=ci docker compose config --quiet

# Everything CI runs; run it before finishing
check: lint test compose-config build

# Build the Docker image locally as arr-mcp:dev
build:
    docker build --tag arr-mcp:dev .

# Start the Compose service in the background (reads .env)
up:
    docker compose up -d

# Stop the Compose service
down:
    docker compose down

# Follow the container logs (e.g. `just logs --since 10m`)
logs *args:
    docker compose logs -f {{args}} arr-mcp

# Print a fresh random value for MCP_AUTH_TOKEN
@token:
    openssl rand -hex 32

# Set the version in pyproject.toml, uv.lock and __init__.py (e.g. `just bump 0.3.0`)
bump version:
    uv version {{version}}
    sed -i.bak 's/^__version__ = ".*"$/__version__ = "{{version}}"/' src/arr_mcp/__init__.py && rm src/arr_mcp/__init__.py.bak

# Tag the current version on main and push the tag, which tests, publishes the image and makes the GitHub release
release:
    #!/usr/bin/env bash
    set -euo pipefail
    version=$(uv version --short)
    git fetch origin main --tags
    if [ "$(git rev-parse --abbrev-ref HEAD)" != "main" ]; then echo "Switch to main first." >&2; exit 1; fi
    if [ -n "$(git status --porcelain)" ]; then echo "Commit or stash your changes first." >&2; exit 1; fi
    if [ "$(git rev-parse HEAD)" != "$(git rev-parse origin/main)" ]; then echo "main is not the same as origin/main; pull or push first." >&2; exit 1; fi
    if git rev-parse -q --verify "refs/tags/v$version" > /dev/null; then echo "v$version already exists; run 'just bump <next>' first." >&2; exit 1; fi
    if ! grep -q "^## \[$version\]" CHANGELOG.md; then echo "CHANGELOG.md has no '## [$version]' section." >&2; exit 1; fi
    git tag -a "v$version" -m "v$version"
    git push origin "v$version"
    echo "Pushed v$version. Watch it at https://github.com/dmorand17/arr-mcp/actions/workflows/publish.yml"
