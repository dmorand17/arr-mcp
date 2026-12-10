# Google sign-in

One arr-mcp process runs one identity provider. This page is the Google path. GitHub is [oauth-github.md](oauth-github.md), on its own hostname if you want both. The public hostname in every example is `https://mcp.example.com`. Use that same origin in the Google client, the tunnel, and `MCP_PUBLIC_URL`.

The server still requires `MCP_AUTH_TOKEN`. A client that sends `Authorization: Bearer <MCP_AUTH_TOKEN>` is accepted and never goes through Google. Everyone else must sign in with Google and be on `MCP_GOOGLE_ALLOWLIST`. An empty allowlist refuses to start. A Google account that is not listed is rejected even after Google consent succeeds. An unverified email is rejected.

## What FastMCP is doing

`GoogleProvider` is an OAuth proxy with one upstream. Protected-resource metadata lists one authorization server, so this process cannot also offer GitHub on the same URL. The proxy owns one `/authorize`, one `/token`, and one callback.

The callback URL is:

```text
https://mcp.example.com/auth/callback
```

Tokens and dynamic client registrations live in an encrypted file tree under `MCP_OAUTH_STORAGE` (default `/var/lib/arr-mcp/oauth`). `MCP_JWT_SIGNING_KEY` is the secret for that encryption and for the tokens this server issues. Keep it stable across restarts.

The scopes this server requests are only:

- `openid`
- `https://www.googleapis.com/auth/userinfo.email`
- `https://www.googleapis.com/auth/userinfo.profile`

Do not add Gmail, Drive, or any other Google scope. The allowlist reads the `email` claim.

## 1. Google Cloud project

1. Open [Google Cloud Console](https://console.cloud.google.com/) and create a project, or pick an existing one.
2. APIs & Services → OAuth consent screen.
3. User type: **External**. Create the app. Name it `arr-mcp`.
4. Support email and developer contact email are required by Google. Use addresses you control.
5. Add the three scopes above. The consent screen shows them as openid, email, and profile. Leave every other scope off.
6. Publishing status starts as **Testing**. Add every person who should sign in as a test user, including yourself. In Testing, only those users can complete consent, and Google refresh tokens expire after about 7 days, so those people sign in again when that happens. **In production** removes the test-user cap and the 7-day refresh expiry. Google may ask you to verify the app before accounts outside your test list can consent. This server's allowlist still applies in both modes.

## 2. OAuth client

1. APIs & Services → Credentials → Create credentials → OAuth client ID.
2. Application type: **Web application**.
3. Name: `arr-mcp`.
4. Authorized redirect URI: `https://mcp.example.com/auth/callback`.
5. Create the client and copy the client ID and client secret.

There is no second callback. A GitHub hostname would be a different deployment with its own client.

## 3. Environment

```bash
export MCP_AUTH_TOKEN="$(openssl rand -hex 32)"
export MCP_JWT_SIGNING_KEY="$(openssl rand -hex 32)"
export MCP_OAUTH_PROVIDER=google
export MCP_PUBLIC_URL=https://mcp.example.com
export MCP_GOOGLE_CLIENT_ID=your-client-id.apps.googleusercontent.com
export MCP_GOOGLE_CLIENT_SECRET=your-google-client-secret
export MCP_GOOGLE_ALLOWLIST=you@example.com,friend@example.com
export MCP_OAUTH_STORAGE=/var/lib/arr-mcp/oauth
```

Addresses are matched case-insensitively. HTTP mode exits with status 2 when the token is missing, and when the provider is set but the allowlist, client id, client secret, public URL, or signing key is missing.

Compose mounts a volume at the storage path so a container restart does not drop client registrations. The directory is created in the image as uid 10001. Write tools log the Google email (or `owner` for the static token) and do not log the token or the client secret.

## 4. A friend in claude.ai

1. Put their Google email on `MCP_GOOGLE_ALLOWLIST`. If the consent screen is still in Testing, also add that account as a Google test user.
2. In claude.ai, open Settings → Connectors → Add custom connector.
3. Name it `arr-mcp`. Remote URL: `https://mcp.example.com`.
4. They finish Google consent in the browser. Google redirects to `https://mcp.example.com/auth/callback`.
5. Clients that cannot open a browser keep using `Authorization: Bearer <MCP_AUTH_TOKEN>`.

stdio does not use this flow. The local process is the trust boundary.
