# GitHub sign-in

One arr-mcp process runs one identity provider. This page is the GitHub path. Google is [oauth-google.md](oauth-google.md), on its own hostname if you want both. The public hostname in every example is `https://mcp.example.com`. Replace it with yours in the GitHub app, the tunnel, and `MCP_PUBLIC_URL`. Use the same origin in all three.

The server still requires `MCP_AUTH_TOKEN`. A client that sends `Authorization: Bearer <MCP_AUTH_TOKEN>` is accepted and never goes through GitHub. Everyone else must sign in with GitHub and be on `MCP_GITHUB_ALLOWLIST`. An empty allowlist refuses to start. A successful GitHub login for a username that is not listed is rejected.

## What FastMCP is doing

`GitHubProvider` is an OAuth proxy. Your GitHub OAuth app is the upstream. The MCP client talks to arr-mcp, which is the authorization server the client discovers. Protected-resource metadata lists that one issuer. The proxy owns one `/authorize`, one `/token`, and one callback.

The callback URL is:

```text
https://mcp.example.com/auth/callback
```

FastMCP stores client registrations and tokens in an encrypted file tree under `MCP_OAUTH_STORAGE` (default `/var/lib/arr-mcp/oauth`). `MCP_JWT_SIGNING_KEY` derives that encryption key and signs the tokens this server issues. Keep the key stable. Changing it invalidates stored registrations, and clients have to sign in again.

## 1. Create a GitHub OAuth App

This is an OAuth App, not a GitHub App.

1. Open GitHub → Settings → Developer settings → OAuth Apps → New OAuth App.
2. Application name: `arr-mcp`.
3. Homepage URL: `https://mcp.example.com`.
4. Authorization callback URL: `https://mcp.example.com/auth/callback`.
5. Register the application, then generate a client secret.

The default GitHub scope this server requests is `user`, which is enough to read the `login` claim. Do not add extra scopes.

GitHub usernames are matched case-insensitively. `Your-Server` and `your-server` are the same entry.

## 2. Environment

```bash
export MCP_AUTH_TOKEN="$(openssl rand -hex 32)"
export MCP_JWT_SIGNING_KEY="$(openssl rand -hex 32)"
export MCP_OAUTH_PROVIDER=github
export MCP_PUBLIC_URL=https://mcp.example.com
export MCP_GITHUB_CLIENT_ID=your-github-oauth-client-id
export MCP_GITHUB_CLIENT_SECRET=your-github-oauth-client-secret
export MCP_GITHUB_ALLOWLIST=your-github-username,a-friend
export MCP_OAUTH_STORAGE=/var/lib/arr-mcp/oauth
```

`MCP_GITHUB_ALLOWLIST` is comma-separated. Whitespace around names is ignored. HTTP mode still exits with status 2 when `MCP_AUTH_TOKEN` is unset, and it also exits when the provider is set and the allowlist, client id, client secret, public URL, or signing key is missing. `docker-compose.yml` reads these names from `.env`. An empty `MCP_OAUTH_PROVIDER` leaves OAuth off.

Compose mounts a volume at the storage path. The image creates that directory owned by uid 10001, so a new named volume is writable by the process. Write tools log the GitHub login (or `owner` for the static token). They do not log the token or the client secret.

## 3. A friend in claude.ai

1. Their GitHub username is on `MCP_GITHUB_ALLOWLIST` before they try. A login that GitHub accepts is still rejected here when the name is absent.
2. In claude.ai, open Settings → Connectors → Add custom connector.
3. Name it `arr-mcp`. Remote URL: `https://mcp.example.com`.
4. They complete the GitHub sign-in in the browser. The redirect returns to `https://mcp.example.com/auth/callback`.
5. Scripts and clients that cannot open a browser keep using `Authorization: Bearer <MCP_AUTH_TOKEN>`.

stdio (Claude Desktop launching the process) does not use this flow. The local process is the trust boundary.
