"""Saved texts resource: a first comment or a DM the workspace saved once
under a name, to pick again next to the field in the app (the Saved menu).

A pick copies the text, nothing points at the saved text: pass ``text`` as a
channel's ``first_comment`` on posts.create, or as an automation's
``actions.dm.text`` (and ``button`` as ``actions.dm.button``). Uses the
``posts:read`` / ``posts:write`` scopes; reading also needs a role that may
create and schedule posts or use the social inbox (403
``insufficient_permission``).

Errors carry ``invalid_kind``, ``name_required``, ``text_required``,
``text_too_long``, ``invalid_button``, ``duplicate_name``, ``no_fields``,
``kind_cannot_change`` (400), ``not_found`` (404) and ``saved_text_limit``
(409, 200 per kind per workspace)."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, Dict, Mapping, Optional, Union

from .._utils import NOT_GIVEN, NotGiven, drop_none, path_segment

if TYPE_CHECKING:
    from .._client import AsyncOmniSocials, OmniSocials

__all__ = ["SavedTexts", "AsyncSavedTexts"]

# ``"first_comment"`` or ``"dm"``.
SavedTextKind = str
# The link button under a DM: ``{"title": ..., "url": "https://..."}``.
SavedTextButton = Mapping[str, str]


def _update_body(
    name: Optional[str],
    text: Optional[str],
    button: Union[SavedTextButton, None, NotGiven],
) -> Dict[str, Any]:
    body: Dict[str, Any] = drop_none({"name": name, "text": text})
    if not isinstance(button, NotGiven):
        body["button"] = button
    return body


class SavedTexts:
    def __init__(self, client: "OmniSocials") -> None:
        self._client = client

    def list(self, *, kind: Optional[SavedTextKind] = None) -> Any:
        """``GET /saved-texts`` - the workspace's saved texts.

        ``kind`` lists only first comments (``"first_comment"``) or DMs
        (``"dm"``); without it both kinds come back, ordered by kind, then
        name. Each item is ``{"id", "kind", "name", "text", "button",
        "created_at", "updated_at"}`` (``button`` is ``{"title", "url"}`` or
        ``None``).
        """
        return self._client.request("GET", "/saved-texts", query={"kind": kind})

    def get(self, saved_text_id: str) -> Any:
        """``GET /saved-texts/{id}`` - one saved text."""
        return self._client.request("GET", f"/saved-texts/{path_segment(saved_text_id)}")

    def create(
        self,
        *,
        kind: SavedTextKind,
        name: str,
        text: str,
        button: Optional[SavedTextButton] = None,
    ) -> Any:
        """``POST /saved-texts`` - save a text.

        A first comment holds 1 to 2,200 characters, a DM 1 to 1,000 (640 with
        a ``button``); a longer text is refused, never cut. ``button`` is for
        a DM only. The name is unique per kind in the workspace
        (case-insensitive).
        """
        body = drop_none({"kind": kind, "name": name, "text": text, "button": button})
        return self._client.request("POST", "/saved-texts", json=body)

    def update(
        self,
        saved_text_id: str,
        *,
        name: Optional[str] = None,
        text: Optional[str] = None,
        button: Union[SavedTextButton, None, NotGiven] = NOT_GIVEN,
    ) -> Any:
        """``PATCH /saved-texts/{id}`` - change the name, the text or the
        button. A field you leave out keeps its value.

        Pass ``button=None`` explicitly to remove the button; omit it to keep
        the stored one. The kind never changes.
        """
        body = _update_body(name, text, button)
        return self._client.request(
            "PATCH", f"/saved-texts/{path_segment(saved_text_id)}", json=body
        )

    def delete(self, saved_text_id: str) -> None:
        """``DELETE /saved-texts/{id}`` - delete a saved text. Returns
        ``None`` (204)."""
        return self._client.request("DELETE", f"/saved-texts/{path_segment(saved_text_id)}")


class AsyncSavedTexts:
    def __init__(self, client: "AsyncOmniSocials") -> None:
        self._client = client

    async def list(self, *, kind: Optional[SavedTextKind] = None) -> Any:
        """``GET /saved-texts`` - the workspace's saved texts, optionally
        only one ``kind`` (``"first_comment"`` or ``"dm"``)."""
        return await self._client.request("GET", "/saved-texts", query={"kind": kind})

    async def get(self, saved_text_id: str) -> Any:
        """``GET /saved-texts/{id}`` - one saved text."""
        return await self._client.request("GET", f"/saved-texts/{path_segment(saved_text_id)}")

    async def create(
        self,
        *,
        kind: SavedTextKind,
        name: str,
        text: str,
        button: Optional[SavedTextButton] = None,
    ) -> Any:
        """``POST /saved-texts`` - save a text (``button`` is for a DM only)."""
        body = drop_none({"kind": kind, "name": name, "text": text, "button": button})
        return await self._client.request("POST", "/saved-texts", json=body)

    async def update(
        self,
        saved_text_id: str,
        *,
        name: Optional[str] = None,
        text: Optional[str] = None,
        button: Union[SavedTextButton, None, NotGiven] = NOT_GIVEN,
    ) -> Any:
        """``PATCH /saved-texts/{id}`` - change the name, the text or the
        button. Pass ``button=None`` explicitly to remove the button."""
        body = _update_body(name, text, button)
        return await self._client.request(
            "PATCH", f"/saved-texts/{path_segment(saved_text_id)}", json=body
        )

    async def delete(self, saved_text_id: str) -> None:
        """``DELETE /saved-texts/{id}`` - delete a saved text. Returns
        ``None`` (204)."""
        return await self._client.request(
            "DELETE", f"/saved-texts/{path_segment(saved_text_id)}"
        )
