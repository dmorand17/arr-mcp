<p align="center">
  <img src="assets/banner.svg" alt="arr-mcp: Sonarr + Radarr for AI agents over MCP" width="100%">
</p>

<p align="center">
  <a href="https://github.com/dmorand17/arr-mcp/actions/workflows/ci.yml"><img alt="CI" src="https://github.com/dmorand17/arr-mcp/actions/workflows/ci.yml/badge.svg"></a>
  <a href="https://github.com/dmorand17/arr-mcp/actions/workflows/publish.yml"><img alt="Publish" src="https://github.com/dmorand17/arr-mcp/actions/workflows/publish.yml/badge.svg"></a>
  <a href="https://github.com/dmorand17/arr-mcp/pkgs/container/arr-mcp"><img alt="GHCR" src="https://img.shields.io/badge/ghcr.io-dmorand17%2Farr--mcp-2496ED?style=flat-square&logo=docker&logoColor=white"></a>
  <a href="https://www.python.org/downloads/"><img alt="Python 3.14+" src="https://img.shields.io/badge/Python-3.14%2B-3776AB?style=flat-square&logo=python&logoColor=white"></a>
  <a href="https://github.com/PrefectHQ/fastmcp"><img alt="FastMCP 4.x" src="https://img.shields.io/badge/FastMCP-4.x-5B4DFF?style=flat-square"></a>
  <a href="https://modelcontextprotocol.io"><img alt="MCP stdio and streamable HTTP" src="https://img.shields.io/badge/MCP-stdio%20%2B%20HTTP-111827?style=flat-square"></a>
</p>

A small MCP server for a personal Sonarr and Radarr v3 library. It speaks stdio for Claude Desktop and streamable HTTP for remote agents, such as through a Cloudflare Tunnel at `https://mcp.example.com`.

The banner and icon are original artwork for this project.

## 🚀 Quick start

Copy `.env.example` to `.env` and set `MCP_AUTH_TOKEN` (`openssl rand -hex 32`), `SONARR_API_KEY`, and `RADARR_API_KEY`. The API keys are in each app under Settings → General → Security.

```bash
docker compose pull arr-mcp
docker compose up -d
```

Compose expects Sonarr and Radarr in the same project, at `http://sonarr:8989` and `http://radarr:7878`. Point your Cloudflare Tunnel at the container:

```yaml
ingress:
  - hostname: mcp.example.com
    service: http://arr-mcp:8000
  - service: http_status:404
```

If cloudflared runs on the host instead, uncomment the `127.0.0.1:8000:8000` port in `docker-compose.yml` and use `http://127.0.0.1:8000`.

Clients connect to `https://mcp.example.com` with `Authorization: Bearer <MCP_AUTH_TOKEN>`.

## 🛠️ Tools

- **Write tools** add a title, queue a search, turn monitoring on or off, replace one stuck download (remove it from the queue and download client, blocklist the release, search again), delete one episode or movie file, or download one release you picked. Everything else is read-only, including the MDBList list tools.
- **Destructive tools:** `sonarr_delete_episode_file`, `radarr_delete_movie_file`, `sonarr_grab_release` with `replace_episode_file_id` and `radarr_grab_release` with `replace_movie_file_id` are the only tools that delete from disk. Each removes one episode or movie file by id (to the app's recycle bin if one is set), and all four are marked destructive so clients can ask before running them.
- **Limits:** no tool deletes titles from the library, and there are no settings or indexer tools.
- **Output:** list results are numbered in a `#` column so you can refer to a row by number.
- **Config:** if only one app is configured, only its tools are registered.

When adding without a profile or folder, `*_DEFAULT_QUALITY_PROFILE` and `*_DEFAULT_ROOT_FOLDER` are used if set. Otherwise a single quality profile or root folder is used as-is, and otherwise the server picks a profile named like `HD-1080p` or `Any`, and the root folder with the most free space. Adding does not start a search unless you set `search_for_missing` or `search_for_movie`. Movies are added with minimum availability `released` unless you pass `announced` or `inCinemas`.

| Sonarr | Radarr | Access | What it does |
| --- | --- | --- | --- |
| `sonarr_status` | `radarr_status` | Read | Version and health checks |
| `sonarr_list_series` | `radarr_list_movies` | Read | Library, with optional title or tvdb/tmdb id filter; `sort=size` ranks shows by space on disk |
| | `radarr_check_movies` | Read | Check up to 1000 IMDb or TMDb ids against the library in one call: have, wanted, unmonitored, excluded or not in the library |
| | `mdblist_find_lists` | Read | Find public MDBList lists by name (IMDb Top 250, Rotten Tomatoes, Metacritic and more), or the most liked lists. Needs `MDBLIST_API_KEY` |
| | `mdblist_list_movies` | Read | Movies on an MDBList list in rank order, each checked against Radarr; `missing_only` keeps the ones you don't have. Needs `MDBLIST_API_KEY` |
| `sonarr_lookup_series` | `radarr_lookup_movie` | Read | Search by name, returns `tvdbId` / `tmdbId` |
| `sonarr_list_quality_profiles` | `radarr_list_quality_profiles` | Read | Quality profile ids and names |
| `sonarr_list_root_folders` | `radarr_list_root_folders` | Read | Root folders and free space |
| `sonarr_queue` | `radarr_queue` | Read | Download queue |
| `sonarr_missing` | `radarr_missing` | Read | Wanted items with no file |
| `sonarr_calendar` | `radarr_calendar` | Read | Upcoming releases, default next 7 days |
| `sonarr_history` | `radarr_history` | Read | Episodes or movies imported in a window, default last 24 hours |
| `sonarr_disk_space` | `radarr_disk_space` | Read | Free and total space per root folder, with a low-space flag |
| `sonarr_stuck_downloads` | `radarr_stuck_downloads` | Read | Queue items with a warning, import error or failure |
| `sonarr_cutoff_unmet` | `radarr_cutoff_unmet` | Read | Titles with a file below the profile's cutoff |
| `sonarr_series_detail` | | Read | One show's seasons, counts and missing episodes, by name or id |
| `sonarr_episode_files` | | Read | One show's episode files with size, runtime, quality and a large flag; filter to large files, a minimum size or a season, sort by size |
| `sonarr_large_episode_files` | | Read | Large episode files across the whole library, largest first. Large means 4 GiB per hour of runtime by default (2 GiB for a 30-minute episode), or a flat `min_size_gib` |
| | `radarr_largest_movies` | Read | The largest movie files in the library, top 25 by default, with size, Rotten Tomatoes, IMDb and Metacritic scores, GiB per hour, quality and resolution; `min_size_gib` keeps only files at least that big, `rt_below` only movies under a Rotten Tomatoes score |
| | `radarr_movie_releases` | Read | Releases the indexers offer for one movie, newest first (or `sort=size` / `sort=quality`). By default lists only releases the movie's quality profile allows, and `pick` names the smallest playable one among the newest 25 |
| `sonarr_episode_releases` | | Read | Releases the indexers offer for one episode, newest first (or `sort=size` / `sort=quality`). By default lists only releases the series' quality profile allows that are under the large limit, and `pick` names the smallest playable in-profile release among the newest 25 |
| `sonarr_add_series` | `radarr_add_movie` | **Write** | Add by `tvdb_id` / `tmdb_id` or `imdb_id` |
| `sonarr_search` | `radarr_search` | **Write** | Queue a series/episode or movie search |
| `sonarr_search_missing` | | **Write** | Search the missing episodes of one show, by name |
| `sonarr_blocklist_and_search` | `radarr_blocklist_and_search` | **Write** | Remove one stuck download, blocklist it, search again |
| `sonarr_set_monitored` | `radarr_set_monitored` | **Write** | Turn monitoring on or off for a series, a season or a movie |
| `sonarr_delete_episode_file` | | **Write, destructive** | Delete one episode file from disk by `episodeFileId`; `search_after` queues a re-download |
| `sonarr_season_picks` | | Read | One pick for every missing episode of a season from a single Sonarr season search: the smallest playable in-profile release among the newest 25, with an optional `min_size_gib` |
| `sonarr_grab_releases` | | **Write** | Download up to 25 picks (`guid` and `indexer_id`) in one call; never deletes anything |
| `sonarr_grab_release` | `radarr_grab_release` | **Write, destructive** | Download the release you picked by `guid` and `indexerId`; `replace_episode_file_id` or `replace_movie_file_id` deletes the large file once the app accepts the grab, so the smaller copy imports in its place |
| | `radarr_delete_movie_file` | **Write, destructive** | Delete one movie file from disk by `movieFileId`; `search_after` queues an automatic re-download |

### Swapping a large file for a smaller copy

Both apps follow the same rule: releases are listed newest first, and `pick` is the smallest playable release among the newest 25 that the title's quality profile allows (its quality is in the profile and its custom format score meets the profile's minimum). Playable means the codec in the release name is not AV1 or VVC, which many TVs, streaming sticks and older players can't play; H.264, HEVC/x265 (10-bit included) and names with no codec count as playable. Each row shows its `codec` and `playable`, and `pickRule` states the rule. `pick_from_newest` changes how many of the newest releases the pick looks at (up to 100), and `UNPLAYABLE_CODECS` in `src/arr_mcp/formatting.py` sets which codecs it skips. Ask something like "what are my 25 largest movies?" or "which movies over 5 GB score under 50% on Rotten Tomatoes?" (`radarr_largest_movies` with `min_size_gib` and `rt_below`) or "do I have any large episode files?" (`sonarr_large_episode_files`), then "find a smaller copy of #3": the agent lists releases with `radarr_movie_releases` or `sonarr_episode_releases`. Once you choose one, `radarr_grab_release` with `replace_movie_file_id` (or `sonarr_grab_release` with `replace_episode_file_id`) downloads it and deletes the large file as soon as the app accepts the grab, so the smaller copy imports in its place.

### Comparing top lists with Radarr

IMDb and Rotten Tomatoes have no public API, so list tools go through [MDBList](https://mdblist.com), which mirrors their top lists, and many others, with IMDb and TMDb ids. Sign in at mdblist.com, copy the free key under Preferences → API Key, and set `MDBLIST_API_KEY`. Then ask for something like "which movies on the IMDb Top 250 don't I have?": the agent finds the list with `mdblist_find_lists` and reads it with `mdblist_list_movies` and `missing_only`. The MDBList tools are listed whenever Radarr is configured; without a key they answer with these setup steps. For ids from anywhere else, `radarr_check_movies` does the same check.

## 🔌 Clients

### Claude Desktop (stdio)

Add to `claude_desktop_config.json` (`~/Library/Application Support/Claude/` on macOS, `~/.config/Claude/` on Linux). stdio needs no token; the local process is the trust boundary.

```json
{
  "mcpServers": {
    "arr-mcp": {
      "command": "uv",
      "args": ["run", "--directory", "/ABSOLUTE/PATH/TO/arr-mcp", "arr-mcp"],
      "env": {
        "SONARR_URL": "http://127.0.0.1:8989",
        "SONARR_API_KEY": "your-sonarr-api-key",
        "RADARR_URL": "http://127.0.0.1:7878",
        "RADARR_API_KEY": "your-radarr-api-key"
      }
    }
  }
}
```

### Claude Code and other HTTP clients

```json
{
  "mcpServers": {
    "arr-mcp": {
      "type": "http",
      "url": "https://mcp.example.com",
      "headers": {
        "Authorization": "Bearer your-mcp-auth-token"
      }
    }
  }
}
```

### claude.ai (browser sign-in)

claude.ai custom connectors need OAuth. Set `MCP_OAUTH_PROVIDER` to `github` or `google` and follow [docs/oauth-github.md](docs/oauth-github.md) or [docs/oauth-google.md](docs/oauth-google.md). Only allowlisted users get in, and the bearer token keeps working. One process runs one provider (FastMCP `GitHubProvider` or `GoogleProvider`), and client registrations live in an encrypted store on a persistent volume.

## 📜 Logs

Each tool call writes one line to stderr (`docker logs arr-mcp`), with the tool name, its arguments, how long it took, whether it worked, and who called it:

```
2026-12-14 20:58:01,234 INFO arr_mcp.tools tool sonarr_episode_files args={"large_only":true,"show":"The Sopranos"} ok 0.84s identity=owner via bearer
2026-12-14 20:58:09,512 WARNING arr_mcp.tools tool sonarr_delete_episode_file args={"episode_file_id":99} error=ToolError: Sonarr returned HTTP 404: HTTP 404 0.12s identity=owner via bearer
```

Arguments are cut at 300 characters. Write tools also log a `write` line with the caller. Uvicorn's access lines are kept only for failed requests (HTTP 400 and up), since each tool call already has its own line.

## 🔒 Security

- HTTP mode refuses to start (exit 2) without `MCP_AUTH_TOKEN`, and returns 401 to any request without a valid credential.
- Sonarr and Radarr keys are sent only as `X-Api-Key`. Tokens and keys are never logged.
- Set an app's URL and API key together, or neither. URLs with credentials or a query string are rejected.
- No host port is published by default. Other containers reach `http://arr-mcp:8000`.
- Optionally put a Cloudflare Access application with a Service Auth policy in front of the hostname. Clients then send `CF-Access-Client-Id` and `CF-Access-Client-Secret` headers in addition to the bearer token.

Check that a request without the token gets a 401:

```bash
curl -sS -o /dev/null -w '%{http_code}\n' -X POST https://mcp.example.com \
  -H 'Content-Type: application/json' \
  -H 'Accept: application/json, text/event-stream' \
  -d '{}'
```

## ⚙️ Configuration

| Variable | Required | Purpose |
| --- | --- | --- |
| `SONARR_URL` / `RADARR_URL` | With that app | Base URL. A `/api/v3` suffix is stripped. |
| `SONARR_API_KEY` / `RADARR_API_KEY` | With that app | Sent as `X-Api-Key`. |
| `SONARR_DEFAULT_QUALITY_PROFILE` / `RADARR_DEFAULT_QUALITY_PROFILE` | No | Profile name or id used when an add names none. Must exist on the server. |
| `SONARR_DEFAULT_ROOT_FOLDER` / `RADARR_DEFAULT_ROOT_FOLDER` | No | Root folder path used when an add names none. Must exist on the server. |
| `MCP_TRANSPORT` | No | `stdio` (default) or `http`. |
| `MCP_HOST` / `MCP_PORT` | No | Default `0.0.0.0` / `8000`. |
| `MCP_HTTP_PATH` | No | Default `/`. |
| `MCP_AUTH_TOKEN` | HTTP | Bearer token, environment only. Shorter than 16 characters logs a warning. |
| `MCP_OAUTH_PROVIDER` | No | `github` or `google`. Empty means bearer only. |
| `MCP_PUBLIC_URL` | OAuth | Public origin, no path. |
| `MCP_JWT_SIGNING_KEY` | OAuth | Encrypts the OAuth store and signs tokens. Keep it stable. |
| `MCP_OAUTH_STORAGE` | OAuth | Default `/var/lib/arr-mcp/oauth`. |
| `MCP_GITHUB_CLIENT_ID` / `_SECRET` / `_ALLOWLIST` | GitHub OAuth | Allowlist is comma-separated usernames. |
| `MCP_GOOGLE_CLIENT_ID` / `_SECRET` / `_ALLOWLIST` | Google OAuth | Allowlist is comma-separated emails. |
| `ARR_HTTP_TIMEOUT` | No | Seconds per Sonarr/Radarr call. Default `30`. |
| `MDBLIST_API_KEY` | For MDBList tools | Free key from mdblist.com, Preferences → API Key. Sent to `api.mdblist.com` as the `apikey` parameter and never logged. |

The CLI flags `--transport`, `--host`, `--port`, and `--http-path` override their variables. Run `arr-mcp --help` for the full list.

## 📦 Container image

An image is published only when a new version reaches `main`. A push to `main` that changes `pyproject.toml` to a version with no release yet runs lint and tests, then publishes `ghcr.io/dmorand17/arr-mcp:1.2.3`, `:1.2`, `:sha-<short>` and `:latest`, tags `v1.2.3` and makes a GitHub release with that version's notes from `CHANGELOG.md`. A pre-release version such as `1.3.0-rc.1` publishes `:1.3.0-rc.1` and leaves `latest` where it is. Other pushes to `main` and pull requests only run CI. Images are built for `linux/amd64` and `linux/arm64`. Pin a version in Compose if you don't want `latest` to move:

```yaml
image: ghcr.io/dmorand17/arr-mcp:1.2.3
```

## 🧑‍💻 Development

Requires Python 3.14+, [uv](https://docs.astral.sh/uv/), and [just](https://just.systems). Run `just` to list the commands.

```bash
just sync                     # install deps
just run                      # stdio
just run --transport http     # HTTP on 0.0.0.0:8000 (needs MCP_AUTH_TOKEN)
just test -k radarr           # tests; extra args pass to pytest
just fmt                      # apply lint fixes and formatting
just check                    # lint, tests, compose config, image build, same as CI
just up                       # start the Compose service (also: down, logs)
just token                    # print a fresh MCP_AUTH_TOKEN
```

### Releasing

1. On a branch, run `just bump 0.3.0`. It sets the version in `pyproject.toml`, `uv.lock` and `src/arr_mcp/__init__.py`, and moves what is under `## [Unreleased]` in `CHANGELOG.md` to `## [0.3.0] - <today>`. It stops if `[Unreleased]` is empty. Read the changelog before you commit.
2. Merge that to `main`. The Publish workflow sees a version with no release, tests it, publishes the image, tags `v0.3.0` and creates the GitHub release. There is nothing else to run.

The workflow fails if `pyproject.toml` and `__init__.py` disagree, or if the changelog has no section for the version. A push that changes `pyproject.toml` without a new version, such as a dependency update, publishes nothing.

The tests mock Sonarr and Radarr with respx, and cover auth, the OAuth allowlist, and both transports.

## ⚠️ Limitations

- Sonarr and Radarr only. No Lidarr, Readarr, Prowlarr, or download clients.
- MDBList lists are read for movies only. Shows on a list are counted and skipped, and MDBList's external (mirrored) list URLs aren't supported yet.
- One OAuth provider per process. To offer both GitHub and Google, run two deployments on two hostnames.

## 🤝 Contributing

See [.github/CONTRIBUTING.md](.github/CONTRIBUTING.md).

## 📄 License

[MIT](LICENSE)
