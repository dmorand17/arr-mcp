"""Identity checks for a later OAuth allowlist.

v1 does not call these. GitHubProvider puts the login on the access-token
claims, and GoogleProvider puts the email there. When those providers are
added, verify_token should accept a token only when the matching check passes.
An empty allowlist rejects everyone.
"""

from __future__ import annotations


def _allowed(value: object, allowed: set[str]) -> bool:
    if not isinstance(value, str) or not value.strip() or not allowed:
        return False
    needle = value.strip().casefold()
    return needle in {item.strip().casefold() for item in allowed if item.strip()}


def allow_github_login(claims: dict[str, object] | None, allowed_logins: set[str]) -> bool:
    """True when the GitHub login claim is on the username allowlist."""
    return _allowed((claims or {}).get("login"), allowed_logins)


def allow_google_email(claims: dict[str, object] | None, allowed_emails: set[str]) -> bool:
    """True when the Google email claim is on the email allowlist."""
    return _allowed((claims or {}).get("email"), allowed_emails)
