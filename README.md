<p align="center">
  <img src="assets/banner.svg" alt="arr-mcp — Sonarr + Radarr for AI agents over MCP" width="100%">
</p>

<p align="center">
  <img src="assets/icon.svg" alt="" width="88">
</p>

<h1 align="center">arr-mcp</h1>

<p align="center">
  Sonarr + Radarr for AI agents over MCP.
</p>

<p align="center">
  <a href="https://github.com/dmorand17/arr-mcp/actions/workflows/ci.yml"><img alt="CI" src="https://github.com/dmorand17/arr-mcp/actions/workflows/ci.yml/badge.svg"></a>
  <a href="https://github.com/dmorand17/arr-mcp/actions/workflows/publish.yml"><img alt="Publish" src="https://github.com/dmorand17/arr-mcp/actions/workflows/publish.yml/badge.svg"></a>
  <a href="https://github.com/dmorand17/arr-mcp/pkgs/container/arr-mcp"><img alt="GHCR" src="https://img.shields.io/badge/ghcr.io-dmorand17%2Farr--mcp-2496ED?style=flat-square&logo=docker&logoColor=white"></a>
  <a href="https://www.python.org/downloads/"><img alt="Python 3.14+" src="https://img.shields.io/badge/Python-3.14%2B-3776AB?style=flat-square&logo=python&logoColor=white"></a>
  <a href="https://github.com/PrefectHQ/fastmcp"><img alt="FastMCP 4.x" src="https://img.shields.io/badge/FastMCP-4.x-5B4DFF?style=flat-square"></a>
  <a href="https://modelcontextprotocol.io"><img alt="MCP stdio and streamable HTTP" src="https://img.shields.io/badge/MCP-stdio%20%2B%20HTTP-111827?style=flat-square"></a>
</p>

A small MCP server for a personal Sonarr and Radarr v3 library. It speaks stdio, so Claude Desktop can launch it, and streamable HTTP, so a remote agent can reach it through the existing Cloudflare Tunnel at [https://mcp.example.com](https://mcp.example.com).

The banner and icon are original artwork for this project.

## Quick start

Add the service to the Compose file that already runs `sonarr` and `radarr`. On that shared network the app names resolve as `http://sonarr:8989` and `http://radarr:7878`.

```bash
export MCP_AUTH_TOKEN="$(openssl rand -hex 32)"
export SONARR_API_KEY=your-sonarr-api-key
export RADARR_API_KEY=your-radarr-api-key
```

```yaml
services:
  arr-mcp:
    image: ghcr.io/dmorand17/arr-mcp:latest
    # build: ./arr-mcp
    restart: unless-stopped
    environment:
      MCP_TRANSPORT: http
      MCP_HOST: 0.0.0.0
      MCP_PORT: "8000"
      MCP_HTTP_PATH: "/"
      MCP_AUTH_TOKEN: ${MCP_AUTH_TOKEN}
      SONARR_URL: http://sonarr:8989
      SONARR_API_KEY: ${SONARR_API_KEY}
      RADARR_URL: http://radarr:7878
      RADARR_API_KEY: ${RADARR_API_KEY}
```

`docker-compose.yml` in this repo is that service for when Sonarr and Radarr live in another Compose project. Set `MEDIA_NETWORK` to their network (`docker network ls`, often `<project>_default`). Uncomment `build: .` in that file only if you want to build from this checkout instead of pulling the image.

```bash
export MEDIA_NETWORK=your_network_name
docker compose pull arr-mcp
docker compose up -d
```

Point the existing Cloudflare Tunnel at the container. Leave the path alone so `https://mcp.example.com` arrives as `/`.

```yaml
ingress:
  - hostname: mcp.example.com
    service: http://arr-mcp:8000
  # keep your other hostnames above the catch-all
  - service: http_status:404
```

Clients use `https://mcp.example.com` and `Authorization: Bearer <MCP_AUTH_TOKEN>`.

## Container image

Pushes to `main` publish `ghcr.io/dmorand17/arr-mcp:latest` and `ghcr.io/dmorand17/arr-mcp:sha-<short>`. A git tag `v1.2.3` also publishes `1.2.3` and `1.2`. Images are `linux/amd64` and `linux/arm64`.

The repository is private, so the package is private until you change it. Log in once with a personal access token or fine-grained token that has `read:packages`:

```bash
docker login ghcr.io -u YOUR_GITHUB_USERNAME
```

Use the token as the password. To skip that login on other machines, open the package settings for `dmorand17/arr-mcp` and change the visibility to public.

Pull, or move an already running service onto a newer publish:

```bash
docker pull ghcr.io/dmorand17/arr-mcp:latest
docker compose pull arr-mcp && docker compose up -d arr-mcp
```

Pin Compose to a version when you do not want `latest` to move:

```yaml
image: ghcr.io/dmorand17/arr-mcp:1.2.3
```

`1.2` tracks the latest patch of that minor line. `sha-<short>` is the commit that built the image.

## Tools

Write tools add a series or movie, or queue a search. Everything else is read-only. There are no delete tools, no settings tools, and no indexer tools.

If only one of Sonarr or Radarr is configured, only that app's tools are registered.

Add defaults: one quality profile is used as-is; otherwise a profile named like `HD-1080p` or `Any`. One root folder is used as-is; otherwise the accessible folder with the most free space. `search_for_missing` and `search_for_movie` default to false, so adding a title does not start a download search unless you ask.

### Sonarr

| Tool | Access | What it returns or does |
| --- | --- | --- |
| `sonarr_status` | Read-only | Sonarr version and health checks |
| `sonarr_list_series` | Read-only | Library series, with an optional title or tvdb id filter |
| `sonarr_lookup_series` | Read-only | `series/lookup` by name, including `tvdbId` and whether it is already in the library |
| `sonarr_list_quality_profiles` | Read-only | Quality profile ids and names |
| `sonarr_list_root_folders` | Read-only | Root folder paths and free space |
| `sonarr_queue` | Read-only | Download queue |
| `sonarr_missing` | Read-only | Wanted episodes that still have no file |
| `sonarr_calendar` | Read-only | Upcoming episodes, default next 7 days |
| `sonarr_add_series` | WRITE | Add a series by `tvdb_id`. Profile and root folder default when omitted, and the result names the choice |
| `sonarr_search` | WRITE | Queue `SeriesSearch` or `EpisodeSearch` |

### Radarr

| Tool | Access | What it returns or does |
| --- | --- | --- |
| `radarr_status` | Read-only | Radarr version and health checks |
| `radarr_list_movies` | Read-only | Library movies, with an optional title or tmdb id filter |
| `radarr_lookup_movie` | Read-only | `movie/lookup` by name, including `tmdbId` |
| `radarr_list_quality_profiles` | Read-only | Quality profile ids and names |
| `radarr_list_root_folders` | Read-only | Root folder paths and free space |
| `radarr_queue` | Read-only | Download queue |
| `radarr_missing` | Read-only | Wanted movies that still have no file |
| `radarr_calendar` | Read-only | Movies releasing in the window, default next 7 days |
| `radarr_add_movie` | WRITE | Add a movie by `tmdb_id`. Profile and root folder default when omitted |
| `radarr_search` | WRITE | Queue `MoviesSearch` |

## Clients

### Claude Desktop

stdio example for `claude_desktop_config.json`. On macOS that file is `~/Library/Application Support/Claude/claude_desktop_config.json`. On Linux it is `~/.config/Claude/claude_desktop_config.json`.

Use localhost URLs when Claude Desktop and the *arr apps are on the same machine. The Docker service names `sonarr` and `radarr` resolve only inside the compose network.

```json
{
  "mcpServers": {
    "arr-mcp": {
      "command": "uv",
      "args": [
        "run",
        "--directory",
        "/ABSOLUTE/PATH/TO/arr-mcp",
        "arr-mcp"
      ],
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

stdio does not use `MCP_AUTH_TOKEN`. The local process is the trust boundary.

### Claude Code and other remote HTTP clients

Streamable HTTP clients, including Claude Code, call the public URL and send the bearer token on every request:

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

Claude Desktop can use the same URL and `Authorization: Bearer` header when it is talking to the tunnel instead of launching a local process. Omit `type` there if that client only accepts `url` and `headers`.

## Security

- HTTP mode listens on `0.0.0.0` and requires a credential on every request to the MCP endpoint. The path is `/` (`MCP_HTTP_PATH`), so the public URL has no extra path segment. `Authorization: Bearer <MCP_AUTH_TOKEN>` always works. Set `MCP_OAUTH_PROVIDER` to `github` or `google` to add browser sign-in for that one provider. Step-by-step setup is in [docs/oauth-github.md](docs/oauth-github.md) and [docs/oauth-google.md](docs/oauth-google.md). The callback on either provider is `https://mcp.example.com/auth/callback`.
- The server exits with status 2 if `MCP_AUTH_TOKEN` is missing, before it binds the port. Generate one with `openssl rand -hex 32`. Use at least 16 characters; shorter tokens log a warning and still work.
- A request without the bearer token gets HTTP 401. Check with:

```bash
curl -sS -o /dev/null -w '%{http_code}\n' -X POST https://mcp.example.com \
  -H 'Content-Type: application/json' \
  -H 'Accept: application/json, text/event-stream' \
  -d '{}'
```

- Sonarr and Radarr API keys are sent only as the `X-Api-Key` header. The process does not log the bearer token or the API keys.
- Set both the URL and the API key for an app, or neither. A URL with a username, password, or query string is rejected.
- The published host port in `docker-compose.yml` is left commented out. Containers on the same network use `http://arr-mcp:8000`. Uncomment `127.0.0.1:8000:8000` only when cloudflared runs on the host and needs a localhost port. That publish is bound to the host loopback; the server inside the container still listens on `0.0.0.0`.
- You can put a Cloudflare Access application in front of `mcp.example.com`. A service token is the option that works for non-browser MCP clients. Create the token in Zero Trust, then add an Access application for the hostname with a Service Auth policy that includes that token. The client sends the Access headers in addition to the MCP bearer token. Access checks them at the edge. The server still requires `Authorization: Bearer <MCP_AUTH_TOKEN>`.

```http
Authorization: Bearer your-mcp-auth-token
CF-Access-Client-Id: your-access-client-id
CF-Access-Client-Secret: your-access-client-secret
```

```json
{
  "mcpServers": {
    "arr-mcp": {
      "url": "https://mcp.example.com",
      "headers": {
        "Authorization": "Bearer your-mcp-auth-token",
        "CF-Access-Client-Id": "your-access-client-id",
        "CF-Access-Client-Secret": "your-access-client-secret"
      }
    }
  }
}
```

A browser login policy is a poor fit for an agent. Use the service token for those clients.

## Configuration

| Variable | Required | Purpose |
| --- | --- | --- |
| `SONARR_URL` | With Sonarr | Base URL, for example `http://sonarr:8989` or `http://127.0.0.1:8989`. A `/api/v3` suffix is stripped. |
| `SONARR_API_KEY` | With Sonarr | Sent as `X-Api-Key`. Settings → General → Security. |
| `RADARR_URL` | With Radarr | Base URL, for example `http://radarr:7878`. |
| `RADARR_API_KEY` | With Radarr | Sent as `X-Api-Key`. |
| `MCP_TRANSPORT` | No | `stdio` (default) or `http`. `--transport` overrides this. |
| `MCP_HOST` | HTTP | Bind address. Default `0.0.0.0`, so a tunnel or another container can connect. |
| `MCP_PORT` | HTTP | Default `8000`. |
| `MCP_HTTP_PATH` | HTTP | Streamable HTTP path. Default `/`. `--http-path` overrides this. |
| `MCP_AUTH_TOKEN` | HTTP | Bearer token. HTTP mode refuses to start when this is unset. Still accepted when OAuth is on. |
| `MCP_OAUTH_PROVIDER` | No | `github` or `google`. Unset keeps HTTP bearer-only. One process runs one provider. |
| `MCP_PUBLIC_URL` | With OAuth | Public origin, `https://mcp.example.com`. No path. |
| `MCP_JWT_SIGNING_KEY` | With OAuth | Encrypts the OAuth store and signs issued tokens. At least 16 characters. `openssl rand -hex 32`. |
| `MCP_OAUTH_STORAGE` | With OAuth | Absolute directory for the encrypted store. Default `/var/lib/arr-mcp/oauth`. |
| `MCP_GITHUB_CLIENT_ID` | GitHub OAuth | OAuth App client id. |
| `MCP_GITHUB_CLIENT_SECRET` | GitHub OAuth | OAuth App client secret. |
| `MCP_GITHUB_ALLOWLIST` | GitHub OAuth | Comma-separated GitHub usernames. Empty refuses to start. |
| `MCP_GOOGLE_CLIENT_ID` | Google OAuth | Web client id. |
| `MCP_GOOGLE_CLIENT_SECRET` | Google OAuth | Web client secret. |
| `MCP_GOOGLE_ALLOWLIST` | Google OAuth | Comma-separated emails. Empty refuses to start. |
| `ARR_HTTP_TIMEOUT` | No | Seconds for each Sonarr/Radarr call. Default `30`. |

Copy `.env.example` to `.env` for local runs. `.env` is gitignored.

## Run locally

Requires Python 3.14. The `arr-mcp` command is a Typer CLI. Install [uv](https://docs.astral.sh/uv/), then:

```bash
uv sync --extra dev
uv run pytest
```

stdio, which is what Claude Desktop should launch:

```bash
export SONARR_URL=http://127.0.0.1:8989
export SONARR_API_KEY=your-sonarr-api-key
export RADARR_URL=http://127.0.0.1:7878
export RADARR_API_KEY=your-radarr-api-key
uv run arr-mcp
```

Streamable HTTP on all interfaces, endpoint at the root path:

```bash
export MCP_AUTH_TOKEN="$(openssl rand -hex 32)"
uv run arr-mcp --transport http --host 0.0.0.0 --port 8000
```

The same HTTP settings via the environment:

```bash
export MCP_TRANSPORT=http
export MCP_HOST=0.0.0.0
export MCP_PORT=8000
export MCP_HTTP_PATH=/
export MCP_AUTH_TOKEN="$(openssl rand -hex 32)"
uv run arr-mcp
```

From the machine running the process the endpoint is `http://127.0.0.1:8000/`. The public URL, once the tunnel is pointed at this port, is `https://mcp.example.com`.

`arr-mcp --help` lists the flags. `arr-mcp --version` prints the version and exits. `--transport` is `stdio` or `http` (default `stdio`) and overrides `MCP_TRANSPORT`. `--host` overrides `MCP_HOST` (default `0.0.0.0`), `--port` overrides `MCP_PORT` (default `8000`), and `--http-path` overrides `MCP_HTTP_PATH` (default `/`). `MCP_AUTH_TOKEN` is environment-only, so the bearer token is not a command-line argument. HTTP mode still exits with status 2 and a clear message when that variable is unset.

The HTTP handler is stateless and answers with JSON, which suits a single tunnel hop. The container healthcheck is a TCP connect to `127.0.0.1` inside the container, which works because the process listens on `0.0.0.0`.

## Cloudflare Tunnel

cloudflared has to be on the same Docker network as `arr-mcp` for `http://arr-mcp:8000` to resolve. If cloudflared is a host service instead, publish `127.0.0.1:8000:8000` and use:

```yaml
ingress:
  - hostname: mcp.example.com
    service: http://127.0.0.1:8000
  - service: http_status:404
```

In the Cloudflare dashboard, add the public hostname `mcp.example.com` on the tunnel you already run (or a CNAME to `<tunnel-id>.cfargotunnel.com` if you manage DNS yourself).

## Sign-in

`build_auth()` is the only place that selects HTTP auth.

- No `MCP_OAUTH_PROVIDER`: `EnvBearerAuth` and `MCP_AUTH_TOKEN`.
- `MCP_OAUTH_PROVIDER=github`: FastMCP `GitHubProvider`, then `allow_github_login` on the `login` claim. Usernames in `MCP_GITHUB_ALLOWLIST`. The static token is checked first.
- `MCP_OAUTH_PROVIDER=google`: FastMCP `GoogleProvider`, then `allow_google_email` on the `email` claim. Addresses in `MCP_GOOGLE_ALLOWLIST`. An unverified email is rejected. The static token is checked first.

An enabled provider with an empty allowlist refuses to start. A person who is not listed is rejected after the upstream login succeeds. Guides: [docs/oauth-github.md](docs/oauth-github.md) and [docs/oauth-google.md](docs/oauth-google.md).

OAuth is what [claude.ai](https://claude.ai) web custom connectors need: they discover the server, register a client, and complete a browser login. FastMCP keeps that registration in an encrypted `FileTreeStore` on a persistent volume, `/var/lib/arr-mcp/oauth`. The public base URL for both providers is `https://mcp.example.com`, and the callback is `https://mcp.example.com/auth/callback`.

Protected-resource metadata lists one authorization server. Each provider owns one `/authorize`, one `/token`, and one `/auth/callback`. Offering GitHub and Google means two processes and two hostnames, not a second button on this server.

## Roadmap

Browser sign-in for one provider per process is in place. A single URL that offers both GitHub and Google would be a custom authorization server, and this project does not ship one.

## Tests

```bash
uv sync --extra dev
uv run ruff check
uv run ruff format --check
uv run pytest
```

CI on `main` and on pull requests runs those checks on Python 3.14 and builds the Docker image without pushing it. Pushes to `main`, and tags named `v*`, publish the image to GHCR. Dependabot opens weekly update PRs for Python (`uv`), GitHub Actions, and the Docker base image. Minor and patch updates are grouped.

The suite mocks Sonarr and Radarr with respx, checks bearer auth and the OAuth allowlist, and starts the server on stdio and on streamable HTTP. The HTTP checks cover the root path, a custom `MCP_HTTP_PATH`, a 401 when the bearer token is missing, and a refusal to start when `MCP_AUTH_TOKEN` is unset or an OAuth allowlist is empty.

## What you fill in

- `SONARR_API_KEY` and `RADARR_API_KEY` from each app's Settings → General → Security. Omit one pair if you only run one app.
- `SONARR_URL` and `RADARR_URL` when you are not using the compose service names. On the host those are `http://127.0.0.1:8989` and `http://127.0.0.1:7878`.
- `MCP_AUTH_TOKEN` for any HTTP or tunnel deployment (`openssl rand -hex 32`).
- For browser sign-in, one of `MCP_OAUTH_PROVIDER=github` or `google`, plus `MCP_PUBLIC_URL`, `MCP_JWT_SIGNING_KEY`, that provider's client id and secret, and a non-empty allowlist. See the docs linked above.
- `MEDIA_NETWORK` so compose joins the network where the `sonarr` and `radarr` containers already live.
- The ingress rule above on the tunnel you already run, plus the hostname `mcp.example.com`.
- Optionally, a Cloudflare Access service token and the `CF-Access-Client-Id` and `CF-Access-Client-Secret` headers on remote clients.
