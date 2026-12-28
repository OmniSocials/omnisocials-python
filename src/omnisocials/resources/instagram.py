"""Instagram resource: look up an account by its exact username."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from .._client import AsyncOmniSocials, OmniSocials

__all__ = ["Instagram", "AsyncInstagram"]


class Instagram:
    def __init__(self, client: "OmniSocials") -> None:
        self._client = client

    def lookup(self, username: str) -> Any:
        """``GET /instagram/lookup?username=`` - check one exact Instagram
        username (with or without ``@``) before you tag it in
        ``user_tags``. ``data["found"]`` is ``True`` with the
        ``account`` (id, username, name, profile_picture_url) for a public
        business or creator account. ``False`` does not prove that the
        username is free: Instagram gives the same answer for a personal,
        private or age-restricted account. A lookup that could not run raises
        an ``APIError`` (409 for a missing connection, 429 for a limit, 502
        when Instagram did not answer). 100 lookups an hour per workspace."""
        return self._client.request(
            "GET", "/instagram/lookup", query={"username": username}
        )


class AsyncInstagram:
    def __init__(self, client: "AsyncOmniSocials") -> None:
        self._client = client

    async def lookup(self, username: str) -> Any:
        """``GET /instagram/lookup?username=`` - check one exact Instagram
        username (with or without ``@``) before you tag it in
        ``user_tags``. ``data["found"]`` is ``True`` with the
        ``account`` (id, username, name, profile_picture_url) for a public
        business or creator account. ``False`` does not prove that the
        username is free: Instagram gives the same answer for a personal,
        private or age-restricted account. A lookup that could not run raises
        an ``APIError`` (409 for a missing connection, 429 for a limit, 502
        when Instagram did not answer). 100 lookups an hour per workspace."""
        return await self._client.request(
            "GET", "/instagram/lookup", query={"username": username}
        )
