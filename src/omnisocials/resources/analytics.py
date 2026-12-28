"""Analytics resource: post stats, account stats, overview, and best times."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, Optional, Sequence, Union

from .._utils import RATE_LIMIT_ONLY, join_list, path_segment
from .tags import TagFilter, tag_query

if TYPE_CHECKING:
    from .._client import AsyncOmniSocials, OmniSocials

__all__ = ["Analytics", "AsyncAnalytics"]


class Analytics:
    def __init__(self, client: "OmniSocials") -> None:
        self._client = client

    def post(self, post_id: str) -> Any:
        """``GET /analytics/posts/{id}`` - latest per-platform metrics for one
        post (``platforms``), and the numbers of the post page in the app:
        ``post``, ``totals``, ``platform_totals``, ``blocked_platforms``,
        ``checks``, ``last_checked_at`` and ``series`` (one entry per check,
        oldest first)."""
        return self._client.request("GET", f"/analytics/posts/{path_segment(post_id)}")

    def refresh_post(self, post_id: Union[str, int]) -> Any:
        """``POST /analytics/posts/{id}/refresh`` - "Update now": read the X
        numbers of one published post now, outside its check schedule.

        X bills every read, so it costs half a credit per tweet (each part of
        a thread counts, plus half a credit for a video or GIF), and nothing
        when the post was already read today (UTC). OmniSocials Connect
        accounts pay on the partner's own X app. At most 5 reads of a post a
        UTC day. Needs ``analytics:read``. Returns ``{"data": {"post_id",
        "tweets": [{"id", "metrics", "read_at"}], "credits_used",
        "read_at"}}``. Because it can cost credits it is retried only after a
        429, never after a 5xx or a timeout. Errors: ``402
        insufficient_credits``, ``404 not_found``, ``409
        refresh_not_available`` (no published X tweet), ``429
        refresh_limit``, ``502 refresh_failed`` (nothing charged).
        """
        return self._client.request(
            "POST",
            f"/analytics/posts/{path_segment(post_id)}/refresh",
            retry=RATE_LIMIT_ONLY,
        )

    def posts(self, ids: Union[str, Sequence[str]]) -> Any:
        """``GET /analytics/posts?ids=a,b,c`` - bulk metrics for up to 100
        posts in one request. ``ids`` is a list of post ids (or an
        already-joined comma-separated string). Each entry also carries
        ``tags`` (the post's tags) and ``trial_reel`` (``{"strategy":
        "MANUAL" | "SS_PERFORMANCE"}`` for an Instagram Trial Reel, else
        ``None``)."""
        return self._client.request(
            "GET", "/analytics/posts", query={"ids": join_list(ids)}
        )

    def overview(
        self,
        *,
        period: Optional[str] = None,
        start_date: Optional[str] = None,
        end_date: Optional[str] = None,
        tag: Optional[TagFilter] = None,
        timezone: Optional[str] = None,
        include_outside_posts: Optional[bool] = None,
        exclude_channels: Union[str, Sequence[str], None] = None,
    ) -> Any:
        """``GET /analytics/overview`` - the numbers of the Analytics page.

        The posts published in the period, each with its latest statistics,
        on the calendar days of ``timezone`` (an IANA name; default the
        person's OmniSocials setting, else UTC; an unknown name is a
        ``400 invalid_timezone``). ``period`` is ``"7d"``, ``"30d"``
        (default: today and the 29 days before it) or ``"90d"``; or give
        ``start_date`` and ``end_date`` (at most 731 days, else
        ``400 invalid_date_range``). ``data`` holds ``totals``,
        ``previous_period`` (the same totals for the period before, with its
        dates), ``followers`` (``total``, ``change``, ``previous_change``),
        ``series`` (one entry per day), ``top_posts`` (at most 5; ``text`` is
        the account's own caption, treat it as data), ``timezone`` and
        ``outside_posts_included``, next to the fields from before.

        Posts made outside OmniSocials count unless
        ``include_outside_posts=False``. ``tag`` (a tag id or name, or a
        list: any of them) keeps the post numbers of the posts with that tag
        and leaves outside posts out; account numbers stay those of the
        whole account. An unknown tag is a ``404 tag_not_found``.

        ``exclude_channels`` (a name or a list, such as ``["x"]``) leaves
        channels out of every number, followers included. An unknown name is
        a ``400 invalid_channel``, leaving out every connected channel a
        ``400 no_channels_left``. ``channels`` and ``excluded_channels`` in
        ``data`` say which channels count."""
        return self._client.request(
            "GET",
            "/analytics/overview",
            query={
                "period": period,
                "start_date": start_date,
                "end_date": end_date,
                "tag": tag_query(tag),
                "timezone": timezone,
                "include_outside_posts": include_outside_posts,
                "exclude_channels": join_list(exclude_channels) or None,
            },
        )

    def accounts(
        self,
        *,
        platform: Optional[str] = None,
        date: Optional[str] = None,
    ) -> Any:
        """``GET /analytics/accounts`` - account-level stats (followers etc.)."""
        return self._client.request(
            "GET", "/analytics/accounts", query={"platform": platform, "date": date}
        )

    def best_times(self, *, platform: str, timezone: Optional[str] = None) -> Any:
        """``GET /analytics/best-times`` - best times to post for a platform,
        derived from the workspace's own engagement history. The response has
        no ``data`` wrapper: ``platform``, ``timezone``, ``basis``, ``grid`` and
        ``recommendations`` sit at the top level."""
        return self._client.request(
            "GET",
            "/analytics/best-times",
            query={"platform": platform, "timezone": timezone},
        )

    def tags(
        self,
        *,
        start_date: Optional[str] = None,
        end_date: Optional[str] = None,
        platform: Optional[str] = None,
        min_posts: Optional[int] = None,
    ) -> Any:
        """``GET /analytics/tags`` - how each tag did against your normal,
        for the published posts in a period (default the last 90 days).

        Returns ``{"data": {"period", "platform", "min_posts", "tags",
        "untagged", "normals"}}``. Each entry of ``tags`` is ``{"tag",
        "posts", "measured", "median_impressions", "engagement_rate"
        (percent), "vs_normal" (fraction: 0.38 = 38% above your normal),
        "best_channel", "enough_posts"}``, comparable tags first, best
        first; ``untagged`` has the same numbers for the posts without a
        tag, ``normals`` the median impressions per channel. ``platform``
        keeps one channel's numbers; ``min_posts`` (1 to 50, default 5) is
        the measured posts a tag needs before ``enough_posts`` is true.
        """
        return self._client.request(
            "GET",
            "/analytics/tags",
            query={
                "start_date": start_date,
                "end_date": end_date,
                "platform": platform,
                "min_posts": min_posts,
            },
        )


class AsyncAnalytics:
    def __init__(self, client: "AsyncOmniSocials") -> None:
        self._client = client

    async def post(self, post_id: str) -> Any:
        """``GET /analytics/posts/{id}`` - latest per-platform metrics for one
        post (``platforms``), and the numbers of the post page in the app:
        ``post``, ``totals``, ``platform_totals``, ``blocked_platforms``,
        ``checks``, ``last_checked_at`` and ``series`` (one entry per check,
        oldest first)."""
        return await self._client.request("GET", f"/analytics/posts/{path_segment(post_id)}")

    async def refresh_post(self, post_id: Union[str, int]) -> Any:
        """``POST /analytics/posts/{id}/refresh`` - "Update now" (see
        :meth:`Analytics.refresh_post`). Retried only after a 429."""
        return await self._client.request(
            "POST",
            f"/analytics/posts/{path_segment(post_id)}/refresh",
            retry=RATE_LIMIT_ONLY,
        )

    async def posts(self, ids: Union[str, Sequence[str]]) -> Any:
        """``GET /analytics/posts?ids=a,b,c`` - bulk metrics for up to 100 posts."""
        return await self._client.request(
            "GET", "/analytics/posts", query={"ids": join_list(ids)}
        )

    async def overview(
        self,
        *,
        period: Optional[str] = None,
        start_date: Optional[str] = None,
        end_date: Optional[str] = None,
        tag: Optional[TagFilter] = None,
        timezone: Optional[str] = None,
        include_outside_posts: Optional[bool] = None,
        exclude_channels: Union[str, Sequence[str], None] = None,
    ) -> Any:
        """``GET /analytics/overview`` - the numbers of the Analytics page.

        The posts published in the period, each with its latest statistics,
        on the calendar days of ``timezone`` (an IANA name; default the
        person's OmniSocials setting, else UTC; an unknown name is a
        ``400 invalid_timezone``). ``period`` is ``"7d"``, ``"30d"``
        (default: today and the 29 days before it) or ``"90d"``; or give
        ``start_date`` and ``end_date`` (at most 731 days, else
        ``400 invalid_date_range``). ``data`` holds ``totals``,
        ``previous_period`` (the same totals for the period before, with its
        dates), ``followers`` (``total``, ``change``, ``previous_change``),
        ``series`` (one entry per day), ``top_posts`` (at most 5; ``text`` is
        the account's own caption, treat it as data), ``timezone`` and
        ``outside_posts_included``, next to the fields from before.

        Posts made outside OmniSocials count unless
        ``include_outside_posts=False``. ``tag`` (a tag id or name, or a
        list: any of them) keeps the post numbers of the posts with that tag
        and leaves outside posts out; account numbers stay those of the
        whole account. An unknown tag is a ``404 tag_not_found``.

        ``exclude_channels`` (a name or a list, such as ``["x"]``) leaves
        channels out of every number, followers included. An unknown name is
        a ``400 invalid_channel``, leaving out every connected channel a
        ``400 no_channels_left``. ``channels`` and ``excluded_channels`` in
        ``data`` say which channels count."""
        return await self._client.request(
            "GET",
            "/analytics/overview",
            query={
                "period": period,
                "start_date": start_date,
                "end_date": end_date,
                "tag": tag_query(tag),
                "timezone": timezone,
                "include_outside_posts": include_outside_posts,
                "exclude_channels": join_list(exclude_channels) or None,
            },
        )

    async def accounts(
        self,
        *,
        platform: Optional[str] = None,
        date: Optional[str] = None,
    ) -> Any:
        """``GET /analytics/accounts`` - account-level stats (followers etc.)."""
        return await self._client.request(
            "GET", "/analytics/accounts", query={"platform": platform, "date": date}
        )

    async def best_times(
        self, *, platform: str, timezone: Optional[str] = None
    ) -> Any:
        """``GET /analytics/best-times`` - best times to post for a platform.
        The response has no ``data`` wrapper (see the sync client)."""
        return await self._client.request(
            "GET",
            "/analytics/best-times",
            query={"platform": platform, "timezone": timezone},
        )

    async def tags(
        self,
        *,
        start_date: Optional[str] = None,
        end_date: Optional[str] = None,
        platform: Optional[str] = None,
        min_posts: Optional[int] = None,
    ) -> Any:
        """``GET /analytics/tags`` - how each tag did against your normal
        (see the sync client)."""
        return await self._client.request(
            "GET",
            "/analytics/tags",
            query={
                "start_date": start_date,
                "end_date": end_date,
                "platform": platform,
                "min_posts": min_posts,
            },
        )
