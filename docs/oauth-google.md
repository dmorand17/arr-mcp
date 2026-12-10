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

## 1. Google Auth Platform

Consent setup is in [Google Auth Platform](https://console.cloud.google.com/auth/overview), in the Cloud project that should own the app.

1. Google Auth Platform → Get started. App name `arr-mcp`. Set the user support email. Set Audience to **External**. Set the contact email, agree to the policy, and create. Do not choose Personal mode: only the creator's account can sign in, and you cannot switch out of it later.
2. Data Access → Add or remove scopes. Add only `openid`, `https://www.googleapis.com/auth/userinfo.email`, and `https://www.googleapis.com/auth/userinfo.profile`.
3. Audience. Publishing status starts as **Testing**. Add test users, including yourself and friends. In Testing, refresh tokens expire after about 7 days. Publish app moves the app to **In production**, which removes that limit. Google may require verification for accounts outside the test list. This server's allowlist still applies either way.

## 2. OAuth client

1. Clients → Create client → Web application. Name it `arr-mcp`. Authorized redirect URI: `https://mcp.example.com/auth/callback`.
2. Copy the client secret from the creation dialog right away. Google shows the full secret only once. If it is lost, add a new secret on the client.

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

Addresses are matched case-insensitively. HTTP mode exits with status 2 when the token is missing, and when the provider is set but the allowlist, client id, client secret, public URL, or signing key is missing. `docker-compose.yml` reads these names from `.env`. An empty `MCP_OAUTH_PROVIDER` leaves OAuth off.

Compose mounts a volume at the storage path so a container restart does not drop client registrations. The directory is created in the image as uid 10001. Write tools log the Google email (or `owner` for the static token) and do not log the token or the client secret.

## 4. A friend in claude.ai

1. Put their Google email on `MCP_GOOGLE_ALLOWLIST`. While the app is in Testing, add that account under Audience → Test users.
2. In claude.ai, open Settings → Connectors → Add custom connector.
3. Name it `arr-mcp`. Remote URL: `https://mcp.example.com`.
4. They finish Google consent in the browser. Google redirects to `https://mcp.example.com/auth/callback`.
5. Clients that cannot open a browser keep using `Authorization: Bearer <MCP_AUTH_TOKEN>`.

stdio does not use this flow. The local process is the trust boundary.
