"""Refresh-token cookie settings. JavaScript cannot read the cookie."""

from __future__ import annotations

from dataclasses import dataclass

REFRESH_COOKIE = "ql_refresh"
REFRESH_PATH = "/auth/refresh"


@dataclass(frozen=True)
class CookieSettings:
    """How the refresh cookie is protected.

    Attributes:
        secure: Send only over HTTPS. Set False only for local plain-HTTP development.
    """

    secure: bool = True
