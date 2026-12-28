"""Offline smoke test for the omnisocials SDK.

Run from sdk/python/:  python3 scripts/smoke.py

Verifies (without any network access):
- the package imports and both clients construct
- every resource exposes every expected method (sync and async)
- verify_webhook_signature round-trips against a signature built exactly
  like backend/services/webhooks/webhookDispatcher.js
- tampered bodies and stale timestamps are rejected
- a missing API key raises AuthenticationError at construction time
- tags calls (and the tag fields on posts and analytics) send the right
  method, path, query and body, and posts.update sends the link card fields
  (None as null) (through httpx.MockTransport, sync and async)
- limits and feature request calls send the right method, path, query and
  body, return the outcome, and a 409 not_requestable keeps the limit in the
  error body (through httpx.MockTransport, sync and async)
- posts.approve / posts.reject send step_order only when given, reject
  keeps comment, and a 409 step_changed keeps current_step_order (through
  httpx.MockTransport, sync and async)
- the X-OmniSocials-Signature-Previous value verifies with the old secret
- ads calls send the right method, path and body, and a call that can start
  ad spend is sent once after a 502 or a lost connection while a read is
  retried (through httpx.MockTransport, sync and async)
- ads.creatives calls send the right method, path, query and body, and
  creatives.make (it spends credits) is sent once after a 502 or a lost
  connection and retried after a 429 (through httpx.MockTransport, sync and
  async)
- accounts.update sends only the x_statistics keys given (None is sent as
  null), analytics.refresh_post POSTs the refresh and is retried only after
  a 429, never after a 502 or a lost connection, and credits.get GETs
  /credits (through httpx.MockTransport, sync and async)
- every id goes into the request path as one percent-encoded segment, so an
  id with "/", "?", "#" or ".." cannot reach another endpoint, and an id of
  "", "." or ".." is refused before anything is sent (through
  httpx.MockTransport, sync and async)
- inbox.reply sends mention_author only when given and returns mention
  (through httpx.MockTransport, sync and async)
- saved_texts calls send the right method, path, query and body, button=None
  is sent as null on update and left out when not given, delete returns
  None on a 204, and the answers come back parsed (through
  httpx.MockTransport, sync and async)
- calendar_notes calls send the right method, path, query and body, an
  encoded id, time=None as null, posted=True and posted=False, and delete
  returns the body (through httpx.MockTransport, sync and async)
- posts.create, create_and_publish and publish send one Idempotency-Key on
  every attempt, wait for the answer of a first attempt that still runs and
  are not sent again after a 500 (through httpx.MockTransport, sync and async)
"""

import asyncio
import hashlib
import hmac
import inspect
import json
import os
import sys
import time
import uuid
from unittest import mock

import httpx

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

import omnisocials  # noqa: E402
from omnisocials import (  # noqa: E402
    APIConnectionError,
    APIError,
    AsyncOmniSocials,
    AuthenticationError,
    NotFoundError,
    OmniSocials,
    OmniSocialsError,
    PermissionDeniedError,
    RateLimitError,
    ServerError,
    ValidationError,
    WebhookVerificationError,
    verify_webhook_signature,
)

CHECKS = 0


def ok(condition, label):
    global CHECKS
    assert condition, f"FAILED: {label}"
    CHECKS += 1
    print(f"  ok - {label}")


EXPECTED = {
    "posts": [
        "list",
        "get",
        "recent_platform",
        "create",
        "create_and_publish",
        "update",
        "delete",
        "publish",
        "approve",
        "reject",
        "get_approval",
    ],
    "media": [
        "list",
        "get",
        "upload",
        "upload_from_url",
        "upload_from_base64",
        "create_upload_url",
        "check",
        "update",
        "delete",
    ],
    "folders": ["list", "create", "update", "delete"],
    "hashtag_sets": ["list", "get", "create", "update", "delete"],
    "saved_texts": ["list", "get", "create", "update", "delete"],
    "calendar_notes": ["list", "get", "create", "update", "delete"],
    "tags": ["list", "create", "update", "delete", "apply"],
    "accounts": ["list", "get", "update"],
    "analytics": ["post", "posts", "refresh_post", "overview", "accounts", "best_times", "tags"],
    "credits": ["get"],
    "locations": ["search", "validate"],
    "instagram": ["lookup"],
    "pinterest": ["list_products", "validate_product"],
    "automations": ["list", "get", "create", "update", "delete", "list_events", "results", "event_story"],
    "ads": [
        "list_accounts",
        "capabilities",
        "list",
        "get",
        "boost",
        "boost_multi",
        "update",
        "activate",
        "activate_multi",
        "pause",
        "resume",
        "delete",
        "overview",
        "suggestions",
        "research_keywords",
        "keyword_metrics",
        "second_chance",
    ],
    "webhooks": ["list", "get", "create", "update", "delete", "rotate_secret"],
    "limits": ["list"],
    "feature_requests": ["create", "list", "get"],
}

DRAFT_METHODS = ["defaults", "create", "get", "update", "delete", "attach_account", "launch"]

# Ads > Creatives (2026-12-01): one method per route of
# backend/routes/api/v1/adsCreatives.js.
CREATIVE_METHODS = ["types", "make", "list", "get", "delete"]

# The Ads API parity sub-resources (2026-11-05): one method per route of
# backend/routes/api/v1/adsParity.js (113 with bulk_status and duplicate).
ADS_PARITY = {
    "objects": ["tree", "get", "update", "set_status", "duplicate", "import_status", "start_import", "list_external", "get_external"],
    "campaign_ads": ["list", "add", "get", "set_status", "review"],
    "comments": ["list", "reply", "hide", "delete"],
    "targeting": ["search", "browse", "reach_estimate", "bid_suggestions"],
    "audiences": ["list", "create", "get", "update", "delete", "add_members", "remove_members", "add_companies"],
    "lead_forms": ["list", "create", "get", "update", "delete", "send_test_lead"],
    "leads": ["list", "counts", "update"],
    "conversions": ["destinations", "goals", "create_custom", "send_events", "send_routed", "list_routes", "set_route", "delete_route", "log"],
    "insights": ["query", "campaign", "ad", "timeline", "performance", "alerts"],
    "reports": ["list", "start", "get"],
    "rules": ["list", "create", "templates", "preview", "activity", "undo", "get", "update", "delete", "preview_saved", "runs"],
    "results": ["list", "upload", "totals", "metrics", "put_metric"],
    "media": ["list", "upload", "get", "delete"],
    "previews": ["create", "for_ad"],
    "partnership": ["list_content", "list_permissions", "set_permission"],
    "accounts": ["identities", "health", "finance", "update_settings", "list_users", "add_user", "remove_user", "activity", "businesses", "dsa", "hierarchy"],
    "reach_frequency": ["create", "get", "cancel", "reserve"],
    "studies": ["list", "create"],
    "budget_schedules": ["list", "create", "delete"],
    "google": ["search_terms", "recommendations", "keywords", "assets", "shared_budgets", "bid_strategies", "ad_schedule", "labels", "local_services_leads"],
}
ADS_PARITY_TOP = ["bulk_status", "duplicate"]
assert sum(len(m) for m in ADS_PARITY.values()) + len(ADS_PARITY_TOP) == 113


def check_ads_parity_surface(ads, want_async):
    kind = "async" if want_async else "sync"
    for sub, methods in ADS_PARITY.items():
        namespace = getattr(ads, sub, None)
        ok(namespace is not None, f"{kind} client.ads.{sub} exists")
        for method in methods:
            fn = getattr(namespace, method, None)
            ok(
                callable(fn) and inspect.iscoroutinefunction(fn) == want_async,
                f"{kind} client.ads.{sub}.{method} is a {kind} method",
            )
    for method in ADS_PARITY_TOP:
        fn = getattr(ads, method, None)
        ok(
            callable(fn) and inspect.iscoroutinefunction(fn) == want_async,
            f"{kind} client.ads.{method} is a {kind} method",
        )


def check_client_surface():
    print("Client surface:")
    client = OmniSocials(api_key="omsk_test_x")
    for resource, methods in EXPECTED.items():
        namespace = getattr(client, resource, None)
        ok(namespace is not None, f"client.{resource} exists")
        for method in methods:
            fn = getattr(namespace, method, None)
            ok(callable(fn), f"client.{resource}.{method} is callable")
            ok(
                not inspect.iscoroutinefunction(fn),
                f"client.{resource}.{method} is sync",
            )
    for method in DRAFT_METHODS:
        fn = getattr(client.ads.drafts, method, None)
        ok(
            callable(fn) and not inspect.iscoroutinefunction(fn),
            f"client.ads.drafts.{method} is a sync method",
        )
    for method in CREATIVE_METHODS:
        fn = getattr(client.ads.creatives, method, None)
        ok(
            callable(fn) and not inspect.iscoroutinefunction(fn),
            f"client.ads.creatives.{method} is a sync method",
        )
    check_ads_parity_surface(client.ads, False)
    ok(
        not hasattr(client.ads, "create"),
        "client.ads.create is gone (POST /ads/campaigns was removed: use ads.drafts.create)",
    )
    ok(callable(client.health), "client.health is callable")
    ok(callable(client.close), "client.close is callable")
    with OmniSocials(api_key="omsk_test_x") as ctx:
        ok(ctx is not None, "sync client works as a context manager")
    client.close()

    async_client = AsyncOmniSocials(api_key="omsk_test_x")
    for resource, methods in EXPECTED.items():
        namespace = getattr(async_client, resource, None)
        ok(namespace is not None, f"async client.{resource} exists")
        for method in methods:
            fn = getattr(namespace, method, None)
            ok(callable(fn), f"async client.{resource}.{method} is callable")
            ok(
                inspect.iscoroutinefunction(fn),
                f"async client.{resource}.{method} is async",
            )
    for method in DRAFT_METHODS:
        fn = getattr(async_client.ads.drafts, method, None)
        ok(
            inspect.iscoroutinefunction(fn),
            f"async client.ads.drafts.{method} is async",
        )
    for method in CREATIVE_METHODS:
        fn = getattr(async_client.ads.creatives, method, None)
        ok(
            inspect.iscoroutinefunction(fn),
            f"async client.ads.creatives.{method} is async",
        )
    check_ads_parity_surface(async_client.ads, True)
    ok(not hasattr(async_client.ads, "create"), "async client.ads.create is gone")
    ok(
        inspect.iscoroutinefunction(async_client.health),
        "async client.health is a coroutine function",
    )
    ok(callable(async_client.aclose), "async client.aclose is callable")

    async def close_it():
        async with AsyncOmniSocials(api_key="omsk_test_x") as ctx:
            assert ctx is not None
        await async_client.aclose()

    asyncio.run(close_it())
    ok(True, "async client context manager + aclose work")


def check_construction_guards():
    print("Construction guards:")
    saved = os.environ.pop("OMNISOCIALS_API_KEY", None)
    try:
        try:
            OmniSocials()
        except AuthenticationError:
            ok(True, "missing API key raises AuthenticationError (sync)")
        else:
            raise AssertionError("FAILED: missing key did not raise (sync)")
        try:
            AsyncOmniSocials()
        except AuthenticationError:
            ok(True, "missing API key raises AuthenticationError (async)")
        else:
            raise AssertionError("FAILED: missing key did not raise (async)")

        os.environ["OMNISOCIALS_API_KEY"] = "omsk_test_env"
        env_client = OmniSocials()
        ok(env_client.api_key == "omsk_test_env", "env var API key is picked up")
        arg_client = OmniSocials(api_key="omsk_test_arg")
        ok(
            arg_client.api_key == "omsk_test_arg",
            "constructor arg wins over env var",
        )
        env_client.close()
        arg_client.close()
    finally:
        if saved is None:
            os.environ.pop("OMNISOCIALS_API_KEY", None)
        else:
            os.environ["OMNISOCIALS_API_KEY"] = saved

    # Error hierarchy sanity
    for cls in (
        AuthenticationError,
        PermissionDeniedError,
        NotFoundError,
        ValidationError,
        RateLimitError,
        ServerError,
    ):
        ok(issubclass(cls, APIError), f"{cls.__name__} subclasses APIError")
    ok(issubclass(APIError, OmniSocialsError), "APIError subclasses OmniSocialsError")
    ok(
        issubclass(APIConnectionError, OmniSocialsError),
        "APIConnectionError subclasses OmniSocialsError",
    )
    ok(
        issubclass(WebhookVerificationError, OmniSocialsError),
        "WebhookVerificationError subclasses OmniSocialsError",
    )
    # Structural version check: __version__ must match pyproject.toml, so this
    # script never needs stamping on release (set-version.mjs syncs both).
    import pathlib
    import re as _re

    _pyproject = (pathlib.Path(__file__).resolve().parent.parent / "pyproject.toml").read_text()
    _expected = _re.search(r'^version = "([^"]+)"', _pyproject, _re.M).group(1)
    ok(omnisocials.__version__ == _expected, f"__version__ matches pyproject.toml ({_expected})")


class StubAPI:
    """Answers requests from a script of statuses (the last one repeats) and
    records them. ``"drop"`` raises a lost connection. Never touches the
    network: it is plugged in through httpx.MockTransport."""

    def __init__(self):
        self.calls = []
        self.answers = [200]

    def reset(self, *answers):
        self.calls = []
        self.answers = list(answers)

    def handler(self, request):
        self.calls.append(request)
        answer = self.answers.pop(0) if len(self.answers) > 1 else self.answers[0]
        if answer == "drop":
            raise httpx.ConnectError("connection lost", request=request)
        if answer >= 400:
            # Retry-After: 0 keeps the retried reads fast.
            return httpx.Response(
                answer,
                json={"error": {"code": "bad_gateway", "message": "upstream"}},
                headers={"Retry-After": "0"},
            )
        return httpx.Response(answer, json={"data": {"ok": True}})

    def body(self, index=-1):
        return json.loads(self.calls[index].content)

    def path(self, index=-1):
        return self.calls[index].url.raw_path.decode()


DRAFT = {
    "name": "Autumn sale",
    "objective": "traffic",
    "platforms": ["meta", {"platform": "linkedin", "budget_amount": 20}],
    "budget": {"amount": 10, "currency": "EUR"},
    "schedule": {"duration_days": None},
    "targeting": {"countries": ["NL", "BE"], "automatic_audience": True},
    "ads": [
        {
            "media": [{"url": "https://example.com/sale.jpg", "type": "image"}],
            "primary_text": "30% off everything this week",
            "link": "https://example.com/sale",
        }
    ],
}


def check_tags_transport():
    print("Tags transport (stubbed, sync):")
    stub = StubAPI()
    client = OmniSocials(api_key="omsk_test_x", max_retries=0)
    client._http.close()
    client._http = httpx.Client(
        transport=httpx.MockTransport(stub.handler), headers=client._default_headers()
    )

    client.tags.list()
    ok(stub.calls[-1].method == "GET" and stub.path() == "/v1/tags", "tags.list GETs /tags")

    client.tags.create(name="Question")
    ok(
        stub.calls[-1].method == "POST" and stub.path() == "/v1/tags"
        and stub.body() == {"name": "Question"},
        "tags.create POSTs /tags with only the given keys",
    )
    client.tags.create(name="Behind the scenes", color="teal")
    ok(stub.body() == {"name": "Behind the scenes", "color": "teal"}, "tags.create sends color")

    client.tags.update(12, color="red")
    ok(
        stub.calls[-1].method == "PATCH" and stub.path() == "/v1/tags/12"
        and stub.body() == {"color": "red"},
        "tags.update PATCHes /tags/{id} with only the given keys",
    )

    result = client.tags.delete(12)
    ok(
        stub.calls[-1].method == "DELETE" and stub.path() == "/v1/tags/12"
        and result == {"data": {"ok": True}},
        "tags.delete DELETEs /tags/{id} and returns the body",
    )

    client.tags.apply(post_ids=["1024", 1025], add=["Question", 7], set=None)
    ok(
        stub.calls[-1].method == "POST" and stub.path() == "/v1/tags/apply"
        and stub.body() == {"post_ids": ["1024", "1025"], "add": ["Question", 7]},
        "tags.apply POSTs /tags/apply, post ids as strings, None dropped",
    )
    client.tags.apply(post_ids=["1024"], set=[])
    ok(stub.body() == {"post_ids": ["1024"], "set": []}, "tags.apply sends set=[] (clear)")

    client.analytics.tags(start_date="2026-08-01", min_posts=3)
    ok(
        stub.calls[-1].method == "GET" and stub.path().startswith("/v1/analytics/tags")
        and stub.calls[-1].url.params
        == httpx.QueryParams({"start_date": "2026-08-01", "min_posts": "3"}),
        "analytics.tags GETs /analytics/tags with only the given filters",
    )

    client.posts.list(tag=["Question", 7])
    ok(
        stub.calls[-1].url.params == httpx.QueryParams({"tag": "Question,7"}),
        "posts.list joins a tag list with commas",
    )
    client.posts.list(tag=7)
    ok(stub.calls[-1].url.params == httpx.QueryParams({"tag": "7"}), "posts.list takes a tag id")

    client.analytics.overview(period="30d", tag="Question")
    ok(
        stub.calls[-1].url.params == httpx.QueryParams({"period": "30d", "tag": "Question"}),
        "analytics.overview sends tag",
    )
    client.analytics.overview(period="7d", timezone="Europe/Amsterdam", include_outside_posts=False)
    ok(
        stub.calls[-1].url.params
        == httpx.QueryParams({"period": "7d", "timezone": "Europe/Amsterdam", "include_outside_posts": "false"}),
        "analytics.overview sends timezone and include_outside_posts=false",
    )
    client.analytics.overview(exclude_channels=["x", "linkedin_page"])
    ok(
        stub.calls[-1].url.params == httpx.QueryParams({"exclude_channels": "x,linkedin_page"}),
        "analytics.overview joins exclude_channels with commas",
    )
    client.analytics.overview(exclude_channels=[])
    ok(not stub.calls[-1].url.params, "analytics.overview sends no empty exclude_channels")

    client.posts.create(content="Hi", tags=["Question", 7])
    ok(stub.body() == {"content": "Hi", "tags": ["Question", 7]}, "posts.create sends tags")
    client.posts.create_and_publish(content="Hi", tags=["Question"])
    ok(stub.body()["tags"] == ["Question"], "posts.create_and_publish sends tags")

    client.posts.update("55", tags=None)
    ok(
        stub.calls[-1].method == "PATCH" and stub.body() == {"tags": None},
        "posts.update(tags=None) sends an explicit null (clears)",
    )
    client.posts.update("55", content="New text")
    ok("tags" not in stub.body(), "posts.update leaves tags out when not given")
    ok("link_url" not in stub.body(), "posts.update leaves the link card out when not given")

    client.posts.update(
        "55", link_url="https://example.com/blog/new-feature", link_title="New feature"
    )
    ok(
        stub.body() == {"link_url": "https://example.com/blog/new-feature", "link_title": "New feature"},
        "posts.update sends link_url and link_title",
    )
    client.posts.update("55", link_url=None)
    ok(stub.body() == {"link_url": None}, "posts.update(link_url=None) sends an explicit null (removes the card)")
    client.close()

    print("Tags transport (stubbed, async):")

    async def run_async():
        async_client = AsyncOmniSocials(api_key="omsk_test_x", max_retries=0)
        await async_client._http.aclose()
        async_client._http = httpx.AsyncClient(
            transport=httpx.MockTransport(stub.handler),
            headers=async_client._default_headers(),
        )
        await async_client.tags.list()
        ok(stub.path() == "/v1/tags", "async tags.list GETs /tags")
        await async_client.tags.create(name="Question", color="blue")
        ok(stub.body() == {"name": "Question", "color": "blue"}, "async tags.create sends the body")
        await async_client.tags.update("12", name="Questions")
        ok(
            stub.calls[-1].method == "PATCH" and stub.body() == {"name": "Questions"},
            "async tags.update PATCHes /tags/{id}",
        )
        await async_client.tags.delete("12")
        ok(stub.calls[-1].method == "DELETE", "async tags.delete DELETEs /tags/{id}")
        await async_client.tags.apply(post_ids=["1"], remove=["Question"])
        ok(
            stub.body() == {"post_ids": ["1"], "remove": ["Question"]},
            "async tags.apply sends remove",
        )
        await async_client.analytics.tags(platform="tiktok")
        ok(
            stub.calls[-1].url.params == httpx.QueryParams({"platform": "tiktok"}),
            "async analytics.tags sends platform",
        )
        await async_client.posts.list(tag="Question")
        ok(stub.calls[-1].url.params == httpx.QueryParams({"tag": "Question"}), "async posts.list sends tag")
        await async_client.analytics.overview(timezone="UTC", include_outside_posts=True)
        ok(
            stub.calls[-1].url.params == httpx.QueryParams({"timezone": "UTC", "include_outside_posts": "true"}),
            "async analytics.overview sends timezone and include_outside_posts",
        )
        await async_client.analytics.overview(exclude_channels="x")
        ok(
            stub.calls[-1].url.params == httpx.QueryParams({"exclude_channels": "x"}),
            "async analytics.overview sends exclude_channels",
        )
        await async_client.posts.update("55", tags=[])
        ok(stub.body() == {"tags": []}, "async posts.update sends tags=[]")
        await async_client.posts.update("55", link_url="https://example.com/a", link_title="A")
        ok(
            stub.body() == {"link_url": "https://example.com/a", "link_title": "A"},
            "async posts.update sends link_url and link_title",
        )
        await async_client.aclose()

    asyncio.run(run_async())


SAVED_TEXT = {
    "id": "12",
    "kind": "dm",
    "name": "Guide DM",
    "text": "Here's the guide\nTap the button below.",
    "button": {"title": "Get the guide", "url": "https://example.com/guide"},
    "created_at": "2026-12-09T10:00:00.000Z",
    "updated_at": "2026-12-09T10:00:00.000Z",
}


def check_saved_texts_transport():
    print("Saved texts transport (stubbed, sync):")
    calls = []

    def handler(request):
        calls.append(request)
        if request.method == "DELETE":
            return httpx.Response(204)
        if request.method == "GET" and request.url.path == "/v1/saved-texts":
            return httpx.Response(200, json={"data": [SAVED_TEXT]})
        data = dict(SAVED_TEXT)
        if request.method == "PATCH" and json.loads(request.content).get("button", "") is None:
            data["button"] = None
        return httpx.Response(201 if request.method == "POST" else 200, json={"data": data})

    def body():
        return json.loads(calls[-1].content)

    def path():
        return calls[-1].url.raw_path.decode()

    client = OmniSocials(api_key="omsk_test_fake", max_retries=0)
    client._http.close()
    client._http = httpx.Client(
        transport=httpx.MockTransport(handler), headers=client._default_headers()
    )

    listed = client.saved_texts.list()
    ok(
        calls[-1].method == "GET" and path() == "/v1/saved-texts",
        "saved_texts.list GETs /saved-texts with no query",
    )
    ok(listed == {"data": [SAVED_TEXT]}, "saved_texts.list returns the parsed list")
    client.saved_texts.list(kind="first_comment")
    ok(
        calls[-1].url.path == "/v1/saved-texts"
        and calls[-1].url.params == httpx.QueryParams({"kind": "first_comment"}),
        "saved_texts.list sends kind",
    )

    one = client.saved_texts.get("12")
    ok(
        calls[-1].method == "GET" and path() == "/v1/saved-texts/12"
        and one["data"]["button"]["url"] == "https://example.com/guide",
        "saved_texts.get GETs /saved-texts/{id} and returns the button",
    )

    created = client.saved_texts.create(
        kind="dm",
        name="Guide DM",
        text="Here's the guide\nTap the button below.",
        button={"title": "Get the guide", "url": "https://example.com/guide"},
    )
    ok(
        calls[-1].method == "POST" and path() == "/v1/saved-texts"
        and body() == {
            "kind": "dm",
            "name": "Guide DM",
            "text": "Here's the guide\nTap the button below.",
            "button": {"title": "Get the guide", "url": "https://example.com/guide"},
        },
        "saved_texts.create POSTs kind, name, text and button",
    )
    ok(created["data"]["id"] == "12" and created["data"]["kind"] == "dm", "saved_texts.create returns the saved text")
    client.saved_texts.create(kind="first_comment", name="Links", text="Links in bio")
    ok(
        body() == {"kind": "first_comment", "name": "Links", "text": "Links in bio"},
        "saved_texts.create leaves button out when not given",
    )

    client.saved_texts.update("12", name="Guide")
    ok(
        calls[-1].method == "PATCH" and path() == "/v1/saved-texts/12" and body() == {"name": "Guide"},
        "saved_texts.update PATCHes only the given keys (button left out)",
    )
    cleared = client.saved_texts.update("12", text="Here's the guide: https://example.com/guide", button=None)
    ok(
        body() == {"text": "Here's the guide: https://example.com/guide", "button": None},
        "saved_texts.update(button=None) sends an explicit null (removes the button)",
    )
    ok(cleared["data"]["button"] is None, "saved_texts.update returns the saved text without a button")

    gone = client.saved_texts.delete("12")
    ok(
        calls[-1].method == "DELETE" and path() == "/v1/saved-texts/12" and gone is None,
        "saved_texts.delete DELETEs /saved-texts/{id} and returns None (204)",
    )
    client.close()

    print("Saved texts transport (stubbed, async):")

    async def run_async():
        async_client = AsyncOmniSocials(api_key="omsk_test_fake", max_retries=0)
        await async_client._http.aclose()
        async_client._http = httpx.AsyncClient(
            transport=httpx.MockTransport(handler),
            headers=async_client._default_headers(),
        )
        res = await async_client.saved_texts.list(kind="dm")
        ok(
            calls[-1].url.path == "/v1/saved-texts" and calls[-1].url.params == httpx.QueryParams({"kind": "dm"})
            and res["data"][0]["name"] == "Guide DM",
            "async saved_texts.list sends kind and returns the list",
        )
        await async_client.saved_texts.get("12")
        ok(path() == "/v1/saved-texts/12", "async saved_texts.get GETs /saved-texts/{id}")
        await async_client.saved_texts.create(kind="first_comment", name="Links", text="Links in bio")
        ok(
            calls[-1].method == "POST" and body() == {"kind": "first_comment", "name": "Links", "text": "Links in bio"},
            "async saved_texts.create POSTs the body",
        )
        await async_client.saved_texts.update("12", button=None)
        ok(body() == {"button": None}, "async saved_texts.update(button=None) sends an explicit null")
        await async_client.saved_texts.update(
            "12", button={"title": "Read more", "url": "https://example.com/more"}
        )
        ok(
            body() == {"button": {"title": "Read more", "url": "https://example.com/more"}},
            "async saved_texts.update sends a new button",
        )
        gone = await async_client.saved_texts.delete("12")
        ok(calls[-1].method == "DELETE" and gone is None, "async saved_texts.delete returns None (204)")
        await async_client.aclose()

    asyncio.run(run_async())


class CalendarStub:
    """Answers like /calendar/notes: the list carries the range and the zone,
    one note carries the zone, a delete carries {id, deleted}."""

    def __init__(self):
        self.calls = []

    def handler(self, request):
        self.calls.append(request)
        if request.method == "DELETE":
            return httpx.Response(200, json={"data": {"id": "41", "deleted": True}})
        if request.method == "GET" and request.url.raw_path.decode().split("?")[0] == "/v1/calendar/notes":
            return httpx.Response(
                200,
                json={"data": [], "start_date": "2026-12-01", "end_date": "2026-12-31", "timezone": "Europe/Amsterdam"},
            )
        return httpx.Response(200, json={"data": {"id": "41", "kind": "manual_post"}, "timezone": "Europe/Amsterdam"})

    def body(self):
        content = self.calls[-1].content
        return json.loads(content) if content else None

    def path(self):
        return self.calls[-1].url.raw_path.decode().split("?")[0]

    def params(self):
        return self.calls[-1].url.params


MANUAL_POST = {
    "kind": "manual_post",
    "title": "Poll: which colour next?",
    "date": "2026-12-12",
    "time": "18:00",
    "timezone": "Europe/Amsterdam",
    "channels": ["instagram", "whatsapp"],
    "format": "Story with a poll",
}
POSTED_URL = "https://www.instagram.com/stories/omnisocials/1234567890"


def check_calendar_notes_transport():
    print("Calendar notes (stubbed, sync):")
    stub = CalendarStub()
    client = OmniSocials(api_key="omsk_test_x", max_retries=0)
    client._http.close()
    client._http = httpx.Client(
        transport=httpx.MockTransport(stub.handler), headers=client._default_headers()
    )

    listed = client.calendar_notes.list(
        start_date="2026-12-01", end_date="2026-12-31", state="due", timezone="Europe/Amsterdam"
    )
    ok(
        stub.calls[-1].method == "GET" and stub.path() == "/v1/calendar/notes"
        and stub.params()
        == httpx.QueryParams(
            {"start_date": "2026-12-01", "end_date": "2026-12-31", "state": "due", "timezone": "Europe/Amsterdam"}
        ),
        "calendar_notes.list GETs /calendar/notes with only the given filters",
    )
    ok(
        listed["timezone"] == "Europe/Amsterdam" and listed["end_date"] == "2026-12-31",
        "calendar_notes.list returns the range and the zone",
    )
    client.calendar_notes.list()
    ok(stub.calls[-1].url.query == b"", "calendar_notes.list() sends no query")
    client.calendar_notes.list(kind="note")
    ok(stub.params() == httpx.QueryParams({"kind": "note"}), "calendar_notes.list sends kind")

    created = client.calendar_notes.create(**MANUAL_POST)
    ok(
        stub.calls[-1].method == "POST" and stub.path() == "/v1/calendar/notes"
        and stub.body() == MANUAL_POST,
        "calendar_notes.create POSTs /calendar/notes with the manual post",
    )
    ok(created["timezone"] == "Europe/Amsterdam", "calendar_notes.create returns the zone")
    client.calendar_notes.create(title="Team offsite", date="2026-12-15")
    ok(
        stub.body() == {"title": "Team offsite", "date": "2026-12-15"},
        "calendar_notes.create leaves out what is not given",
    )

    client.calendar_notes.get("n 1/x")
    ok(
        stub.calls[-1].method == "GET" and stub.path() == "/v1/calendar/notes/n%201%2Fx"
        and stub.calls[-1].url.query == b"",
        "calendar_notes.get encodes the id as one segment",
    )
    client.calendar_notes.get("41", timezone="America/New_York")
    ok(
        stub.path() == "/v1/calendar/notes/41"
        and stub.params() == httpx.QueryParams({"timezone": "America/New_York"}),
        "calendar_notes.get sends timezone",
    )

    client.calendar_notes.update("n 1/x", time=None)
    ok(
        stub.calls[-1].method == "PATCH" and stub.path() == "/v1/calendar/notes/n%201%2Fx"
        and stub.body() == {"time": None},
        "calendar_notes.update(time=None) sends an explicit null and nothing else",
    )
    client.calendar_notes.update("41", description=None, format=None, posted_url=None)
    ok(
        stub.body() == {"description": None, "format": None, "posted_url": None},
        "calendar_notes.update sends null for description, format and posted_url",
    )
    client.calendar_notes.update("41", color=None)
    ok(stub.body() == {"color": None}, "calendar_notes.update(color=None) sends an explicit null")
    client.calendar_notes.update("41", posted=True, posted_url=POSTED_URL)
    ok(
        stub.body() == {"posted": True, "posted_url": POSTED_URL},
        "calendar_notes.update sends posted=True with the link",
    )
    client.calendar_notes.update("41", posted=False)
    ok(stub.body() == {"posted": False}, "calendar_notes.update sends posted=False")
    client.calendar_notes.update("41", title="New title", channels=("instagram",))
    ok(
        stub.body() == {"title": "New title", "channels": ["instagram"]},
        "calendar_notes.update leaves the clearable fields out when not given",
    )

    removed = client.calendar_notes.delete("n 1/x")
    ok(
        stub.calls[-1].method == "DELETE" and stub.path() == "/v1/calendar/notes/n%201%2Fx"
        and removed == {"data": {"id": "41", "deleted": True}},
        "calendar_notes.delete DELETEs the encoded id and returns the body",
    )
    sent = len(stub.calls)
    for bad in ("", ".", ".."):
        try:
            client.calendar_notes.delete(bad)
        except ValueError:
            pass
        else:
            raise AssertionError(f"FAILED: calendar_notes.delete({bad!r}) was not refused")
    ok(len(stub.calls) == sent, "calendar_notes.delete refuses an empty, '.' or '..' id")
    client.close()

    print("Calendar notes (stubbed, async):")

    async def run_async():
        async_client = AsyncOmniSocials(api_key="omsk_test_x", max_retries=0)
        await async_client._http.aclose()
        async_client._http = httpx.AsyncClient(
            transport=httpx.MockTransport(stub.handler),
            headers=async_client._default_headers(),
        )
        await async_client.calendar_notes.list(state="due", timezone="UTC")
        ok(
            stub.path() == "/v1/calendar/notes"
            and stub.params() == httpx.QueryParams({"state": "due", "timezone": "UTC"}),
            "async calendar_notes.list sends state and timezone",
        )
        await async_client.calendar_notes.create(**MANUAL_POST)
        ok(stub.body() == MANUAL_POST, "async calendar_notes.create sends the manual post")
        await async_client.calendar_notes.get("n 1/x", timezone="UTC")
        ok(
            stub.path() == "/v1/calendar/notes/n%201%2Fx"
            and stub.params() == httpx.QueryParams({"timezone": "UTC"}),
            "async calendar_notes.get encodes the id and sends timezone",
        )
        await async_client.calendar_notes.update("n 1/x", time=None)
        ok(
            stub.calls[-1].method == "PATCH" and stub.path() == "/v1/calendar/notes/n%201%2Fx"
            and stub.body() == {"time": None},
            "async calendar_notes.update(time=None) sends an explicit null",
        )
        await async_client.calendar_notes.update("41", color=None)
        ok(stub.body() == {"color": None}, "async calendar_notes.update(color=None) sends an explicit null")
        await async_client.calendar_notes.update("41", posted=True)
        ok(stub.body() == {"posted": True}, "async calendar_notes.update sends posted=True")
        removed = await async_client.calendar_notes.delete("41")
        ok(
            stub.calls[-1].method == "DELETE" and removed["data"]["deleted"] is True,
            "async calendar_notes.delete returns the body",
        )
        await async_client.aclose()

    asyncio.run(run_async())


class ApprovalStub:
    """Answers like POST /posts/{id}/approve and /reject: a ``step_order`` of
    1 is a review that moved on (409 step_changed, current_step_order 2)."""

    def __init__(self):
        self.calls = []

    def handler(self, request):
        self.calls.append(request)
        body = json.loads(request.content) if request.content else None
        if body and body.get("step_order") == 1:
            return httpx.Response(
                409,
                json={
                    "error": {
                        "code": "step_changed",
                        "message": "The review is on step 2 now.",
                        "current_step_order": 2,
                    }
                },
            )
        return httpx.Response(200, json={"data": {"id": "1024"}})

    def body(self):
        content = self.calls[-1].content
        return json.loads(content) if content else None

    def path(self):
        return self.calls[-1].url.raw_path.decode()


def check_approval_transport():
    print("Approve and reject (stubbed, sync):")
    stub = ApprovalStub()
    client = OmniSocials(api_key="omsk_test_x", max_retries=0)
    client._http.close()
    client._http = httpx.Client(
        transport=httpx.MockTransport(stub.handler), headers=client._default_headers()
    )

    client.posts.approve("1024")
    ok(
        stub.calls[-1].method == "POST" and stub.path() == "/v1/posts/1024/approve"
        and stub.body() is None,
        "posts.approve without step_order sends no body",
    )
    client.posts.approve("1024", step_order=2)
    ok(stub.body() == {"step_order": 2}, "posts.approve sends step_order")

    client.posts.reject("1024")
    ok(
        stub.path() == "/v1/posts/1024/reject" and stub.body() is None,
        "posts.reject without arguments sends no body",
    )
    client.posts.reject("1024", "Wrong CTA link")
    ok(stub.body() == {"comment": "Wrong CTA link"}, "posts.reject(id, comment) still works")
    client.posts.reject("1024", comment="Wrong CTA link", step_order=2)
    ok(
        stub.body() == {"comment": "Wrong CTA link", "step_order": 2},
        "posts.reject sends comment and step_order",
    )
    client.posts.reject("1024", step_order=3)
    ok(stub.body() == {"step_order": 3}, "posts.reject sends step_order alone")

    try:
        client.posts.approve("1024", step_order=1)
    except APIError as err:
        ok(
            err.status == 409 and err.code == "step_changed"
            and err.body["error"]["current_step_order"] == 2,
            "a review that moved on raises 409 step_changed with current_step_order",
        )
    else:
        raise AssertionError("FAILED: step_changed did not raise")
    client.close()

    print("Approve and reject (stubbed, async):")

    async def run_async():
        async_client = AsyncOmniSocials(api_key="omsk_test_x", max_retries=0)
        await async_client._http.aclose()
        async_client._http = httpx.AsyncClient(
            transport=httpx.MockTransport(stub.handler),
            headers=async_client._default_headers(),
        )
        await async_client.posts.approve("1024")
        ok(stub.body() is None, "async posts.approve without step_order sends no body")
        await async_client.posts.approve("1024", step_order=4)
        ok(stub.body() == {"step_order": 4}, "async posts.approve sends step_order")
        await async_client.posts.reject("1024", comment="No", step_order=4)
        ok(
            stub.body() == {"comment": "No", "step_order": 4},
            "async posts.reject sends comment and step_order",
        )
        await async_client.aclose()

    asyncio.run(run_async())


FEATURE_REQUEST = {
    "id": 412,
    "title": "Post to a topic of a Telegram group",
    "summary": "Post our daily update to the Announcements topic of our Telegram group.",
    "status": "open",
    "team_answer": None,
    "team_replies": [],
    "votes_count": 1,
    "limit_id": "telegram.forum_topics",
    "platform": "telegram",
    "area": "posts",
    "source": "api",
    "created_at": "2026-11-04T10:00:00.000Z",
    "updated_at": "2026-11-04T10:00:00.000Z",
    "completed_at": None,
}

PLATFORM_LIMIT = {
    "id": "tiktok.delete",
    "kind": "platform",
    "kind_label": "The platform does not allow it",
    "area": "posts",
    "platforms": ["tiktok"],
    "title": "Delete a TikTok video",
    "says": "TikTok's API cannot delete a video.",
    "instead": "Delete the video in the TikTok app.",
    "requestable": False,
}


class FeatureRequestStub:
    """Answers like the /limits and /feature-requests routes and records the
    requests (through httpx.MockTransport, no network)."""

    def __init__(self):
        self.calls = []

    def handler(self, request):
        self.calls.append(request)
        path = request.url.raw_path.decode().split("?")[0]
        body = json.loads(request.content) if request.content else {}
        if path == "/v1/limits":
            return httpx.Response(
                200, json={"data": [PLATFORM_LIMIT], "kinds": {"platform": "The platform does not allow it"}}
            )
        if request.method == "POST" and body.get("limit_id") == "tiktok.delete":
            return httpx.Response(
                409,
                json={
                    "error": {
                        "code": "not_requestable",
                        "message": "TikTok's API cannot delete a video. A request cannot change this, so nothing was sent.",
                        "limit": PLATFORM_LIMIT,
                    }
                },
            )
        if request.method == "POST" and body.get("summary", "").startswith("Again"):
            return httpx.Response(200, json={"outcome": "already_requested", "data": FEATURE_REQUEST})
        if request.method == "POST":
            return httpx.Response(201, json={"outcome": "voted", "data": FEATURE_REQUEST})
        if path == "/v1/feature-requests":
            return httpx.Response(200, json={"data": [FEATURE_REQUEST]})
        return httpx.Response(200, json={"data": FEATURE_REQUEST})

    def last(self):
        return self.calls[-1]

    def path(self):
        return self.last().url.raw_path.decode()

    def body(self):
        return json.loads(self.last().content)


def check_feature_requests_transport():
    print("Limits and feature requests transport (stubbed, sync):")
    stub = FeatureRequestStub()
    client = OmniSocials(api_key="omsk_test_x", max_retries=0)
    client._http.close()
    client._http = httpx.Client(
        transport=httpx.MockTransport(stub.handler), headers=client._default_headers()
    )

    limits = client.limits.list(platform="tiktok", area="posts")
    ok(
        stub.last().method == "GET" and stub.path().startswith("/v1/limits")
        and stub.last().url.params == httpx.QueryParams({"platform": "tiktok", "area": "posts"}),
        "limits.list GETs /limits with platform and area",
    )
    ok(
        limits["data"][0]["requestable"] is False and "platform" in limits["kinds"],
        "limits.list returns data and kinds",
    )
    client.limits.list()
    ok(stub.path() == "/v1/limits", "limits.list() without filters sends no query")

    created = client.feature_requests.create(
        summary="Post our daily update to the Announcements topic of our Telegram group.",
        platform="telegram",
        limit_id="telegram.forum_topics",
    )
    ok(
        stub.last().method == "POST" and stub.path() == "/v1/feature-requests"
        and stub.body()
        == {
            "summary": "Post our daily update to the Announcements topic of our Telegram group.",
            "platform": "telegram",
            "limit_id": "telegram.forum_topics",
        },
        "feature_requests.create POSTs only the given keys (never source)",
    )
    ok(
        created["outcome"] == "voted" and created["data"]["id"] == 412,
        "feature_requests.create returns outcome and data",
    )
    again = client.feature_requests.create(summary="Again: post to a Telegram topic, please.")
    ok(again["outcome"] == "already_requested", "a 200 already_requested keeps the outcome")

    try:
        client.feature_requests.create(
            summary="Delete my TikTok videos from OmniSocials.", limit_id="tiktok.delete"
        )
        ok(False, "a not_requestable limit raises")
    except APIError as error:
        ok(
            error.status == 409 and error.code == "not_requestable"
            and error.body["error"]["limit"]["instead"] == "Delete the video in the TikTok app.",
            "409 not_requestable raises APIError with the limit in the body",
        )

    mine = client.feature_requests.list()
    ok(
        stub.last().method == "GET" and stub.path() == "/v1/feature-requests"
        and mine["data"][0]["status"] == "open",
        "feature_requests.list GETs /feature-requests",
    )
    one = client.feature_requests.get(412)
    ok(
        stub.path() == "/v1/feature-requests/412" and one["data"]["limit_id"] == "telegram.forum_topics",
        "feature_requests.get GETs /feature-requests/{id}",
    )
    client.close()

    print("Limits and feature requests transport (stubbed, async):")

    async def run_async():
        async_client = AsyncOmniSocials(api_key="omsk_test_x", max_retries=0)
        await async_client._http.aclose()
        async_client._http = httpx.AsyncClient(
            transport=httpx.MockTransport(stub.handler),
            headers=async_client._default_headers(),
        )
        await async_client.limits.list(area="inbox")
        ok(
            stub.last().url.params == httpx.QueryParams({"area": "inbox"}),
            "async limits.list sends area",
        )
        result = await async_client.feature_requests.create(
            summary="Reply to Google reviews from the inbox.", area="inbox", title="Google review replies"
        )
        ok(
            stub.body()
            == {"summary": "Reply to Google reviews from the inbox.", "title": "Google review replies", "area": "inbox"}
            and result["outcome"] == "voted",
            "async feature_requests.create sends the body and returns the outcome",
        )
        await async_client.feature_requests.list()
        ok(stub.path() == "/v1/feature-requests", "async feature_requests.list GETs /feature-requests")
        await async_client.feature_requests.get("412")
        ok(stub.path() == "/v1/feature-requests/412", "async feature_requests.get GETs /feature-requests/{id}")
        await async_client.aclose()

    asyncio.run(run_async())


def check_x_statistics_transport():
    print("X statistics on credits (stubbed, sync and async):")
    stub = StubAPI()
    client = OmniSocials(api_key="omsk_test_x", max_retries=2)
    client._http.close()
    client._http = httpx.Client(
        transport=httpx.MockTransport(stub.handler), headers=client._default_headers()
    )

    stub.reset(200)
    client.accounts.update("1234_x", x_statistics={"posts": "light", "followers": "daily"})
    ok(
        stub.calls[-1].method == "PATCH" and stub.path() == "/v1/accounts/1234_x",
        "accounts.update PATCHes /accounts/{id}",
    )
    ok(
        stub.body() == {"x_statistics": {"posts": "light", "followers": "daily"}},
        "accounts.update sends x_statistics",
    )
    client.accounts.update("1234_x", x_statistics={"followers": "off"})
    ok(stub.body() == {"x_statistics": {"followers": "off"}}, "accounts.update sends only the keys given")
    schedule = {"at": ["1h", "1d"], "then_every": "7d", "until": "90d"}
    client.accounts.update("1234_x", x_statistics={"posts": "custom", "post_schedule": schedule})
    ok(
        stub.body() == {"x_statistics": {"posts": "custom", "post_schedule": schedule}},
        "accounts.update sends post_schedule",
    )
    client.accounts.update("1234_x", x_statistics=None)
    ok(
        stub.calls[-1].content == b'{"x_statistics":null}' or stub.body() == {"x_statistics": None},
        "accounts.update(x_statistics=None) sends null",
    )

    client.analytics.refresh_post(9123)
    ok(
        stub.calls[-1].method == "POST" and stub.path() == "/v1/analytics/posts/9123/refresh",
        "analytics.refresh_post POSTs /analytics/posts/{id}/refresh",
    )
    client.credits.get()
    ok(
        stub.calls[-1].method == "GET" and stub.path() == "/v1/credits",
        "credits.get GETs /credits",
    )

    stub.reset(502)
    try:
        client.analytics.refresh_post(9123)
    except ServerError:
        pass
    else:
        raise AssertionError("FAILED: analytics.refresh_post did not raise on a 502")
    ok(len(stub.calls) == 1, "analytics.refresh_post after a 502 is sent exactly once")
    stub.reset("drop")
    try:
        client.analytics.refresh_post(9123)
    except APIConnectionError:
        pass
    else:
        raise AssertionError("FAILED: a lost connection did not raise")
    ok(len(stub.calls) == 1, "analytics.refresh_post after a lost connection is sent exactly once")
    stub.reset(429, 200)
    client.analytics.refresh_post(9123)
    ok(len(stub.calls) == 2, "analytics.refresh_post after a 429 is retried")
    stub.reset(502, 200)
    client.credits.get()
    ok(len(stub.calls) == 2, "credits.get (a read) after a 502 is retried")
    client.close()

    async def run_async():
        async_client = AsyncOmniSocials(api_key="omsk_test_x", max_retries=2)
        await async_client._http.aclose()
        async_client._http = httpx.AsyncClient(
            transport=httpx.MockTransport(stub.handler),
            headers=async_client._default_headers(),
        )
        stub.reset(200)
        await async_client.accounts.update("1234_x", x_statistics={"posts": "off"})
        ok(
            stub.calls[-1].method == "PATCH" and stub.body() == {"x_statistics": {"posts": "off"}},
            "async accounts.update sends x_statistics",
        )
        await async_client.accounts.update("1234_x", x_statistics=None)
        ok(stub.body() == {"x_statistics": None}, "async accounts.update(x_statistics=None) sends null")
        await async_client.credits.get()
        ok(stub.path() == "/v1/credits", "async credits.get GETs /credits")
        stub.reset(502)
        try:
            await async_client.analytics.refresh_post("9123")
        except ServerError:
            pass
        ok(
            len(stub.calls) == 1 and stub.path() == "/v1/analytics/posts/9123/refresh",
            "async analytics.refresh_post after a 502 is sent exactly once",
        )
        stub.reset(429, 200)
        await async_client.analytics.refresh_post(9123)
        ok(len(stub.calls) == 2, "async analytics.refresh_post after a 429 is retried")
        await async_client.aclose()

    asyncio.run(run_async())


def money_calls(ads):
    """Every ads call that can start or raise spend, or spends credits, with
    valid arguments."""
    return {
        "drafts.launch": lambda: ads.drafts.launch("g-1", confirm_budget_amount=10),
        "creatives.make": lambda: ads.creatives.make(ad_type="testimonial", brief="Quote: fake"),
        "activate": lambda: ads.activate(7, 25),
        "activate_multi": lambda: ads.activate_multi([7, 8], 25),
        "resume": lambda: ads.resume(7),
        "update": lambda: ads.update(7, budget={"amount": 50, "currency": "EUR"}, confirm_budget_amount=50),
        "objects.update": lambda: ads.objects.update(3, "ad_set", "238", budget={"amount": 40, "currency": "EUR"}, confirm_budget_amount=40),
        "objects.set_status": lambda: ads.objects.set_status(3, "campaign", "120", status="active", confirm_budget_amount=20),
        "bulk_status": lambda: ads.bulk_status(campaign_ids=[7, 8], status="active", confirm_budget_amount=25),
        "campaign_ads.set_status": lambda: ads.campaign_ads.set_status(7, 51, status="active", confirm_budget_amount=25),
        "rules.create": lambda: ads.rules.create(
            name="Scale winners",
            conditions=[{"metric": "ctr", "op": "gt", "value": 2}],
            action={"type": "adjust_budget", "percent": 20, "max_daily_budget": 50},
            confirm_max_daily_budget=50,
        ),
        "rules.update": lambda: ads.rules.update(4, enabled=True),
        "rules.undo": lambda: ads.rules.undo(9, confirm_budget_amount=25),
        "accounts.update_settings": lambda: ads.accounts.update_settings(3, spend_cap=500, confirm_budget_amount=500),
        "reach_frequency.reserve": lambda: ads.reach_frequency.reserve("rf-1", ad_account_id=3, confirm_budget_amount=1000),
        "budget_schedules.create": lambda: ads.budget_schedules.create(
            7,
            start_at="2026-11-27T00:00:00Z",
            end_at="2026-11-30T00:00:00Z",
            budget_increase={"type": "absolute", "value": 30},
            confirm_budget_amount=30,
        ),
    }


def check_ads_transport():
    print("Ads transport (stubbed, sync):")
    stub = StubAPI()
    client = OmniSocials(api_key="omsk_test_x", max_retries=2)
    client._http.close()
    client._http = httpx.Client(
        transport=httpx.MockTransport(stub.handler), headers=client._default_headers()
    )

    stub.reset(201)
    client.ads.drafts.create(**DRAFT)
    ok(
        stub.calls[-1].method == "POST" and stub.path() == "/v1/ads/drafts",
        "ads.drafts.create POSTs /ads/drafts",
    )
    ok(stub.body() == DRAFT, "ads.drafts.create sends the draft (nested None kept)")

    stub.reset(200)
    client.ads.drafts.update("g 1/x", **DRAFT)
    ok(
        stub.calls[-1].method == "PUT" and stub.path() == "/v1/ads/drafts/g%201%2Fx",
        "ads.drafts.update PUTs /ads/drafts/{group_id} with the id encoded",
    )
    ok(stub.body() == DRAFT, "ads.drafts.update sends the full body")

    # schedule.start_at: a string sets the planned start, None removes it
    # (sent as null), left out keeps it.
    for start_at in ("2026-12-10T07:00:00-05:00", None):
        client.ads.drafts.update("g-1", **{**DRAFT, "schedule": {"duration_days": 7, "start_at": start_at}})
        ok(
            stub.body()["schedule"] == {"duration_days": 7, "start_at": start_at},
            f"ads.drafts.update sends schedule.start_at {start_at!r}",
        )
    client.ads.drafts.update("g-1", **{**DRAFT, "schedule": {"duration_days": 7}})
    ok("start_at" not in stub.body()["schedule"], "ads.drafts.update leaves start_at out when not given")

    # tracking_tags: False switches the utm tags off, left out keeps the choice.
    client.ads.drafts.update("g-1", **DRAFT, tracking_tags=False)
    ok(stub.body().get("tracking_tags") is False, "ads.drafts.update sends tracking_tags False")
    client.ads.drafts.create(**DRAFT)
    ok("tracking_tags" not in stub.body(), "ads.drafts.create leaves tracking_tags out when not given")

    # batch_id: one review for several drafts; create sends it, update has none.
    ok("batch_id" not in stub.body(), "ads.drafts.create leaves batch_id out when not given")
    client.ads.drafts.create(**DRAFT, batch_id="0b7d4c1e-5a2f-4e8b-9c3d-7f6a5e4d3c2b")
    ok(
        stub.body().get("batch_id") == "0b7d4c1e-5a2f-4e8b-9c3d-7f6a5e4d3c2b",
        "ads.drafts.create sends batch_id",
    )
    try:
        client.ads.drafts.update("g-1", **DRAFT, batch_id="x")  # type: ignore[call-arg]
        ok(False, "ads.drafts.update takes no batch_id")
    except TypeError:
        ok(True, "ads.drafts.update takes no batch_id")

    # ad_sets: several ad sets in one draft; an empty or missing ads is left out.
    sets = [
        {"name": "Price", "budget_amount": 10, "ads": DRAFT["ads"]},
        {"name": "Story", "budget_amount": 15, "budget_amounts": {"linkedin": 25}, "ads": DRAFT["ads"]},
    ]
    without_ads = {k: v for k, v in DRAFT.items() if k != "ads"}
    client.ads.drafts.create(**without_ads, ad_sets=sets)
    ok(
        stub.body() == {**without_ads, "ad_sets": sets},
        "ads.drafts.create sends ad_sets and no ads",
    )
    client.ads.drafts.update("g-1", **{**DRAFT, "ads": []}, ad_sets=[{"key": "k-1", **sets[0]}])
    ok(
        "ads" not in stub.body() and stub.body()["ad_sets"] == [{"key": "k-1", **sets[0]}],
        "ads.drafts.update sends ad_sets with the key and leaves an empty ads out",
    )
    client.ads.drafts.create(**DRAFT)
    ok("ad_sets" not in stub.body(), "ads.drafts.create leaves ad_sets out when not given")

    # Results per ad: ad_id on list and totals, ad rows pass through, main on a metric.
    client.ads.results.list(ad_id="4812", from_="2026-12-01")
    ok(
        stub.calls[-1].url.params.get("ad_id") == "4812" and stub.path().startswith("/v1/ads/campaign-results?"),
        "ads.results.list sends ad_id",
    )
    client.ads.results.totals(ad_id=4812)
    ok(stub.calls[-1].url.params.get("ad_id") == "4812", "ads.results.totals sends ad_id")
    rows = [
        {"day": "2026-12-01", "metric": "qualified_leads", "value": 3, "utm_content": "4812"},
        {"day": "2026-12-01", "metric": "qualified_leads", "value": 1, "ad_id": "4813"},
    ]
    client.ads.results.upload(rows)
    ok(stub.body() == {"rows": rows}, "ads.results.upload sends ad rows as they are")
    client.ads.results.put_metric("qualified_leads", main=True)
    ok(stub.body() == {"main": True}, "ads.results.put_metric sends main")

    client.ads.drafts.launch("g-1", confirm_budget_amount=10)
    ok(
        stub.calls[-1].method == "POST" and stub.path() == "/v1/ads/drafts/g-1/launch",
        "ads.drafts.launch POSTs /ads/drafts/{group_id}/launch",
    )
    ok(stub.body() == {"confirm_budget_amount": 10}, "ads.drafts.launch sends the confirmed amount")
    client.ads.drafts.launch("g-1", confirm_budget_amounts={"7": 10, "8": 20})
    ok(
        stub.body() == {"confirm_budget_amounts": {"7": 10, "8": 20}},
        "ads.drafts.launch sends per campaign amounts",
    )

    client.ads.activate(7, 25)
    ok(
        stub.calls[-1].method == "POST" and stub.path() == "/v1/ads/campaigns/7/activate",
        "ads.activate POSTs /ads/campaigns/{id}/activate",
    )
    ok(stub.body() == {"confirm_budget_amount": 25}, "ads.activate sends confirm_budget_amount")

    client.ads.activate("51", 25)
    ok(
        stub.path() == "/v1/ads/campaigns/51/activate",
        "ads.activate takes the id as a string (the API sends ids as strings)",
    )

    client.ads.activate_multi([7, 8], 25)
    ok(
        stub.path() == "/v1/ads/campaigns/activate-multi"
        and stub.body() == {"campaign_ids": [7, 8], "confirm_budget_amount": 25},
        "ads.activate_multi sends campaign_ids and confirm_budget_amount",
    )

    client.ads.drafts.attach_account("g-1", platform="meta", ad_account_id=3)
    ok(
        stub.path() == "/v1/ads/drafts/g-1/account"
        and stub.body() == {"platform": "meta", "ad_account_id": 3},
        "ads.drafts.attach_account POSTs the platform and the ad account",
    )

    client.ads.list(status="active", limit=5)
    ok(
        stub.calls[-1].method == "GET"
        and stub.calls[-1].url.params == httpx.QueryParams({"status": "active", "limit": "5"}),
        "ads.list sends only the given filters",
    )

    for name, call in money_calls(client.ads).items():
        stub.reset(502)
        try:
            call()
        except ServerError:
            pass
        else:
            raise AssertionError(f"FAILED: ads.{name} did not raise on a 502")
        ok(len(stub.calls) == 1, f"ads.{name} after a 502 is sent exactly once")

    stub.reset("drop")
    try:
        client.ads.drafts.launch("g-1", confirm_budget_amount=10)
    except APIConnectionError:
        pass
    else:
        raise AssertionError("FAILED: a lost connection did not raise")
    ok(len(stub.calls) == 1, "ads.drafts.launch after a lost connection is sent exactly once")

    stub.reset(429, 200)
    client.ads.activate(7, 25)
    ok(len(stub.calls) == 2, "ads.activate after a 429 is retried")

    # Ads > Creatives: method, path, query and body; make spends credits.
    stub.reset(200)
    client.ads.creatives.types()
    ok(
        stub.calls[-1].method == "GET" and stub.path() == "/v1/ads/creatives/types",
        "ads.creatives.types GETs /ads/creatives/types",
    )
    stub.reset(202)
    result = client.ads.creatives.make(ad_type="testimonial", brief="Quote: fake")
    ok(
        stub.calls[-1].method == "POST"
        and stub.path() == "/v1/ads/creatives"
        and stub.body() == {"ad_type": "testimonial", "brief": "Quote: fake"}
        and result == {"data": {"ok": True}},
        "ads.creatives.make POSTs ad_type and brief (example_id left out) and reads the 202",
    )
    client.ads.creatives.make(ad_type="offer", example_id="offer-1")
    ok(
        stub.body() == {"ad_type": "offer", "example_id": "offer-1"},
        "ads.creatives.make sends example_id when given",
    )
    stub.reset(200)
    client.ads.creatives.list(batch_id="b-1", limit=60, before="2026-12-01T10:00:00Z")
    ok(
        stub.calls[-1].method == "GET"
        and stub.calls[-1].url.path == "/v1/ads/creatives"
        and stub.calls[-1].url.params
        == httpx.QueryParams({"batch_id": "b-1", "limit": "60", "before": "2026-12-01T10:00:00Z"}),
        "ads.creatives.list sends batch_id, limit and before",
    )
    client.ads.creatives.list()
    ok(stub.calls[-1].url.query == b"", "ads.creatives.list without filters sends no query")
    client.ads.creatives.get("c 1/x")
    ok(
        stub.calls[-1].method == "GET" and stub.path() == "/v1/ads/creatives/c%201%2Fx",
        "ads.creatives.get GETs /ads/creatives/{id} with the id encoded",
    )
    client.ads.creatives.delete("c-1")
    ok(
        stub.calls[-1].method == "DELETE"
        and stub.path() == "/v1/ads/creatives/c-1"
        and stub.calls[-1].content == b"",
        "ads.creatives.delete DELETEs /ads/creatives/{id}",
    )
    stub.reset("drop")
    try:
        client.ads.creatives.make(ad_type="testimonial")
    except APIConnectionError:
        pass
    else:
        raise AssertionError("FAILED: a lost connection did not raise")
    ok(len(stub.calls) == 1, "ads.creatives.make after a lost connection is sent exactly once")
    stub.reset(429, 202)
    client.ads.creatives.make(ad_type="testimonial")
    ok(len(stub.calls) == 2, "ads.creatives.make after a 429 is retried")
    stub.reset(502, 200)
    client.ads.creatives.list(batch_id="b-1")
    ok(len(stub.calls) == 2, "ads.creatives.list (a read) after a 502 is retried")

    # Parity calls: method, path, query and body.
    stub.reset(200)
    client.ads.objects.tree(3, from_="2026-10-01", to="2026-10-31", status=["active", "paused"], limit=10)
    ok(
        stub.calls[-1].method == "GET"
        and stub.calls[-1].url.path == "/v1/ads/accounts/3/tree"
        and stub.calls[-1].url.params
        == httpx.QueryParams({"from": "2026-10-01", "to": "2026-10-31", "status": "active,paused", "limit": "10"}),
        "ads.objects.tree sends from/to and a comma status list",
    )
    client.ads.objects.update(3, "ad_set", "238", name="Autumn", end_at=None)
    ok(
        stub.calls[-1].method == "PATCH"
        and stub.path() == "/v1/ads/accounts/3/objects/ad_set/238"
        and stub.body() == {"name": "Autumn", "end_at": None},
        "ads.objects.update sends end_at=None as null",
    )
    client.ads.objects.set_status(3, "ad", "77", status="paused")
    ok(
        stub.calls[-1].method == "PUT"
        and stub.path() == "/v1/ads/accounts/3/objects/ad/77/status"
        and stub.body() == {"status": "paused"},
        "ads.objects.set_status PUTs the status (a pause needs no amount)",
    )
    client.ads.audiences.remove_members("aud 1", ad_account_id=3, schema=["email"], rows=[["fake-hash-1"]])
    ok(
        stub.calls[-1].method == "DELETE"
        and stub.path() == "/v1/ads/audiences/aud%201/members"
        and stub.body() == {"ad_account_id": 3, "schema": ["email"], "rows": [["fake-hash-1"]]},
        "ads.audiences.remove_members sends DELETE with a body",
    )
    client.ads.audiences.add_members("aud 1", ad_account_id=3, schema=["email"], rows=[["fake-hash-1"]], consent_confirmed=True)
    ok(
        stub.calls[-1].method == "POST"
        and stub.path() == "/v1/ads/audiences/aud%201/members"
        and stub.body() == {"ad_account_id": 3, "schema": ["email"], "rows": [["fake-hash-1"]], "consent_confirmed": True},
        "ads.audiences.add_members sends consent_confirmed",
    )
    client.ads.audiences.create(ad_account_id=3, name="Buyers", kind="customer_list", customer_file_source="user_provided", schema=["email"], rows=[["fake-hash-2"]], consent_confirmed=True)
    ok(
        stub.body() == {"ad_account_id": 3, "name": "Buyers", "kind": "customer_list", "customer_file_source": "user_provided", "schema": ["email"], "rows": [["fake-hash-2"]], "consent_confirmed": True},
        "ads.audiences.create sends the first members with consent_confirmed",
    )
    client.ads.conversions.send_events(ad_account_id=3, destination_id="px1", events=[{"event_name": "Purchase"}])
    ok(
        stub.path() == "/v1/ads/conversions/events"
        and stub.body() == {"ad_account_id": 3, "destination_id": "px1", "events": [{"event_name": "Purchase"}]},
        "ads.conversions.send_events leaves test out when not set",
    )
    client.ads.conversions.send_events(ad_account_id=3, destination_id="px1", events=[{"event_name": "Purchase"}], test=True)
    ok(
        stub.body() == {"ad_account_id": 3, "destination_id": "px1", "events": [{"event_name": "Purchase"}], "test": True},
        "ads.conversions.send_events sends test",
    )
    client.ads.conversions.send_routed(events=[{"event_name": "Purchase", "event_id": "o-1"}])
    ok(
        stub.calls[-1].method == "POST"
        and stub.path() == "/v1/ads/conversions/send"
        and stub.body() == {"events": [{"event_name": "Purchase", "event_id": "o-1"}]},
        "ads.conversions.send_routed sends the events with no ad account and leaves test out",
    )
    client.ads.conversions.send_routed(events=[{"event_name": "Purchase"}], test=True)
    ok(stub.body() == {"events": [{"event_name": "Purchase"}], "test": True}, "ads.conversions.send_routed sends test")
    client.ads.conversions.list_routes()
    ok(
        stub.calls[-1].method == "GET" and stub.path() == "/v1/ads/conversions/routes",
        "ads.conversions.list_routes reads the routes",
    )
    client.ads.conversions.set_route(event_name="Purchase", ad_account_id=3, destination_id="px1")
    ok(
        stub.calls[-1].method == "PUT"
        and stub.path() == "/v1/ads/conversions/routes"
        and stub.body() == {"event_name": "Purchase", "ad_account_id": 3, "destination_id": "px1"},
        "ads.conversions.set_route leaves network_event out when not set",
    )
    client.ads.conversions.set_route(event_name="Purchase", ad_account_id=3, destination_id="px1", network_event="CompletePayment")
    ok(stub.body()["network_event"] == "CompletePayment", "ads.conversions.set_route sends network_event")
    client.ads.conversions.delete_route(42)
    ok(
        stub.calls[-1].method == "DELETE" and stub.path() == "/v1/ads/conversions/routes/42",
        "ads.conversions.delete_route sends DELETE with the route id",
    )
    client.ads.conversions.log(limit=20, before=900)
    ok(
        stub.calls[-1].method == "GET"
        and stub.calls[-1].url.path == "/v1/ads/conversions/log"
        and stub.calls[-1].url.params == httpx.QueryParams({"limit": "20", "before": "900"}),
        "ads.conversions.log sends limit and before in the query",
    )
    client.ads.media.delete("v9", ad_account_id=3, type="video")
    ok(
        stub.calls[-1].method == "DELETE"
        and stub.calls[-1].url.params == httpx.QueryParams({"ad_account_id": "3", "type": "video"})
        and stub.calls[-1].content == b"",
        "ads.media.delete sends ad_account_id and type in the query",
    )
    client.ads.lead_forms.create(
        ad_account_id=3, name="Quote", privacy_policy_url="https://example.com/privacy",
        questions=[{"type": "email"}], thank_you={"title": "Thanks"}, accept_terms=True,
    )
    ok(stub.path() == "/v1/ads/lead-forms" and stub.body()["accept_terms"] is True, "ads.lead_forms.create sends accept_terms")
    client.ads.reach_frequency.create(
        ad_account_id=3, objective="awareness", targeting={"countries": ["NL"]},
        start_at="2026-12-01T00:00:00Z", end_at="2026-12-14T00:00:00Z", reach=200000, frequency_cap=2,
    )
    ok(
        stub.path() == "/v1/ads/reach-frequency"
        and stub.body() == {
            "ad_account_id": 3, "objective": "awareness", "targeting": {"countries": ["NL"]},
            "start_at": "2026-12-01T00:00:00Z", "end_at": "2026-12-14T00:00:00Z",
            "reach": 200000, "frequency_cap": 2,
        },
        "ads.reach_frequency.create sends the prediction fields",
    )
    client.ads.insights.query(ad_account_id=3, level="ad", breakdowns=["country"], from_="2026-10-01")
    ok(
        stub.path() == "/v1/ads/insights"
        and stub.body() == {"ad_account_id": 3, "level": "ad", "breakdowns": ["country"], "from": "2026-10-01"},
        "ads.insights.query sends from_ as from",
    )
    client.ads.accounts.update_settings(3, spend_cap=None, confirm_budget_amount="remove")
    ok(
        stub.path() == "/v1/ads/accounts/3/settings"
        and stub.body() == {"spend_cap": None, "confirm_budget_amount": "remove"},
        "ads.accounts.update_settings removes the cap with an explicit null",
    )
    client.ads.update(7, objective="lead_generation", settings={"lead_form_id": "lf-1"})
    ok(
        stub.calls[-1].method == "PATCH"
        and stub.path() == "/v1/ads/campaigns/7"
        and stub.body() == {"objective": "lead_generation", "settings": {"lead_form_id": "lf-1"}},
        "ads.update sends the objective and settings of a draft",
    )
    client.ads.second_chance(7, ad_ids=[812, 815], daily_amount=10, keep_engagement=True)
    ok(
        stub.calls[-1].method == "POST"
        and stub.path() == "/v1/ads/campaigns/7/second-chance"
        and stub.body() == {"ad_ids": [812, 815], "daily_amount": 10, "keep_engagement": True},
        "ads.second_chance sends the ads and the amount, and leaves start_at and duration_days out",
    )
    client.ads.second_chance(7, ad_ids=[812], daily_amount=12.5, start_at="2026-12-12T08:00:00Z", duration_days=7)
    ok(
        stub.body() == {"ad_ids": [812], "daily_amount": 12.5, "start_at": "2026-12-12T08:00:00Z", "duration_days": 7},
        "ads.second_chance sends start_at and duration_days",
    )

    stub.reset(502, 200)
    client.ads.objects.tree(3)
    ok(len(stub.calls) == 2, "ads.objects.tree (a read) after a 502 is retried")

    stub.reset(502, 200)
    result = client.ads.capabilities()
    ok(
        len(stub.calls) == 2 and result == {"data": {"ok": True}},
        "ads.capabilities (a read) after a 502 is retried",
    )
    client.close()

    print("Ads transport (stubbed, async):")

    async def run_async():
        async_client = AsyncOmniSocials(api_key="omsk_test_x", max_retries=2)
        await async_client._http.aclose()
        async_client._http = httpx.AsyncClient(
            transport=httpx.MockTransport(stub.handler),
            headers=async_client._default_headers(),
        )

        stub.reset(200)
        await async_client.ads.drafts.update("g-1", **DRAFT)
        ok(
            stub.calls[-1].method == "PUT" and stub.path() == "/v1/ads/drafts/g-1",
            "async ads.drafts.update PUTs /ads/drafts/{group_id}",
        )
        without_ads = {k: v for k, v in DRAFT.items() if k != "ads"}
        await async_client.ads.drafts.create(**without_ads, ad_sets=[{"name": "Price", "ads": DRAFT["ads"]}])
        ok(
            stub.body() == {**without_ads, "ad_sets": [{"name": "Price", "ads": DRAFT["ads"]}]},
            "async ads.drafts.create sends ad_sets and no ads",
        )
        await async_client.ads.drafts.update("g-1", **without_ads, ad_sets=[{"key": "k-1", "ads": DRAFT["ads"]}])
        ok(
            stub.body().get("ad_sets") == [{"key": "k-1", "ads": DRAFT["ads"]}] and "ads" not in stub.body(),
            "async ads.drafts.update sends ad_sets",
        )

        for name, call in money_calls(async_client.ads).items():
            stub.reset(502)
            try:
                await call()
            except ServerError:
                pass
            else:
                raise AssertionError(f"FAILED: async ads.{name} did not raise on a 502")
            ok(len(stub.calls) == 1, f"async ads.{name} after a 502 is sent exactly once")

        stub.reset(502, 200)
        await async_client.ads.capabilities()
        ok(len(stub.calls) == 2, "async ads.capabilities after a 502 is retried")

        stub.reset(202)
        await async_client.ads.creatives.make(ad_type="testimonial", brief="Quote: fake")
        ok(
            stub.calls[-1].method == "POST"
            and stub.path() == "/v1/ads/creatives"
            and stub.body() == {"ad_type": "testimonial", "brief": "Quote: fake"},
            "async ads.creatives.make POSTs /ads/creatives",
        )
        stub.reset(429, 202)
        await async_client.ads.creatives.make(ad_type="testimonial")
        ok(len(stub.calls) == 2, "async ads.creatives.make after a 429 is retried")
        stub.reset(200)
        await async_client.ads.creatives.list(batch_id="b-1")
        ok(
            stub.calls[-1].url.path == "/v1/ads/creatives"
            and stub.calls[-1].url.params == httpx.QueryParams({"batch_id": "b-1"}),
            "async ads.creatives.list sends batch_id",
        )
        await async_client.ads.creatives.types()
        ok(stub.path() == "/v1/ads/creatives/types", "async ads.creatives.types GETs the types")
        await async_client.ads.creatives.get("c 1")
        ok(stub.path() == "/v1/ads/creatives/c%201", "async ads.creatives.get encodes the id")
        await async_client.ads.creatives.delete("c-1")
        ok(
            stub.calls[-1].method == "DELETE" and stub.path() == "/v1/ads/creatives/c-1",
            "async ads.creatives.delete DELETEs /ads/creatives/{id}",
        )
        await async_client.aclose()

    asyncio.run(run_async())


# Every method that puts a caller-supplied id into the request path:
# (resource, method, HTTP method, path before the id, path after the id).
ID_PATHS = [
    ("accounts", "get", "GET", "/v1/accounts/", ""),
    ("analytics", "post", "GET", "/v1/analytics/posts/", ""),
    ("feature_requests", "get", "GET", "/v1/feature-requests/", ""),
    ("folders", "update", "PATCH", "/v1/folders/", ""),
    ("folders", "delete", "DELETE", "/v1/folders/", ""),
    ("hashtag_sets", "get", "GET", "/v1/hashtag-sets/", ""),
    ("hashtag_sets", "update", "PATCH", "/v1/hashtag-sets/", ""),
    ("hashtag_sets", "delete", "DELETE", "/v1/hashtag-sets/", ""),
    ("saved_texts", "get", "GET", "/v1/saved-texts/", ""),
    ("saved_texts", "update", "PATCH", "/v1/saved-texts/", ""),
    ("saved_texts", "delete", "DELETE", "/v1/saved-texts/", ""),
    ("calendar_notes", "get", "GET", "/v1/calendar/notes/", ""),
    ("calendar_notes", "update", "PATCH", "/v1/calendar/notes/", ""),
    ("calendar_notes", "delete", "DELETE", "/v1/calendar/notes/", ""),
    ("media", "get", "GET", "/v1/media/", ""),
    ("media", "update", "PATCH", "/v1/media/", ""),
    ("media", "delete", "DELETE", "/v1/media/", ""),
    ("tags", "update", "PATCH", "/v1/tags/", ""),
    ("tags", "delete", "DELETE", "/v1/tags/", ""),
    ("webhooks", "get", "GET", "/v1/webhooks/", ""),
    ("webhooks", "update", "PATCH", "/v1/webhooks/", ""),
    ("webhooks", "delete", "DELETE", "/v1/webhooks/", ""),
    ("webhooks", "rotate_secret", "POST", "/v1/webhooks/", "/rotate-secret"),
    ("posts", "get", "GET", "/v1/posts/", ""),
    ("posts", "update", "PATCH", "/v1/posts/", ""),
    ("posts", "delete", "DELETE", "/v1/posts/", ""),
    ("posts", "publish", "POST", "/v1/posts/", "/publish"),
    ("posts", "retry", "POST", "/v1/posts/", "/retry"),
    ("posts", "approve", "POST", "/v1/posts/", "/approve"),
    ("posts", "reject", "POST", "/v1/posts/", "/reject"),
    ("posts", "get_approval", "GET", "/v1/posts/", "/approval"),
    ("automations", "get", "GET", "/v1/automations/", ""),
    ("automations", "update", "PATCH", "/v1/automations/", ""),
    ("automations", "delete", "DELETE", "/v1/automations/", ""),
    ("automations", "list_events", "GET", "/v1/automations/", "/events"),
    ("automations", "results", "GET", "/v1/automations/", "/results"),
    ("inbox", "mark_read", "POST", "/v1/inbox/conversations/", "/read"),
]

# An id an integrator might pass on from its own users. Unencoded, "/" adds
# segments, ".." climbs out of /posts and "#" cuts off the rest of the path:
# posts.publish(HOSTILE_ID) would POST /webhooks/wh_fake/rotate-secret.
HOSTILE_ID = "../webhooks/wh_fake/rotate-secret#"
HOSTILE_SEGMENT = "..%2Fwebhooks%2Fwh_fake%2Frotate-secret%23"


def check_path_segments():
    print("Path segments (stubbed, sync):")
    stub = StubAPI()
    client = OmniSocials(api_key="omsk_test_x", max_retries=0)
    client._http.close()
    client._http = httpx.Client(
        transport=httpx.MockTransport(stub.handler), headers=client._default_headers()
    )

    for resource, name, verb, before, after in ID_PATHS:
        getattr(getattr(client, resource), name)(HOSTILE_ID)
        sent = stub.calls[-1]
        ok(
            sent.method == verb
            and stub.path() == f"{before}{HOSTILE_SEGMENT}{after}"
            and sent.url.query == b"",
            f"{resource}.{name} keeps a hostile id inside one segment of {before}{{id}}{after}",
        )

    for value, encoded in (("a b", "a%20b"), ("x?y=1", "x%3Fy%3D1"), ("50%", "50%25"), (42, "42")):
        client.posts.get(value)
        ok(stub.path() == f"/v1/posts/{encoded}", f"posts.get({value!r}) sends /posts/{encoded}")

    for bad in ("", ".", ".."):
        before = len(stub.calls)
        for call in (
            lambda: client.posts.delete(bad),
            lambda: client.webhooks.rotate_secret(bad),
            lambda: client.inbox.mark_read(bad),
            lambda: client.ads.get(bad),
            lambda: client.ads.creatives.get(bad),
            lambda: client.ads.creatives.delete(bad),
        ):
            try:
                call()
            except ValueError:
                pass
            else:
                raise AssertionError(f"FAILED: an id of {bad!r} was not refused")
        ok(len(stub.calls) == before, f"an id of {bad!r} raises ValueError and sends nothing")
    client.close()

    print("Path segments (stubbed, async):")

    async def run_async():
        async_client = AsyncOmniSocials(api_key="omsk_test_x", max_retries=0)
        await async_client._http.aclose()
        async_client._http = httpx.AsyncClient(
            transport=httpx.MockTransport(stub.handler),
            headers=async_client._default_headers(),
        )
        for resource, name, verb, before, after in ID_PATHS:
            await getattr(getattr(async_client, resource), name)(HOSTILE_ID)
            ok(
                stub.calls[-1].method == verb
                and stub.path() == f"{before}{HOSTILE_SEGMENT}{after}",
                f"async {resource}.{name} keeps a hostile id inside one segment",
            )
        sent = len(stub.calls)
        try:
            await async_client.posts.publish("..")
        except ValueError:
            pass
        else:
            raise AssertionError("FAILED: async posts.publish('..') was not refused")
        ok(len(stub.calls) == sent, "async posts.publish('..') raises ValueError and sends nothing")
        await async_client.aclose()

    asyncio.run(run_async())


def check_inbox_reply_mention():
    print("Inbox reply mention_author (stubbed, sync and async):")

    def answer(request):
        stub_calls.append(request)
        return httpx.Response(
            200,
            json={
                "data": {"id": "104970664", "text": "Jamie Rivera Thanks!"},
                "mention": {
                    "status": "tagged",
                    "name": "Jamie Rivera",
                    "message": "Facebook shows the name as a clickable tag.",
                },
            },
        )

    stub_calls = []
    client = OmniSocials(api_key="omsk_test_x", max_retries=0)
    client._http.close()
    client._http = httpx.Client(
        transport=httpx.MockTransport(answer), headers=client._default_headers()
    )
    result = client.inbox.reply(
        "fb_comment_1_2", "Thanks!", message_id="104970331", mention_author=True
    )
    ok(
        stub_calls[-1].method == "POST"
        and stub_calls[-1].url.raw_path.decode() == "/v1/inbox/conversations/fb_comment_1_2/reply"
        and json.loads(stub_calls[-1].content)
        == {"text": "Thanks!", "message_id": "104970331", "mention_author": True},
        "inbox.reply sends mention_author",
    )
    ok(result["mention"]["status"] == "tagged", "inbox.reply returns mention")
    client.inbox.reply("fb_comment_1_2", "Thanks!")
    ok(
        "mention_author" not in json.loads(stub_calls[-1].content),
        "inbox.reply leaves mention_author out when not given",
    )
    client.close()

    async def run_async():
        async_client = AsyncOmniSocials(api_key="omsk_test_x", max_retries=0)
        await async_client._http.aclose()
        async_client._http = httpx.AsyncClient(
            transport=httpx.MockTransport(answer),
            headers=async_client._default_headers(),
        )
        res = await async_client.inbox.reply(
            "fb_comment_1_2", "Thanks!", mention_author=True
        )
        ok(
            json.loads(stub_calls[-1].content) == {"text": "Thanks!", "mention_author": True}
            and res["mention"]["name"] == "Jamie Rivera",
            "async inbox.reply sends mention_author and returns mention",
        )
        await async_client.aclose()

    asyncio.run(run_async())


def check_automation_results():
    print("Automation results, events filter, story and DM link button (stubbed, sync and async):")

    def answer(request):
        stub_calls.append(request)
        return httpx.Response(
            200,
            json={
                "data": {
                    "period": "7d",
                    "unit": "day",
                    "time_zone": "Europe/Amsterdam",
                    "steps": {"commented": 40, "got_dm": 36, "clicked": 12},
                    "comments": 52,
                    "not_sent": [],
                    "series": [
                        {
                            "day": "2026-11-23",
                            "sent": 6,
                            "clicked": 2,
                            "commented": 7,
                            "answered": 1,
                            "not_sent": 1,
                            "tapped": 0,
                            "got_link": 0,
                            "follow_ups": 0,
                        }
                    ],
                    "posts": [
                        {
                            "post_id": "88123",
                            "day": "2026-11-23",
                            "platform": "instagram",
                            "kind": "reel",
                            "title": "Comment GUIDE",
                            "thumbnail": None,
                        }
                    ],
                }
            },
        )

    stub_calls = []
    client = OmniSocials(api_key="omsk_test_x", max_retries=0)
    client._http.close()
    client._http = httpx.Client(
        transport=httpx.MockTransport(answer), headers=client._default_headers()
    )
    res = client.automations.results("318", period="7d", time_zone="Europe/Amsterdam")
    sent = stub_calls[-1]
    ok(
        sent.method == "GET"
        and sent.url.raw_path.decode().split("?")[0] == "/v1/automations/318/results"
        and dict(sent.url.params) == {"period": "7d", "time_zone": "Europe/Amsterdam"}
        and res["data"]["steps"]["clicked"] == 12
        and res["data"]["series"][0]["not_sent"] == 1
        and res["data"]["posts"][0]["post_id"] == "88123",
        "automations.results sends period and time_zone (series counts and posts come back)",
    )
    client.automations.results("a/b")
    ok(
        stub_calls[-1].url.raw_path.decode() == "/v1/automations/a%2Fb/results",
        "automations.results encodes the id and sends no query when none is given",
    )
    client.automations.list_events("318", filter="answered", outcome="sent")
    ok(
        stub_calls[-1].url.raw_path.decode().split("?")[0] == "/v1/automations/318/events"
        and dict(stub_calls[-1].url.params) == {"outcome": "sent", "filter": "answered"},
        "automations.list_events sends filter",
    )
    client.automations.list_events("318")
    ok("filter" not in stub_calls[-1].url.params, "list_events leaves filter out when not given")
    client.automations.list_events("318", outcome="not_sent")
    ok(
        dict(stub_calls[-1].url.params) == {"outcome": "not_sent"},
        "automations.list_events sends outcome not_sent",
    )
    client.automations.event_story("318", "5521")
    ok(
        stub_calls[-1].method == "GET"
        and stub_calls[-1].url.raw_path.decode() == "/v1/automations/318/events/5521/story",
        "automations.event_story sends GET /automations/{id}/events/{event_id}/story",
    )
    client.automations.event_story("a/b", "c/d")
    ok(
        stub_calls[-1].url.raw_path.decode() == "/v1/automations/a%2Fb/events/c%2Fd/story",
        "automations.event_story encodes both ids",
    )
    before = len(stub_calls)
    for bad in ("", ".", ".."):
        for call in (
            lambda: client.automations.event_story(bad, "5521"),
            lambda: client.automations.event_story("318", bad),
        ):
            try:
                call()
            except ValueError:
                pass
            else:
                raise AssertionError(f"FAILED: event_story with an id of {bad!r} was not refused")
    ok(len(stub_calls) == before, "event_story refuses an empty, '.' or '..' id and sends nothing")
    button = {"title": "Get the guide", "url": "https://example.com/guide"}
    client.automations.create(
        post_id="1024",
        trigger={"keywords": ["guide"]},
        actions={"dm": {"text": "Here is the guide", "button": button}},
    )
    ok(
        json.loads(stub_calls[-1].content)["actions"]["dm"]
        == {"text": "Here is the guide", "button": button},
        "automations.create sends actions.dm.button",
    )
    client.automations.update("318", actions={"dm": {"text": "Here is the guide", "button": None}})
    ok(
        json.loads(stub_calls[-1].content)["actions"]["dm"]
        == {"text": "Here is the guide", "button": None},
        "automations.update keeps dm.button None as JSON null",
    )
    client.close()

    async def run_async():
        async_client = AsyncOmniSocials(api_key="omsk_test_x", max_retries=0)
        await async_client._http.aclose()
        async_client._http = httpx.AsyncClient(
            transport=httpx.MockTransport(answer),
            headers=async_client._default_headers(),
        )
        res = await async_client.automations.results("318", period="all")
        ok(
            stub_calls[-1].url.raw_path.decode() == "/v1/automations/318/results?period=all"
            and res["data"]["series"][0]["day"] == "2026-11-23",
            "async automations.results sends period",
        )
        await async_client.automations.list_events("318", filter="clicked")
        ok(
            stub_calls[-1].url.params.get("filter") == "clicked",
            "async automations.list_events sends filter",
        )
        await async_client.automations.list_events("318", outcome="not_sent")
        ok(
            stub_calls[-1].url.params.get("outcome") == "not_sent",
            "async automations.list_events sends outcome not_sent",
        )
        await async_client.automations.event_story("a/b", "5521")
        ok(
            stub_calls[-1].url.raw_path.decode() == "/v1/automations/a%2Fb/events/5521/story",
            "async automations.event_story encodes both ids",
        )
        try:
            await async_client.automations.event_story("318", "..")
        except ValueError:
            pass
        else:
            raise AssertionError("FAILED: async event_story with an id of '..' was not refused")
        await async_client.aclose()

    asyncio.run(run_async())


def build_signature(secret, timestamp, raw_body):
    """Mirror backend/services/webhooks/webhookDispatcher.js signPayload():
    HMAC-SHA256 hex over `${timestamp}.${rawBody}`, header `t=<ts>,v1=<hex>`.
    """
    signed_value = f"{timestamp}.{raw_body}".encode("utf-8")
    digest = hmac.new(secret.encode("utf-8"), signed_value, hashlib.sha256).hexdigest()
    return f"t={timestamp},v1={digest}"


def check_webhook_verification():
    print("Webhook verification:")
    secret = "whsec_test_secret_abc123"
    event = {
        "id": "e7c9a1b2-3d4e-5f6a-7b8c-9d0e1f2a3b4c",
        "type": "post.published",
        "created_at": "2026-07-14T10:00:05Z",
        "data": {"post_id": "123", "status": "posted"},
    }
    raw_body = json.dumps(event)
    timestamp = int(time.time())
    signature = build_signature(secret, timestamp, raw_body)

    parsed = verify_webhook_signature(raw_body, signature, secret)
    ok(parsed == event, "valid signature verifies and returns the parsed event (str)")

    parsed_bytes = verify_webhook_signature(raw_body.encode("utf-8"), signature, secret)
    ok(parsed_bytes == event, "valid signature verifies with bytes payload")

    rejected = {
        "id": "e7c9a1b2-3d4e-5f6a-7b8c-9d0e1f2a3b4d",
        "type": "post.rejected",
        "created_at": "2026-10-02T09:00:05.000Z",
        "data": {
            "post_id": "123456",
            "workspace_id": 789,
            "status": "rejected",
            "targets": [],
            "approval": {
                "status": "rejected",
                "decided_by": "c4a09e1d",
                "reason": "Wrong product photo",
            },
        },
    }
    rejected_body = json.dumps(rejected)
    parsed_rejected = verify_webhook_signature(
        rejected_body, build_signature(secret, timestamp, rejected_body), secret
    )
    ok(
        parsed_rejected["type"] == "post.rejected"
        and parsed_rejected["data"]["approval"] == rejected["data"]["approval"],
        "post.rejected event keeps its approval object",
    )

    ad_event = {
        "id": "b1f2c3d4-5e6f-7a8b-9c0d-1e2f3a4b5c6d",
        "type": "ad.status_changed",
        "created_at": "2026-07-13T10:00:05Z",
        "data": {
            "campaign_id": 42,
            "workspace_id": "456",
            "name": "Boost: Summer launch post",
            "platform": "meta",
            "campaign_type": "boost",
            "status": "active",
            "previous_status": "pending_review",
            "external_campaign_id": "23851234567890123",
            "budget": {"type": "daily", "amount": 10, "currency": "EUR"},
        },
    }
    ad_body = json.dumps(ad_event)
    parsed_ad = verify_webhook_signature(
        ad_body, build_signature(secret, timestamp, ad_body), secret
    )
    ok(
        parsed_ad["type"] == "ad.status_changed" and parsed_ad["data"] == ad_event["data"],
        "ad.status_changed event verifies and keeps its campaign data",
    )

    tampered = raw_body.replace("posted", "hacked")
    try:
        verify_webhook_signature(tampered, signature, secret)
    except WebhookVerificationError:
        ok(True, "tampered body raises WebhookVerificationError")
    else:
        raise AssertionError("FAILED: tampered body did not raise")

    stale_ts = int(time.time()) - 3600
    stale_signature = build_signature(secret, stale_ts, raw_body)
    try:
        verify_webhook_signature(raw_body, stale_signature, secret)
    except WebhookVerificationError:
        ok(True, "stale timestamp (1h old) raises WebhookVerificationError")
    else:
        raise AssertionError("FAILED: stale timestamp did not raise")

    parsed_stale = verify_webhook_signature(
        raw_body, stale_signature, secret, tolerance=None
    )
    ok(parsed_stale == event, "tolerance=None skips the timestamp check")

    # Secret rotation: for 24 hours a delivery also carries
    # X-OmniSocials-Signature-Previous, the same scheme signed with the OLD
    # secret. The new secret fails on it; the old secret verifies it.
    old_secret = "whsec_test_old_secret"
    previous_header = build_signature(old_secret, timestamp, raw_body)
    try:
        verify_webhook_signature(raw_body, previous_header, secret)
    except WebhookVerificationError:
        ok(True, "the new secret does not verify the Previous header")
    else:
        raise AssertionError("FAILED: the new secret verified the Previous header")
    ok(
        verify_webhook_signature(raw_body, previous_header, old_secret) == event,
        "the Previous header verifies with the old secret",
    )

    try:
        verify_webhook_signature(raw_body, signature, "wrong_secret")
    except WebhookVerificationError:
        ok(True, "wrong secret raises WebhookVerificationError")
    else:
        raise AssertionError("FAILED: wrong secret did not raise")

    for bad_header in ("", "v1=abc", f"t={timestamp}", "t=notanint,v1=abc", None):
        try:
            verify_webhook_signature(raw_body, bad_header, secret)
        except WebhookVerificationError:
            ok(True, f"malformed header {bad_header!r} raises")
        else:
            raise AssertionError(f"FAILED: malformed header {bad_header!r} did not raise")


POST_RESULTS = json.loads(
    r'''{"data":{"post_id":"42","platforms":{"instagram":{"platform":"instagram","platform_post_id":"ig1","metrics":{"views":1000,"likes":40,"comments":5,"shares":3},"thread_parts":1,"collected_at":"2026-12-02T09:00:00Z"},"facebook":{"platform":"facebook","platform_post_id":"fb1","metrics":{"likes":12},"thread_parts":1,"collected_at":"2026-12-01T11:00:09Z"}},"post":{"id":"42","type":"reel","text":"Five layouts for a calm feed","picture":"https://cdn.example.com/cover.jpg","video":true,"video_url":null,"channels":["instagram","facebook"],"published_at":"2026-12-01T09:00:00.000Z","app_url":"https://app.omnisocials.com/posts/42","post_urls":{"instagram":"https://www.instagram.com/reel/abc/"}},"totals":{"views":1000,"likes":52,"comments":5,"shares":3,"engagements":60,"engagement_rate":4.8},"platform_totals":{"instagram":{"views":1000,"likes":40,"comments":5,"shares":3,"engagements":48,"engagement_rate":4.8},"facebook":{"views":0,"likes":12,"comments":0,"shares":0,"engagements":12,"engagement_rate":0}},"blocked_platforms":["facebook"],"checks":2,"last_checked_at":"2026-12-02T09:00:00.000Z","series":[{"checked_at":"2026-12-01T11:00:09.000Z","views":800,"likes":42,"comments":4,"shares":0,"engagements":46,"engagement_rate":4.25,"platforms":{"instagram":{"views":800,"likes":30,"comments":4,"shares":0,"engagements":34},"facebook":{"views":0,"likes":12,"comments":0,"shares":0,"engagements":12}}},{"checked_at":"2026-12-02T09:00:00.000Z","views":1000,"likes":52,"comments":5,"shares":3,"engagements":60,"engagement_rate":4.8,"platforms":{"instagram":{"views":1000,"likes":40,"comments":5,"shares":3,"engagements":48},"facebook":{"views":0,"likes":12,"comments":0,"shares":0,"engagements":12}}}]}}'''
)


def check_post_results():
    """GET /analytics/posts/{id} since 2026-12-05: the post page's numbers
    (post, totals, platform_totals, blocked_platforms, checks,
    last_checked_at, series) come back next to platforms, untouched."""
    print("One post's numbers (stubbed, sync and async):")
    calls = []

    def handler(request):
        calls.append(request)
        return httpx.Response(200, json=POST_RESULTS)

    client = OmniSocials(api_key="omsk_test_x", max_retries=0)
    client._http.close()
    client._http = httpx.Client(transport=httpx.MockTransport(handler), headers=client._default_headers())
    res = client.analytics.post("42")
    ok(calls[-1].method == "GET" and calls[-1].url.raw_path.decode() == "/v1/analytics/posts/42", "analytics.post GETs /analytics/posts/42")
    d = res["data"]
    ok(d == POST_RESULTS["data"], "analytics.post returns the answer untouched")
    ok(d["post"]["text"] == "Five layouts for a calm feed" and d["post"]["video_url"] is None, "analytics.post carries the post")
    ok(d["totals"]["views"] == 1000 and d["totals"]["engagement_rate"] == 4.8, "analytics.post carries the totals")
    ok(d["blocked_platforms"] == ["facebook"] and d["checks"] == 2, "analytics.post carries blocked_platforms and checks")
    last = {k: v for k, v in d["series"][-1].items() if k not in ("checked_at", "platforms")}
    ok(last == d["totals"], "the last check equals the totals")
    client.close()

    async def run_async():
        async_client = AsyncOmniSocials(api_key="omsk_test_x", max_retries=0)
        await async_client._http.aclose()
        async_client._http = httpx.AsyncClient(transport=httpx.MockTransport(handler), headers=async_client._default_headers())
        res = await async_client.analytics.post("42")
        ok(res["data"]["series"][0]["platforms"]["instagram"]["likes"] == 30, "async analytics.post carries the series per channel")
        await async_client.aclose()

    asyncio.run(run_async())


def check_no_double_post():
    """posts.create, create_and_publish and publish send one Idempotency-Key on
    every attempt, so a retry after a timeout gets the answer of the first
    attempt and a slow post is never sent out twice."""
    print("A slow post is never sent out twice (stubbed, sync and async):")
    done = httpx.Response(201, json={"data": {"id": "9001", "status": "scheduled"}})

    def failed(status, code, headers=None):
        return httpx.Response(status, json={"error": {"code": code, "message": code}}, headers=headers)

    running = failed(409, "idempotency_in_progress", {"Retry-After": "5"})
    keys = []
    waits = []
    answers = []

    def script(*list_):
        """Answer the next requests with these; the last one repeats."""
        keys.clear()
        waits.clear()
        answers[:] = list_

    def handler(request):
        keys.append(request.headers.get("Idempotency-Key"))
        answer = answers.pop(0) if len(answers) > 1 else answers[0]
        if answer == "lost":
            raise httpx.ReadTimeout("no answer in time", request=request)
        return httpx.Response(answer.status_code, content=answer.content, headers=answer.headers)

    async def fake_sleep(seconds):
        waits.append(seconds)

    def is_uuid4(value):
        try:
            return uuid.UUID(value).version == 4 and str(uuid.UUID(value)) == value
        except (AttributeError, TypeError, ValueError):
            return False

    def scenario(label, call):
        """``call(name)`` runs one post call and returns its answer or error."""
        for name in ("create", "create_and_publish", "publish"):
            script("lost", failed(503, "storage_unavailable"), done)
            result = call(name)
            ok(result == done.json(), f"{label}posts.{name} succeeds after a timeout and a 503")
            ok(is_uuid4(keys[0]), f"{label}posts.{name} sends an Idempotency-Key")
            ok(len(keys) == 3 and len(set(keys)) == 1, f"{label}posts.{name} sends the same key on every attempt")
            first_key = keys[0]
            script(done)
            call(name)
            ok(keys[0] != first_key, f"{label}the next posts.{name} gets its own key")

            # The first attempt still runs: asking for its answer is no retry.
            script("lost", running, running, running, running, done)
            ok(call(name) == done.json(), f"{label}posts.{name} gets the answer of the first attempt")
            ok(waits[1:] == [5.0] * 4 and len(set(keys)) == 1, f"{label}posts.{name} waits as long as Retry-After says")

            script("lost", running)
            err = call(name)
            ok(
                isinstance(err, APIError) and err.code == "idempotency_in_progress" and sum(waits[1:]) == 120,
                f"{label}posts.{name} raises the 409 after two minutes",
            )

            # The post can be saved when a 500 comes back, and the API keeps no key for it.
            script(failed(500, "internal_error"))
            ok(isinstance(call(name), ServerError) and len(keys) == 1, f"{label}posts.{name} is not sent again after a 500")
            script(failed(409, "media_processing", {"Retry-After": "5"}))
            err = call(name)
            ok(err.code == "media_processing" and len(keys) == 1, f"{label}another 409 on posts.{name} is not sent again")

        # Every other call stays as it was: no key, and a 500 is retried.
        script(failed(500, "internal_error"), done)
        call("update")
        ok(keys == [None, None], f"{label}posts.update sends no key and is retried after a 500")

    def run(posts, name):
        if name == "publish":
            return posts.publish("9001")
        if name == "update":
            return posts.update("9001", content="Hello again")
        return getattr(posts, name)(content="Hello", channels=["instagram"])

    client = OmniSocials(api_key="omsk_test_x", max_retries=2)
    client._http.close()
    client._http = httpx.Client(transport=httpx.MockTransport(handler), headers=client._default_headers())

    def call_sync(name):
        try:
            return run(client.posts, name)
        except OmniSocialsError as err:
            return err

    with mock.patch.object(time, "sleep", waits.append):
        scenario("", call_sync)
    client.close()

    def call_async(name):
        async def one():
            async_client = AsyncOmniSocials(api_key="omsk_test_x", max_retries=2)
            await async_client._http.aclose()
            async_client._http = httpx.AsyncClient(
                transport=httpx.MockTransport(handler), headers=async_client._default_headers()
            )
            try:
                return await run(async_client.posts, name)
            except OmniSocialsError as err:
                return err
            finally:
                await async_client.aclose()

        return asyncio.run(one())

    with mock.patch.object(asyncio, "sleep", fake_sleep):
        scenario("async ", call_async)


if __name__ == "__main__":
    check_client_surface()
    check_construction_guards()
    check_tags_transport()
    check_saved_texts_transport()
    check_calendar_notes_transport()
    check_approval_transport()
    check_feature_requests_transport()
    check_ads_transport()
    check_x_statistics_transport()
    check_path_segments()
    check_inbox_reply_mention()
    check_automation_results()
    check_post_results()
    check_no_double_post()
    check_webhook_verification()
    print(f"\nAll {CHECKS} checks passed.")
