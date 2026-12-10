# Contributing

## Issues

Open an issue before starting work on a non-trivial change so we can discuss
the approach.

## Development setup

Requires Python 3.14 and [uv](https://docs.astral.sh/uv/).

```bash
git clone https://github.com/dmorand17/arr-mcp
cd arr-mcp
uv sync --extra dev
```

## Running tests

```bash
uv run pytest
```

Linting and format checks:

```bash
uv run ruff check
uv run ruff format --check
```

## Pull requests

- Target `main`.
- Keep the diff focused; one concern per PR.
- Tests are required for new behaviour. The suite mocks Sonarr and Radarr with
  `respx`; add a fixture in `tests/helpers.py` if you need a new endpoint.
- Run `uv run pytest` and both ruff commands locally before pushing.
