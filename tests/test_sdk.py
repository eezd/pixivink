"""Offline behavior tests for PixivInk's client helpers."""

from __future__ import annotations

import asyncio
import json
import threading
from email.utils import formatdate
from unittest.mock import Mock, call, patch

import pytest
import requests

from pixivink import (
    ApiResponse,
    AppPixivAPI,
    AsyncAppPixivAPI,
    PixivError,
    RequestPolicy,
    parse_novel,
)
from pixivink.models import NovelComments


def response(status=200, body=None, **headers):
    result = requests.Response()
    result.status_code = status
    result.headers.update(headers)
    result._content = body if isinstance(body, bytes) else json.dumps(body).encode()
    result._content_consumed = True
    return result


def token(**kwargs):
    return response(
        body={
            "response": dict(
                user={"id": 7}, access_token="new", refresh_token="next", **kwargs
            )
        }
    )


def client(**policy):
    with patch("cloudscraper.create_scraper"):
        api = AppPixivAPI(policy=RequestPolicy(**policy), timeout=12)
    api.set_auth("old", "refresh")
    return api


@pytest.mark.parametrize(
    "kwargs",
    [
        dict(min_interval=-1),
        dict(max_retries=1.1),
        dict(max_retries=-1),
        dict(backoff=float("nan")),
        dict(max_delay=float("inf")),
        dict(auto_refresh="yes"),
    ],
)
def test_policy_rejects_invalid_settings(kwargs):
    with pytest.raises(ValueError):
        RequestPolicy(**kwargs)


def test_clock_applies_to_attempts_and_auth():
    api = client(min_interval=2, max_retries=1, backoff=0)
    api.requests.post.return_value = token()
    api.requests.get.side_effect = [response(503), response(body={})]
    with patch("pixivink.policy.time") as clock:
        clock.monotonic.side_effect = [1, 1, 1.25, 3, 3.5, 5]
        api.auth()
        api.illust_ranking()
        assert clock.sleep.call_args_list == [call(1.75), call(1.5)]
    assert api.requests.get.call_args.kwargs["timeout"] == 12
    assert "policy" not in api.requests.get.call_args.kwargs


@pytest.mark.parametrize("status", [429, 500, 502, 503, 504])
def test_retry_closes_failed_response_before_backoff(status):
    api = client(max_retries=3, backoff=2, max_delay=5)
    failed = response(status, **{"Retry-After": "3"})
    failed.close = Mock()
    api.requests.get.side_effect = [
        failed,
        requests.Timeout(),
        requests.ConnectionError(),
        response(body={"ok": True}),
    ]
    with patch("pixivink.api.time.sleep") as sleep:
        assert api.illust_ranking().ok
        assert sleep.call_args_list == [call(3), call(4), call(5)]
    failed.close.assert_called_once()


def test_retry_after_date_and_upper_bound():
    policy = RequestPolicy(max_delay=10)
    with patch("pixivink.policy.time.time", return_value=100):
        assert policy.retry_delay(0, formatdate(105, usegmt=True)) == 5
        assert policy.retry_delay(1, "bad") == 2
    api = client(max_retries=2, max_delay=1)
    api.requests.get.return_value = response(429, **{"Retry-After": "120"})
    with pytest.raises(PixivError, match="Rate Limit"):
        api.illust_ranking()
    assert api.requests.get.call_count == 1


def test_retry_exhaustion_preserves_cause_and_status():
    api = client(max_retries=1, backoff=0)
    api.requests.get.side_effect = [requests.Timeout(), requests.Timeout()]
    with pytest.raises(PixivError) as error:
        api.illust_ranking()
    assert isinstance(error.value.__cause__, requests.Timeout)
    assert api.requests.get.call_count == 2
    api.requests.get.side_effect = [response(500), response(503)]
    with pytest.raises(PixivError) as error:
        api.illust_ranking()
    assert error.value.status_code == 503


@pytest.mark.parametrize(
    "failure",
    [
        response(400),
        response(403),
        response(404),
        requests.exceptions.SSLError(),
        response(200, {"error": {"message": "Rate Limit"}}),
    ],
)
def test_get_non_retryable(failure):
    api = client(max_retries=2, auto_refresh=True)
    api.requests.get.side_effect = [failure]
    with pytest.raises(PixivError):
        api.illust_ranking()
    assert api.requests.get.call_count == 1
    api.requests.post.assert_not_called()


@pytest.mark.parametrize("status", [401, 429, 503])
def test_never_replay_writes_or_login(status):
    api = client(max_retries=2, auto_refresh=True)
    api.requests.post.return_value = response(status)
    for operation in (lambda: api.illust_bookmark_add(7), api.auth):
        with pytest.raises(PixivError):
            operation()
    assert api.requests.post.call_count == 2
    api.requests.delete.return_value = response(status)
    api.requests_call("DELETE", "https://example.invalid")
    api.requests.delete.assert_called_once()


def test_disabled_policy_does_not_retry_or_refresh():
    api = client()
    api.set_auth("old", "refresh", expires_in=0)
    api.requests.get.side_effect = [response(401), response(503)]
    for status in (401, 503):
        with pytest.raises(PixivError) as error:
            api.illust_ranking()
        assert error.value.status_code == status
    api.requests.post.assert_not_called()


def test_automatic_refresh_one_replay_only():
    api = client(auto_refresh=True)
    api.requests.get.side_effect = [response(401), response(401)]
    api.requests.post.return_value = token()
    with pytest.raises(PixivError) as error:
        api.illust_ranking()
    assert error.value.status_code == 401
    api.requests.post.assert_called_once()
    assert api.refresh_token == "next"
    assert [
        c.kwargs["headers"]["Authorization"] for c in api.requests.get.call_args_list
    ] == ["Bearer old", "Bearer new"]


def test_expires_in_and_expired_write():
    api = client(auto_refresh=True)
    api.requests.post.side_effect = [
        token(expires_in="5"),
        token(expires_in=10),
        response(204),
    ]
    api.requests.get.return_value = response(body={})
    with patch("pixivink.api.time.monotonic", return_value=10) as clock:
        api.auth()
        clock.return_value = 14
        api.illust_ranking()
        assert api.requests.post.call_count == 1
        clock.return_value = 15
        api.illust_bookmark_add(7)
    first, refresh, write = api.requests.post.call_args_list
    assert first.kwargs["data"]["refresh_token"] == "refresh"
    assert refresh.kwargs["data"]["refresh_token"] == "next"
    assert write.args[0].endswith("/bookmark/add")


def test_write_refreshes_if_token_expires_during_pacing():
    api = client(auto_refresh=True, min_interval=5)
    now = 100.0
    sent = []

    def sleep(seconds):
        nonlocal now
        now += seconds

    def post(url, **kwargs):
        if url.endswith("/auth/token"):
            sent.append(("refresh", now))
            return token(expires_in=60)
        sent.append((kwargs["headers"]["Authorization"], now))
        return response(204)

    api.requests.post.side_effect = post
    api.requests.get.return_value = response(body={})
    with patch("time.monotonic", lambda: now), patch("time.sleep", sleep):
        api.set_auth("old", "refresh", expires_in=3)
        api.illust_ranking()
        api.illust_bookmark_add(7)
    assert sent == [("refresh", 105), ("Bearer new", 110)]


@pytest.mark.parametrize("write", [True, False])
def test_refreshed_token_expires_before_send(write):
    api = client(auto_refresh=True, min_interval=5)
    api.requests.post.return_value = token(expires_in=3)
    with patch("time.monotonic", return_value=100) as clock:
        api.set_auth("old", "refresh", expires_in=0)
        with patch(
            "time.sleep",
            lambda seconds: setattr(
                clock, "return_value", clock.return_value + seconds
            ),
        ):
            with pytest.raises(PixivError, match="expired"):
                if write:
                    api.illust_bookmark_add(7)
                else:
                    api.illust_ranking()
    api.requests.get.assert_not_called()
    api.requests.post.assert_called_once()
    assert api.requests.post.call_args.args[0].endswith("/auth/token")


def test_set_auth_clears_unverified_identity():
    api = client()
    api.requests.post.return_value = token()
    api.auth()
    assert api.user_id == 7
    api.set_auth("other")
    assert api.user_id == 0 and api.refresh_token is None


def test_business_rate_limit_prevents_transient_retry():
    api = client(max_retries=1, backoff=0, auto_refresh=True)
    api.requests.get.side_effect = [
        response(503, {"error": {"message": "Rate Limit"}}),
        response(body={}),
    ]
    with pytest.raises(PixivError, match="Rate Limit") as error:
        api.illust_ranking()
    assert error.value.status_code == 503
    api.requests.get.assert_called_once()
    api.requests.post.assert_not_called()


@pytest.mark.parametrize("failure", [response(503), requests.Timeout()])
def test_refresh_shares_retry_budget(failure):
    api = client(auto_refresh=True, max_retries=1, backoff=0)
    api.requests.get.side_effect = [
        failure,
        response(401),
        response(503),
        response(body={}),
    ]
    api.requests.post.return_value = token()
    with pytest.raises(PixivError) as error:
        api.illust_ranking()
    assert error.value.status_code == 503
    assert api.requests.get.call_count == 3
    api.requests.post.assert_called_once()


def test_refresh_preserves_backoff_and_remaining_retries():
    api = client(auto_refresh=True, max_retries=2)
    api.requests.get.side_effect = [
        response(503),
        response(401),
        response(503),
        response(body={}),
    ]
    api.requests.post.return_value = token()
    with patch("pixivink.api.time.sleep") as sleep:
        assert api.illust_ranking() == {}
    assert sleep.call_args_list == [call(1), call(2)]
    api.requests.post.assert_called_once()


def test_refresh_failure_is_atomic():
    api = client(auto_refresh=True)
    api.requests.get.return_value = response(401)
    api.requests.post.return_value = response(body={"response": {}})
    with pytest.raises(PixivError, match="authentication response"):
        api.illust_ranking()
    assert (api.access_token, api.refresh_token) == ("old", "refresh")
    api.requests.get.assert_called_once()


@pytest.mark.parametrize("mode", ["no_auth", "custom_host", "rate_limit", "no_refresh"])
def test_only_refresh_for_eligible_requests(mode):
    api = client(auto_refresh=True)
    if mode == "custom_host":
        api.set_api_proxy("https://example.invalid")
    if mode == "no_refresh":
        api.set_auth("old")
    body = {"error": {"message": "Rate Limit"}} if mode == "rate_limit" else {}
    api.requests.get.return_value = response(401, body)
    with pytest.raises(PixivError):
        api.illust_ranking(req_auth=mode != "no_auth")
    api.requests.post.assert_not_called()


def test_normalized_model_and_unknown_fields():
    model = NovelComments.model_validate(
        dict(
            comments=[],
            next_url="?offset=2",
            comment_access_control=0,
            extra_data={"nested": [{"id": 1}]},
        )
    )
    page = ApiResponse(model)
    assert page.items("comments") == [] and page.next_url == "?offset=2"
    page.data.extra_data.nested[0].id = 2
    assert model.extra_data["nested"][0]["id"] == 1
    assert ApiResponse([{"id": 1}]).items()[0].id == 1
    assert ApiResponse(None).data is None
    with pytest.raises(PixivError):
        ApiResponse({}).items("comments")
    with pytest.raises(PixivError):
        _ = ApiResponse({"next_url": 2}).next_url


def test_pages_keep_search_scope_and_language_and_do_not_follow_url():
    api = client()
    page = dict(novels=[], search_span_limit=0)
    api.requests.get.side_effect = [
        response(
            body=dict(
                page,
                next_url="https://example.invalid/v1/search/novel?offset=30&req_auth=true",
            )
        ),
        response(body=page),
    ]
    it = api.iter_pages(
        "search_novel", word="雪", lang="zh-cn", req_auth=False, search_target=None
    )
    api.requests.get.assert_not_called()
    assert [p.data.novels for p in it] == [[], []]
    sent = api.requests.get.call_args
    assert sent.args[0] == api.hosts + "/v1/search/novel"
    assert "Authorization" not in sent.kwargs["headers"]
    params = sent.kwargs["params"]
    assert (
        params["word"] == "雪"
        and params["lang"] == "zh-cn"
        and params["offset"] == "30"
    )
    assert "search_target" not in params


def test_pages_keep_legacy_comments():
    api = client()
    page = dict(comments=[], comment_access_control=0, next_url=None)
    api.requests.get.side_effect = [
        response(body=dict(page, next_url="?offset=30")),
        response(body=page),
    ]
    assert (
        len(
            list(
                api.iter_pages(
                    "novel_comments", novel_id=7, include_total_comments=True
                )
            )
        )
        == 2
    )
    sent = api.requests.get.call_args
    assert (
        sent.args[0].endswith("/v1/novel/comments")
        and sent.kwargs["params"]["include_total_comments"] == "true"
    )


@pytest.mark.parametrize(
    "limit,max_pages,expected,calls",
    [
        (0, None, [], 0),
        (None, 0, [], 0),
        (2, None, [1, 1], 1),
        (3, None, [1, 1, 2], 2),
        (None, 1, [1, 1], 1),
        (None, None, [1, 1, 2, 3], 2),
    ],
)
def test_lazy_item_bounds(limit, max_pages, expected, calls):
    api = client()
    api.requests.get.side_effect = [
        response(body=dict(illusts=[{"id": 1}, {"id": 1}], next_url="?offset=2")),
        response(body=dict(illusts=[{"id": 2}, {"id": 3}])),
    ]
    it = api.iter_items("illust_ranking", limit=limit, max_pages=max_pages)
    assert [item.id for item in it] == expected
    assert api.requests.get.call_count == calls


@pytest.mark.parametrize("params", [{"limit": -1}, {"max_pages": -1}, {"limit": 1.5}])
def test_invalid_paging_limits(params):
    api = client()
    with pytest.raises(ValueError):
        list(api.iter_items("illust_ranking", **params))
    api.requests.get.assert_not_called()


def test_pagination_rejects_writes_unknown_parameters_and_loops():
    api = client()
    with pytest.raises(ValueError):
        list(api.iter_pages("illust_bookmark_add", illust_id=7))
    api.requests.post.assert_not_called()
    api.requests.get.return_value = response(body={"next_url": "?offset=20"})
    with pytest.raises(PixivError, match="Repeated"):
        list(api.iter_pages("illust_ranking"))
    assert api.requests.get.call_count == 2
    api.requests.get.return_value = response(body={"next_url": "?unknown=bad"})
    with pytest.raises(PixivError, match="Unsupported"):
        list(api.iter_pages("illust_ranking"))


@pytest.mark.parametrize(
    "method,params,body",
    [
        ("user_list", {"user_id": 7}, {"users": [1]}),
        ("novel_markers", {}, {"marked_novels": [1]}),
        ("watchlist_manga", {}, {"series": [1]}),
        ("info_list", {"cid": 1}, {"categorized_info": {"info_list": [1]}}),
        ("novel_bookmark_users", {"novel_id": 1}, {"users": [1]}),
        ("user_novel_series", {"user_id": 1}, {"novel_series_details": [1]}),
        ("illust_ranking", {"key": "other"}, {"other": [1]}),
    ],
)
def test_collection_keys(method, params, body):
    api = client()
    api.requests.get.return_value = response(body=body)
    assert list(api.iter_items(method, **params)) == [1]


@pytest.mark.parametrize("cursor", ["?offset=20", "?mode=day&filter=for_ios&offset=20"])
def test_pagination_rejects_initial_page_before_replaying(cursor):
    api = client()
    api.requests.get.return_value = response(body={"illusts": [7], "next_url": cursor})
    items = api.iter_items("illust_ranking", offset=20, limit=2)
    assert next(items) == 7
    with pytest.raises(PixivError, match="Repeated"):
        next(items)
    api.requests.get.assert_called_once()


def test_pagination_detects_effective_query_with_partial_cursors():
    api = client()
    api.requests.get.side_effect = [
        response(body={"next_url": "?offset=30&viewed[]=1&viewed[]=2"}),
        response(body={"next_url": "?viewed[]=2&viewed[]=1"}),
        response(body={"next_url": "?offset=30"}),
    ]
    with pytest.raises(PixivError, match="Repeated"):
        list(api.iter_pages("manga_recommended"))
    assert api.requests.get.call_count == 3


def test_invalid_pagination_link_is_an_api_error():
    api = client()
    api.requests.get.return_value = response(body={"next_url": "https://["})
    with pytest.raises(PixivError, match="pagination link") as error:
        list(api.iter_pages("illust_ranking"))
    assert error.value.status_code == 200
    assert isinstance(error.value.__cause__, ValueError)
    api.requests.get.assert_called_once()
    with pytest.raises(PixivError, match="pagination link") as standalone:
        api.parse_qs("https://[")
    assert standalone.value.status_code is None
    assert isinstance(standalone.value.__cause__, ValueError)


@pytest.mark.parametrize("use_async", [False, True])
def test_batch_continues_after_file_stat_error(tmp_path, use_async, monkeypatch):
    urls = ["https://example.invalid/bad.jpg", "https://example.invalid/ok.jpg"]
    original = type(tmp_path).exists

    def exists(path):
        if path.name == "bad.jpg":
            raise OSError("stat failed")
        return original(path)

    async def run():
        async with AsyncAppPixivAPI() as api:
            return await api.download_many(urls, path=tmp_path)

    monkeypatch.setattr(type(tmp_path), "exists", exists)
    with patch("cloudscraper.create_scraper") as session:
        session.return_value.get.return_value = response(body=b"ok")
        if use_async:
            failed, saved = asyncio.run(run())
        else:
            failed, saved = AppPixivAPI().download_many(urls, path=tmp_path)
    assert failed.status == "failed" and failed.path == tmp_path / "bad.jpg"
    assert isinstance(failed.error.__cause__, OSError)
    assert saved.status == "saved" and saved.path.read_bytes() == b"ok"
    session.return_value.get.assert_called_once()


def test_batch_partial_failure_conflicts_and_existing_file(tmp_path):
    api = client(max_retries=1, backoff=0)
    api.requests.get.side_effect = [
        response(404),
        response(503),
        response(body=b"image"),
        response(body=b"last"),
    ]
    folder = tmp_path / "subdir"
    base = "https://example.invalid/"
    names = ["missing.png", "1.jpg?raw=true", "1.jpg?raw=true", "other/1.jpg", "2.png"]
    results = api.download_many((base + name for name in names), path=folder)
    assert [entry.status for entry in results] == [
        "failed",
        "saved",
        "skipped",
        "failed",
        "saved",
    ]
    assert results[0].error.status_code == 404
    assert results[1].path.read_bytes() == b"image"
    assert results[2].path == results[1].path
    assert "Conflicting" in results[3].error.reason
    assert results[4].path.read_bytes() == b"last"
    assert sorted(p.name for p in folder.iterdir()) == ["1.jpg", "2.png"]
    assert api.requests.get.call_count == 4


def test_batch_preserves_old_file_and_continues(tmp_path):
    api = client()
    old = tmp_path / "old.png"
    old.write_bytes(b"old")
    api.requests.get.side_effect = [
        response(body=b"cut", **{"Content-Length": "100"}),
        response(body=b"ok"),
    ]
    broken, ok = api.download_many(
        ["https://example.invalid/old.png", "https://example.invalid/other.jpg"],
        path=tmp_path,
        replace=True,
    )
    assert broken.status == "failed" and old.read_bytes() == b"old"
    assert ok.status == "saved" and ok.path.read_bytes() == b"ok"
    assert len(list(tmp_path.iterdir())) == 2


def test_batch_invalid_names(tmp_path):
    api = client()
    with pytest.raises(TypeError):
        api.download_many("https://example.invalid/one.png", path=tmp_path)
    urls = [
        "https://example.invalid/..",
        "file:///data",
        "https://example.invalid/",
        "http://example.invalid/a\\b",
        "http://[",
    ]
    results = api.download_many(urls, path=tmp_path)
    assert len(results) == len(urls) and all(
        r.status == "failed" and r.path is None for r in results
    )
    api.requests.get.assert_not_called()


def test_parse_novel_text_keeps_unknown_tags_and_page_positions():
    text = "[chapter: 雪 ]\n[[rb:雪 > ゆき]]\n[pixivimage:23-4][newpage][newpage][chapter:尾声]\n[[jumpuri:插图>https://example.invalid]] [other:1][uploadedimage:17]"
    doc = parse_novel(text)
    assert doc.pages == (
        "雪\n雪（ゆき）\n[pixivimage:23-4]",
        "",
        "尾声\n插图（https://example.invalid） [other:1][uploadedimage:17]",
    )
    assert doc.text == "\n\n".join(doc.pages)
    assert doc.chapters == ((1, "雪"), (3, "尾声"))
    assert [(i.kind, i.id, i.page, i.image_page, i.url) for i in doc.images] == [
        ("pixivimage", "23", 1, 4, None),
        ("uploadedimage", "17", 3, None, None),
    ]


@pytest.mark.parametrize("composite_id", [False, True])
def test_novel_list_metadata_selects_the_requested_page(composite_id):
    def image(page):
        entry = {"illust": {"images": {"large": f"https://example.invalid/{page}"}}}
        if composite_id:
            return dict(entry, id=f"7-{page}")
        return dict(entry, id=7, page=page)

    work = Mock(
        text="[pixivimage:7-2][pixivimage:7-1][pixivimage:7-3]",
        illusts=[image(1), image(2)],
    )
    assert [item.url for item in parse_novel(work).images] == [
        "https://example.invalid/2",
        "https://example.invalid/1",
        None,
    ]
    work.illusts = [{"id": 7}, {"id": 7}]
    assert all(item.metadata is None for item in parse_novel(work).images)


@pytest.mark.parametrize("as_mapping", [True, False])
def test_novel_reader_metadata_urls(as_mapping):
    api = client()
    illust = {"id": 1, "illust": {"images": {"large": "https://example.invalid/1.jpg"}}}
    upload = {
        "novelImageId": 2,
        "urls": {
            "original": "https://example.invalid/2.png",
            "240mw": "https://example.invalid/preview.jpg",
        },
    }
    data = dict(
        id="3",
        title="Novel",
        seriesId=None,
        seriesTitle=None,
        seriesIsWatched=None,
        userId="7",
        coverUrl="",
        tags=[],
        caption="",
        cdate="",
        rating=dict(like=0, bookmark=0, view=0),
        text="[pixivimage:1-2][uploadedimage:2][pixivimage:9]",
        marker={"page": 1},
        illusts={"1-2": illust, "1": {}} if as_mapping else [illust],
        images={"2": upload} if as_mapping else [upload],
        seriesNavigation=None,
        glossaryItems=[],
        replaceableItemIds=[],
        aiType=0,
        isOriginal=True,
    )
    api.requests.get.return_value = response(
        body=("reader({novel: " + json.dumps(data) + ", isOwnWork: false})").encode()
    )
    work = api.novel_text(3)
    doc = parse_novel(work)
    assert [image.url for image in doc.images] == [
        "https://example.invalid/1.jpg",
        "https://example.invalid/2.png",
        None,
    ]
    assert work.text == data["text"] and work.marker == {"page": 1}
    api.requests.get.assert_called_once()


def test_async_series_offset_and_blocked_users():
    async def run():
        with patch("cloudscraper.create_scraper") as session:
            api = AsyncAppPixivAPI()
        get = session.return_value.get
        get.side_effect = [
            response(body={"illusts": [1], "next_url": "?offset=30"}),
            response(body={"illusts": [2]}),
            response(body={"users": []}),
        ]
        async with api:
            await api.set_auth("test")
            items = api.iter_items("illust_series", illust_series_id=7, offset=0)
            assert [item async for item in items] == [1, 2]
            assert [c.kwargs["params"] for c in get.call_args_list] == [
                {"illust_series_id": 7, "offset": 0},
                {"illust_series_id": 7, "offset": "30"},
            ]
            assert [u async for u in api.iter_items("user_list", user_id=7)] == []

    asyncio.run(run())


def test_async_calls_iteration_download_and_shutdown(tmp_path):
    async def run():
        with patch("cloudscraper.create_scraper") as session:
            api = AsyncAppPixivAPI(timeout=10)
        transport = session.return_value
        transport.post.return_value = token()
        transport.get.side_effect = [
            response(body={"illusts": [{"id": 7}]}),
            response(body={"illusts": [{"id": 8}], "next_url": "?offset=1"}),
            response(body={"illusts": [{"id": 9}]}),
            response(body={"illusts": []}),
            response(body=b"image"),
            response(404),
        ]
        async with api:
            await api.auth(refresh_token="refresh")
            assert api.user_id == 7 and api.refresh_token == "next"
            assert (await api.illust_ranking()).illusts[0].id == 7
            assert [work.id async for work in api.iter_items("illust_ranking")] == [
                8,
                9,
            ]
            assert [
                page.data.illusts async for page in api.iter_pages("illust_ranking")
            ] == [[]]
            batch = await api.download_many(
                ["https://example.invalid/m.jpg"], path=tmp_path
            )
            assert batch[0].path.read_bytes() == b"image"
            with pytest.raises(PixivError):
                await api.illust_ranking()
            with pytest.raises(AttributeError):
                _ = api.missing_endpoint
        await api.aclose()
        transport.close.assert_called_once()
        with pytest.raises(RuntimeError, match="closed"):
            await api.illust_ranking()

    asyncio.run(run())


def test_async_cancel_does_not_close_session_during_request():
    async def run():
        loop = asyncio.get_running_loop()
        started = asyncio.Event()
        release = threading.Event()
        log = []

        def get(*args, **kwargs):
            loop.call_soon_threadsafe(started.set)
            assert release.wait(3)
            log.append("finished")
            return response(body={})

        with patch("cloudscraper.create_scraper") as session:
            api = AsyncAppPixivAPI()
        session.return_value.get.side_effect = get
        session.return_value.close.side_effect = lambda: log.append("closed")
        task = asyncio.create_task(api.illust_ranking(req_auth=False))
        try:
            await asyncio.wait_for(started.wait(), timeout=2)
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task
            closing = asyncio.create_task(api.aclose())
            await asyncio.sleep(0)
            assert not log and not closing.done()
        finally:
            release.set()
        await closing
        assert log == ["finished", "closed"]

    asyncio.run(run())


def test_explicit_search_target_survives_bare_cursor():
    api = client()
    page = dict(novels=[], search_span_limit=0)
    api.requests.get.side_effect = [
        response(body=dict(page, next_url="?offset=30")),
        response(body=page),
    ]
    list(api.iter_items("search_novel", word="雪", search_target="title_and_caption"))
    assert (
        api.requests.get.call_args.kwargs["params"]["search_target"]
        == "title_and_caption"
    )


def test_absent_cursor_ends_typed_pages():
    api = client()
    api.requests.get.return_value = response(
        body={"comments": [], "comment_access_control": 0}
    )
    assert list(api.iter_items("novel_comments", novel_id=1)) == []
    api.requests.get.assert_called_once()


def test_async_cancel_batch_stops_before_next_file(tmp_path):
    async def run():
        loop = asyncio.get_running_loop()
        started = asyncio.Event()
        release = threading.Event()

        def get(*args, **kwargs):
            loop.call_soon_threadsafe(started.set)
            assert release.wait(3)
            return response(body=b"image")

        with patch("cloudscraper.create_scraper") as session:
            api = AsyncAppPixivAPI()
        session.return_value.get.side_effect = get
        task = asyncio.create_task(
            api.download_many(
                ["https://example.invalid/a", "https://example.invalid/b"],
                path=tmp_path,
            )
        )
        try:
            await asyncio.wait_for(started.wait(), timeout=2)
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task
            closers = [asyncio.create_task(api.aclose()) for _ in range(2)]
            await asyncio.sleep(0)
            assert not any(t.done() for t in closers)
        finally:
            release.set()
        await asyncio.gather(*closers)
        session.return_value.get.assert_called_once()
        session.return_value.close.assert_called_once()
        assert (tmp_path / "a").read_bytes() == b"image" and not (
            tmp_path / "b"
        ).exists()

    asyncio.run(run())
