# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).

## [Unreleased]

### Added
- `radarr_history` and `sonarr_history` list what was imported from the download client on a day or in a window, newest first, with quality, size and import time.
- `sonarr_search_missing` queues a search for the aired, monitored episodes of one show that have no file. It takes a show name and refuses a name that matches no series or several.
- Server instructions ask clients to show lists of movies, series, episodes, queue or history items as a table.
- `radarr_add_movie` accepts `imdb_id` as well as `tmdb_id`, and a `minimum_availability` (default `released`).
- `radarr_lookup_movie` reads a bare `tt…` term as an IMDb id.
- MIT license, contributing guide, and security policy.
- Limitations section in the README.

### Changed
- GitHub Actions pinned to commit SHAs.

### Fixed
- `radarr_add_movie` sends `minimumAvailability`. Radarr treated a missing value as TBA, so a new movie counted as available at once.
- `radarr_add_movie` reports `alreadyInLibrary` when the movie was added between the lookup and the add, instead of an error.

## [0.1.0] - 2026-12-10

### Added
- Sonarr and Radarr MCP tools: search, add, and browse media.
- Streamable HTTP transport with bearer-token auth.
- Optional GitHub or Google OAuth for browser sign-in.
- Docker image published to `ghcr.io/dmorand17/arr-mcp`.
