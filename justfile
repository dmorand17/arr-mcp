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

# Set the version in pyproject.toml, uv.lock and __init__.py and date the changelog (e.g. `just bump 0.3.0`). Merging that to main publishes the release
bump version:
    #!/usr/bin/env bash
    set -euo pipefail
    if ! sed -n '/^## \[Unreleased\]/,/^## \[[0-9]/p' CHANGELOG.md | grep -q '^- '; then
        echo "CHANGELOG.md has nothing under [Unreleased]." >&2
        exit 1
    fi
    uv version {{version}}
    sed -i.bak 's/^__version__ = ".*"$/__version__ = "{{version}}"/' src/arr_mcp/__init__.py && rm src/arr_mcp/__init__.py.bak
    awk -v v="{{version}}" -v d="$(date +%F)" '{ print } /^## \[Unreleased\]$/ { print ""; print "## [" v "] - " d }' CHANGELOG.md > CHANGELOG.md.new
    mv CHANGELOG.md.new CHANGELOG.md
