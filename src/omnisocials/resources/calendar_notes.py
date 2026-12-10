"""Calendar notes resource: notes on calendar days, and manual posts.

A manual post (``kind="manual_post"``) is a placeholder for a post the team
makes by hand in the network's own app (a format or a network OmniSocials
does not publish, for example a Story with a poll or a WhatsApp status).
OmniSocials never publishes it; with a time, its maker gets a notice in the
app's bell at that time, and someone marks it as posted with
``update(note_id, posted=True)``. Reads need ``posts:read``, writes
``posts:write``.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, Dict, Optional, Sequence, Union

from .._utils import NOT_GIVEN, NotGiven, drop_none, path_segment

if TYPE_CHECKING:
    from .._client import AsyncOmniSocials, OmniSocials

__all__ = ["CalendarNotes", "AsyncCalendarNotes"]

# ``None`` sends an explicit ``null`` (clears the field); NOT_GIVEN leaves it out.
Clearable = Union[str, None, NotGiven]


def _list_query(
    start_date: Optional[str],
    end_date: Optional[str],
    kind: Optional[str],
    state: Optional[str],
    timezone: Optional[str],
) -> Dict[str, Any]:
    return drop_none(
        {
            "start_date": start_date,
            "end_date": end_date,
            "kind": kind,
            "state": state,
            "timezone": timezone,
        }
    )


def _create_body(
    *,
    title: str,
    date: str,
    kind: Optional[str],
    time: Optional[str],
    timezone: Optional[str],
    channels: Optional[Sequence[str]],
    format: Optional[str],
    description: Optional[str],
    remind: Optional[bool],
    color: Optional[str],
) -> Dict[str, Any]:
    return drop_none(
        {
            "kind": kind,
            "title": title,
            "date": date,
            "time": time,
            "timezone": timezone,
            "channels": list(channels) if channels is not None else None,
            "format": format,
            "description": description,
            "remind": remind,
            "color": color,
        }
    )


def _update_body(
    *,
    title: Optional[str],
    description: Clearable,
    date: Optional[str],
    time: Clearable,
    timezone: Optional[str],
    channels: Optional[Sequence[str]],
    format: Clearable,
    remind: Optional[bool],
    color: Clearable,
    posted: Optional[bool],
    posted_url: Clearable,
) -> Dict[str, Any]:
    body = drop_none(
        {
            "title": title,
            "date": date,
            "timezone": timezone,
            "channels": list(channels) if channels is not None else None,
            "remind": remind,
            "posted": posted,
        }
    )
    for key, value in (
        ("description", description),
        ("time", time),
        ("format", format),
        ("color", color),
        ("posted_url", posted_url),
    ):
        if not isinstance(value, NotGiven):
            body[key] = value
    return body


class CalendarNotes:
    def __init__(self, client: "OmniSocials") -> None:
        self._client = client

    def list(
        self,
        *,
        start_date: Optional[str] = None,
        end_date: Optional[str] = None,
        kind: Optional[str] = None,
        state: Optional[str] = None,
        timezone: Optional[str] = None,
    ) -> Any:
        """``GET /calendar/notes`` - the notes and manual posts by day.

        From ``start_date`` to ``end_date`` (YYYY-MM-DD; default today and
        the next 30 days, at most 366 days) in ``timezone`` (IANA name;
        default the person's OmniSocials setting, else UTC). ``kind`` is
        ``"note"`` or ``"manual_post"``; ``state`` (``"planned"``, ``"due"``,
        ``"posted"``) lists manual posts only, and ``"due"`` lists what still
        waits to be posted. Returns ``{data, start_date, end_date, timezone}``.
        """
        return self._client.request(
            "GET",
            "/calendar/notes",
            query=_list_query(start_date, end_date, kind, state, timezone),
        )

    def get(self, note_id: str, *, timezone: Optional[str] = None) -> Any:
        """``GET /calendar/notes/{id}`` - one note or manual post of the
        key's workspace (another workspace's id answers 404). ``timezone``
        sets the zone of ``time`` and ``state``."""
        return self._client.request(
            "GET",
            f"/calendar/notes/{path_segment(note_id)}",
            query=drop_none({"timezone": timezone}),
        )

    def create(
        self,
        *,
        title: str,
        date: str,
        kind: Optional[str] = None,
        time: Optional[str] = None,
        timezone: Optional[str] = None,
        channels: Optional[Sequence[str]] = None,
        format: Optional[str] = None,
        description: Optional[str] = None,
        remind: Optional[bool] = None,
        color: Optional[str] = None,
    ) -> Any:
        """``POST /calendar/notes`` - add a note, or a manual post.

        ``kind`` defaults to ``"note"``. A manual post needs 1 to 6
        ``channels`` (networks OmniSocials publishes to, plus ``whatsapp``,
        ``snapchat``, ``reddit``, ``tumblr``, ``wordpress``, ``slack``,
        ``whop`` and ``other``) and takes ``time`` (HH:MM, 24 hours, in
        ``timezone``) and ``format``. With a time its maker gets a notice in
        the app's bell (``remind=False`` turns it off). ``color`` (#RRGGBB)
        is for notes. Returns ``{data, timezone}`` (201).
        """
        body = _create_body(
            title=title,
            date=date,
            kind=kind,
            time=time,
            timezone=timezone,
            channels=channels,
            format=format,
            description=description,
            remind=remind,
            color=color,
        )
        return self._client.request("POST", "/calendar/notes", json=body)

    def update(
        self,
        note_id: str,
        *,
        title: Optional[str] = None,
        description: Clearable = NOT_GIVEN,
        date: Optional[str] = None,
        time: Clearable = NOT_GIVEN,
        timezone: Optional[str] = None,
        channels: Optional[Sequence[str]] = None,
        format: Clearable = NOT_GIVEN,
        remind: Optional[bool] = None,
        color: Clearable = NOT_GIVEN,
        posted: Optional[bool] = None,
        posted_url: Clearable = NOT_GIVEN,
    ) -> Any:
        """``PATCH /calendar/notes/{id}`` - change, move or mark as posted.

        ``date`` moves it (a manual post keeps its time of day in
        ``timezone``); ``channels`` replaces the full list. ``posted=True``
        marks a manual post as posted now (a second ``True`` changes
        nothing), ``posted=False`` undoes it; ``posted_url`` is the https
        link to the live post. An explicit ``None`` on ``description``,
        ``time`` (the day only), ``format`` or ``posted_url`` sends ``null``
        and clears it, and ``color=None`` puts the default colour back;
        leaving them out keeps them. ``timezone`` reads ``time`` and a move:
        send it with ``time`` or ``date`` (alone it answers ``400
        no_fields``). ``kind`` cannot change (``400 invalid_kind``). A
        plain note only its maker changes (``403 forbidden``); a manual post
        is the team's. Returns ``{data, timezone}``.
        """
        body = _update_body(
            title=title,
            description=description,
            date=date,
            time=time,
            timezone=timezone,
            channels=channels,
            format=format,
            remind=remind,
            color=color,
            posted=posted,
            posted_url=posted_url,
        )
        return self._client.request(
            "PATCH", f"/calendar/notes/{path_segment(note_id)}", json=body
        )

    def delete(self, note_id: str) -> Any:
        """``DELETE /calendar/notes/{id}`` - delete a note or manual post (a
        queued bell does not ring). Returns ``{data: {id, deleted: True}}``."""
        return self._client.request("DELETE", f"/calendar/notes/{path_segment(note_id)}")


class AsyncCalendarNotes:
    def __init__(self, client: "AsyncOmniSocials") -> None:
        self._client = client

    async def list(
        self,
        *,
        start_date: Optional[str] = None,
        end_date: Optional[str] = None,
        kind: Optional[str] = None,
        state: Optional[str] = None,
        timezone: Optional[str] = None,
    ) -> Any:
        """``GET /calendar/notes`` - the notes and manual posts by day (see
        :meth:`CalendarNotes.list`)."""
        return await self._client.request(
            "GET",
            "/calendar/notes",
            query=_list_query(start_date, end_date, kind, state, timezone),
        )

    async def get(self, note_id: str, *, timezone: Optional[str] = None) -> Any:
        """``GET /calendar/notes/{id}`` - one note or manual post."""
        return await self._client.request(
            "GET",
            f"/calendar/notes/{path_segment(note_id)}",
            query=drop_none({"timezone": timezone}),
        )

    async def create(
        self,
        *,
        title: str,
        date: str,
        kind: Optional[str] = None,
        time: Optional[str] = None,
        timezone: Optional[str] = None,
        channels: Optional[Sequence[str]] = None,
        format: Optional[str] = None,
        description: Optional[str] = None,
        remind: Optional[bool] = None,
        color: Optional[str] = None,
    ) -> Any:
        """``POST /calendar/notes`` - add a note, or a manual post (see
        :meth:`CalendarNotes.create`)."""
        body = _create_body(
            title=title,
            date=date,
            kind=kind,
            time=time,
            timezone=timezone,
            channels=channels,
            format=format,
            description=description,
            remind=remind,
            color=color,
        )
        return await self._client.request("POST", "/calendar/notes", json=body)

    async def update(
        self,
        note_id: str,
        *,
        title: Optional[str] = None,
        description: Clearable = NOT_GIVEN,
        date: Optional[str] = None,
        time: Clearable = NOT_GIVEN,
        timezone: Optional[str] = None,
        channels: Optional[Sequence[str]] = None,
        format: Clearable = NOT_GIVEN,
        remind: Optional[bool] = None,
        color: Clearable = NOT_GIVEN,
        posted: Optional[bool] = None,
        posted_url: Clearable = NOT_GIVEN,
    ) -> Any:
        """``PATCH /calendar/notes/{id}`` - change, move or mark as posted
        (see :meth:`CalendarNotes.update`; an explicit ``None`` sends
        ``null``)."""
        body = _update_body(
            title=title,
            description=description,
            date=date,
            time=time,
            timezone=timezone,
            channels=channels,
            format=format,
            remind=remind,
            color=color,
            posted=posted,
            posted_url=posted_url,
        )
        return await self._client.request(
            "PATCH", f"/calendar/notes/{path_segment(note_id)}", json=body
        )

    async def delete(self, note_id: str) -> Any:
        """``DELETE /calendar/notes/{id}`` - delete a note or manual post.
        Returns ``{data: {id, deleted: True}}``."""
        return await self._client.request(
            "DELETE", f"/calendar/notes/{path_segment(note_id)}"
        )
