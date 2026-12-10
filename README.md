# Servarr MCP

A small MCP server for a personal Sonarr and Radarr v3 library. It speaks stdio, so Claude Desktop can launch it, and streamable HTTP, so a remote agent can reach it through the existing Cloudflare Tunnel at [https://mcp.dougie-mo.cc](https://mcp.dougie-mo.cc).

HTTP mode listens on `0.0.0.0` and requires `Authorization: Bearer <MCP_AUTH_TOKEN>` on every request to the MCP endpoint. The path is `/` (`MCP_HTTP_PATH`), so the public URL has no extra path segment. v1 auth is that static bearer token. GitHub and Google sign-in are on the roadmap and are not enabled.

Sonarr and Radarr API keys are sent only as the `X-Api-Key` header. The process does not log the bearer token or the API keys.

Write tools add a series or movie, or queue a search. Everything else is read-only. There are no delete tools, no settings tools, and no indexer tools.

## Tools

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

If only one of Sonarr or Radarr is configured, only that app's tools are registered.

Add defaults: one quality profile is used as-is; otherwise a profile named like `HD-1080p` or `Any`. One root folder is used as-is; otherwise the accessible folder with the most free space. `search_for_missing` and `search_for_movie` default to false, so adding a title does not start a download search unless you ask.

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
| `MCP_AUTH_TOKEN` | HTTP | Bearer token. HTTP mode refuses to start when this is unset. |
| `ARR_HTTP_TIMEOUT` | No | Seconds for each Sonarr/Radarr call. Default `30`. |

Set both the URL and the API key for an app, or neither. A URL with a username, password, or query string is rejected. Copy `.env.example` to `.env` for local runs. `.env` is gitignored.

Generate a token with `openssl rand -hex 32`. Use at least 16 characters; shorter tokens log a warning and still work.

## Run locally

Install [uv](https://docs.astral.sh/uv/), then:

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
uv run servarr-mcp
```

Streamable HTTP on all interfaces, endpoint at the root path:

```bash
export MCP_AUTH_TOKEN="$(openssl rand -hex 32)"
uv run servarr-mcp --transport http --host 0.0.0.0 --port 8000
```

The same HTTP settings via the environment:

```bash
export MCP_TRANSPORT=http
export MCP_HOST=0.0.0.0
export MCP_PORT=8000
export MCP_HTTP_PATH=/
export MCP_AUTH_TOKEN="$(openssl rand -hex 32)"
uv run servarr-mcp
```

From the machine running the process the endpoint is `http://127.0.0.1:8000/`. A request without the bearer token gets HTTP 401. The public URL, once the tunnel is pointed at this port, is `https://mcp.dougie-mo.cc`.

## Claude Desktop

stdio example for `claude_desktop_config.json`. On macOS that file is `~/Library/Application Support/Claude/claude_desktop_config.json`. On Linux it is `~/.config/Claude/claude_desktop_config.json`.

Use localhost URLs when Claude Desktop and the *arr apps are on the same machine. The Docker service names `sonarr` and `radarr` resolve only inside the compose network.

```json
{
  "mcpServers": {
    "servarr": {
      "command": "uv",
      "args": [
        "run",
        "--directory",
        "/ABSOLUTE/PATH/TO/servarr-mcp",
        "servarr-mcp"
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

A remote client that speaks streamable HTTP uses the public URL and the bearer header:

```json
{
  "mcpServers": {
    "servarr": {
      "url": "https://mcp.dougie-mo.cc",
      "headers": {
        "Authorization": "Bearer your-mcp-auth-token"
      }
    }
  }
}
```

## HTTP mode

Start with `--transport http` or `MCP_TRANSPORT=http`, `MCP_HOST=0.0.0.0`, and `MCP_AUTH_TOKEN` set. The server exits with status 2 if the token is missing, before it binds the port.

Clients send:

```http
Authorization: Bearer your-mcp-auth-token
```

Check that an anonymous request is rejected:

```bash
curl -sS -o /dev/null -w '%{http_code}\n' -X POST https://mcp.dougie-mo.cc \
  -H 'Content-Type: application/json' \
  -H 'Accept: application/json, text/event-stream' \
  -d '{}'
```

That returns `401`. A real MCP client completes the streamable HTTP handshake at `https://mcp.dougie-mo.cc` with the same header.

The HTTP handler is stateless and answers with JSON, which suits a single tunnel hop. The container healthcheck is a TCP connect to `127.0.0.1` inside the container, which works because the process listens on `0.0.0.0`.

## Docker Compose

`docker-compose.yml` is an example service to run next to existing `sonarr` and `radarr` containers. It uses those service names:

- `SONARR_URL=http://sonarr:8989`
- `RADARR_URL=http://radarr:7878`

Put the service on the same Docker network as those containers. `MEDIA_NETWORK` defaults to `media`; set it to the network you already have (`docker network ls`, often `<project>_default`).

```bash
export MCP_AUTH_TOKEN="$(openssl rand -hex 32)"
export SONARR_API_KEY=your-sonarr-api-key
export RADARR_API_KEY=your-radarr-api-key
export MEDIA_NETWORK=your_network_name
docker compose up --build -d
```

The published host port is left commented out. Containers on the same network use `http://servarr-mcp:8000`. Uncomment `127.0.0.1:8000:8000` only when cloudflared runs on the host and needs a localhost port. That publish is bound to the host loopback; the server inside the container still listens on `0.0.0.0`.

## Cloudflare Tunnel

Add this ingress rule to the existing tunnel. It forwards the hostname to the container. Leave the path alone so a request for `https://mcp.dougie-mo.cc` arrives as `/`.

```yaml
ingress:
  - hostname: mcp.dougie-mo.cc
    service: http://servarr-mcp:8000
  # keep your other hostnames above the catch-all
  - service: http_status:404
```

cloudflared has to be on the same Docker network as `servarr-mcp` for that service name to resolve. If cloudflared is a host service instead, publish `127.0.0.1:8000:8000` and use:

```yaml
ingress:
  - hostname: mcp.dougie-mo.cc
    service: http://127.0.0.1:8000
  - service: http_status:404
```

In the Cloudflare dashboard, add the public hostname `mcp.dougie-mo.cc` on the tunnel you already run (or a CNAME to `<tunnel-id>.cfargotunnel.com` if you manage DNS yourself).

Clients use:

- URL: `https://mcp.dougie-mo.cc`
- Header: `Authorization: Bearer <MCP_AUTH_TOKEN>`

## Optional Cloudflare Access

You can put a Cloudflare Access application in front of `mcp.dougie-mo.cc`. A service token is the option that works for non-browser MCP clients. Create the token in Zero Trust, then add an Access application for the hostname with a Service Auth policy that includes that token.

The client sends the Access headers in addition to the MCP bearer token. Access checks them at the edge. The server still requires `Authorization: Bearer <MCP_AUTH_TOKEN>`.

```http
Authorization: Bearer your-mcp-auth-token
CF-Access-Client-Id: your-access-client-id
CF-Access-Client-Secret: your-access-client-secret
```

```json
{
  "mcpServers": {
    "servarr": {
      "url": "https://mcp.dougie-mo.cc",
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

## Roadmap

v1 is static bearer-token auth only. `build_auth()` in `servarr_mcp.auth` is the only place that selects the provider, and today it returns `EnvBearerAuth`. OAuth is not wired up.

1. **GitHub OAuth.** Sign-in through FastMCP's `GitHubProvider` (`fastmcp.server.auth.providers.github`), restricted to an allowlist of GitHub usernames. `allow_github_login` already checks the `login` claim and rejects an empty allowlist. Keep `EnvBearerAuth` and `MCP_AUTH_TOKEN` as a fallback for clients that cannot run an OAuth flow.

2. **Google OAuth.** Sign-in through FastMCP's `GoogleProvider` (`fastmcp.server.auth.providers.google`), restricted to an allowlist of Google email addresses. `allow_google_email` checks the `email` claim. The same static token remains the fallback for non-OAuth clients.

OAuth is what [claude.ai](https://claude.ai) web custom connectors need: they discover the server, register a client, and complete a browser login. FastMCP stores that registration and the issued tokens in `client_storage` (a disk store when you do not pass one). The container filesystem is ephemeral, so that store needs a persistent volume, for example `/var/lib/servarr-mcp/oauth`, or the connector has to register again after every restart. The public base URL for both providers is `https://mcp.dougie-mo.cc`.

## Tests

```bash
uv sync --extra dev
uv run pytest
```

The suite mocks Sonarr and Radarr with respx, checks that HTTP mode is bearer-only, and starts the server on stdio and on streamable HTTP. The HTTP checks cover the root path, a custom `MCP_HTTP_PATH`, a 401 when the bearer token is missing, and a refusal to start when `MCP_AUTH_TOKEN` is unset.

## What you fill in

- `SONARR_API_KEY` and `RADARR_API_KEY` from each app's Settings → General → Security. Omit one pair if you only run one app.
- `SONARR_URL` and `RADARR_URL` when you are not using the compose service names. On the host those are `http://127.0.0.1:8989` and `http://127.0.0.1:7878`.
- `MCP_AUTH_TOKEN` for any HTTP or tunnel deployment (`openssl rand -hex 32`).
- `MEDIA_NETWORK` so compose joins the network where the `sonarr` and `radarr` containers already live.
- The ingress rule above on the tunnel you already run, plus the hostname `mcp.dougie-mo.cc`.
- Optionally, a Cloudflare Access service token and the `CF-Access-Client-Id` and `CF-Access-Client-Secret` headers on remote clients.
