"""Static bearer token for HTTP. This stays the non-OAuth fallback later."""

from __future__ import annotations

import hashlib
import hmac

from fastmcp.server.auth import AccessToken, TokenVerifier


class EnvBearerAuth(TokenVerifier):
    """Accept exactly one bearer token, usually MCP_AUTH_TOKEN.

    The raw token is hashed at startup and is not copied onto the access token
    that request handlers see. Comparison is of the digests.
    """

    def __init__(self, token: str) -> None:
        super().__init__()
        if not token:
            raise ValueError("bearer token is empty")
        self._digest = hashlib.sha256(token.encode("utf-8")).digest()

    async def verify_token(self, token: str) -> AccessToken | None:
        try:
            digest = hashlib.sha256(token.encode("utf-8")).digest()
            matches = hmac.compare_digest(digest, self._digest)
        except Exception:
            return None
        if not matches:
            return None
        return AccessToken(
            token="authenticated",
            client_id="owner",
            scopes=[],
            subject="owner",
        )
