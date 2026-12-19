"""Exercise the real Requests session against a local, in-memory adapter."""

from __future__ import annotations

import asyncio
import json
import threading
from io import BytesIO
from urllib.parse import parse_qs, urlsplit

import pytest
from requests import Response
from requests.adapters import BaseAdapter

from pixivink import AppPixivAPI, AsyncAppPixivAPI, PixivError


class Transport(BaseAdapter):
    def __init__(self):
        self.sent = []
        self.replies = []

    def send(self, request, **kwargs):
        self.sent.append(request)
        status, data, headers = self.replies.pop(0)
        response = Response()
        response.request = request
        response.url = request.url
        response.status_code = status
        response.headers.update(headers)
        response.raw = BytesIO(json.dumps(data).encode() if data is not None else b"")
        return response

    def close(self):
        pass


@pytest.fixture
def http():
    api = AppPixivAPI()
    transport = Transport()
    api.requests.trust_env = False
    for scheme in ("http://", "https://"):
        api.requests.mount(scheme, transport)
    api.set_auth("test")
    try:
        yield api, transport
    finally:
        api.requests.close()


@pytest.mark.parametrize("status", [307, 308])
def test_low_level_delete_returns_redirect_without_replay(http, status):
    api, transport = http
    transport.replies = [(status, None, {"Location": "/other"}), (200, {}, {})]
    result = api.requests_call(
        "DELETE", "https://example.invalid/start", data={"id": 1}
    )
    assert result.status_code == status
    assert [r.method for r in transport.sent] == ["DELETE"]


@pytest.mark.parametrize("status", [302, 307, 308])
@pytest.mark.parametrize(
    "method, args",
    [
        ("auth", ("test", "test")),
        ("illust_comment_add", (7, "test")),
        ("user_profile_edit", ({"comment": "test"},)),
    ],
)
def test_post_redirect_is_not_followed(http, method, args, status):
    api, transport = http
    transport.replies = [(status, None, {"Location": "/other"}), (200, {}, {})]
    with pytest.raises(PixivError) as error:
        getattr(api, method)(*args)
    assert error.value.status_code == status
    assert [r.method for r in transport.sent] == ["POST"]


@pytest.mark.parametrize(
    "method, params, link",
    [
        ("user_related", {"seed_user_id": 7}, "?seed_user_id=7&offset=0"),
        (
            "illust_comments",
            {"illust_id": 7, "offset": 20},
            "?offset=20&include_total_comments=true",
        ),
        ("manga_recommended", {"offset": 20}, "?offset=20&include_privacy_policy=1"),
        (
            "search_novel",
            {"word": "x", "offset": 20},
            "?offset=20&word=x&bookmark_num_min=*",
        ),
    ],
)
def test_pagination_compares_encoded_requests(http, method, params, link):
    api, transport = http
    page = dict(comments=[], novels=[], search_span_limit=0, next_url=link)
    transport.replies = [(200, page, {})] * 2
    with pytest.raises(PixivError, match="Repeated"):
        list(api.iter_pages(method, max_pages=2, **params))
    assert len(transport.sent) == 1
    # A second iterator over the same query has its own history.
    assert len(list(api.iter_pages(method, max_pages=1, **params))) == 1


@pytest.mark.parametrize("kind", ["novel", "illust"])
def test_search_cursor_only_keeps_query(http, kind):
    api, transport = http
    page = {kind + "s": [], "search_span_limit": 0, "next_url": "?offset=30"}
    transport.replies = [(200, page, {})] * 2
    search = getattr(api, "search_" + kind)
    first = search(
        "雪 & C++",
        lang="zh-cn",
        search_target=None,
        bookmark_num_min=0,
        include_translated_tag_results=False,
        start_date="2025-02-03",
    )
    search(**api.parse_qs(first.next_url))
    queries = [parse_qs(urlsplit(r.url).query) for r in transport.sent]
    assert queries[1] == dict(queries[0], offset=["30"])


@pytest.mark.parametrize("manual", [False, True])
def test_illust_series_offset_cursor(http, manual):
    api, transport = http
    link = "https://app-api.pixiv.net/v1/illust/series?illust_series_id=7&offset=30"
    transport.replies = [
        (200, {"illusts": [{"id": 1}], "next_url": link}, {}),
        (200, {"illusts": [{"id": 2}], "next_url": None}, {}),
    ]
    if manual:
        first = api.illust_series(7)
        second = api.illust_series(**api.parse_qs(first.next_url))
        works = first.illusts + second.illusts
    else:
        works = list(api.iter_items("illust_series", illust_series_id=7))
    assert [work.id for work in works] == [1, 2]
    assert [parse_qs(urlsplit(r.url).query) for r in transport.sent] == [
        {"illust_series_id": ["7"]},
        {"illust_series_id": ["7"], "offset": ["30"]},
    ]


def test_illust_series_preserves_positional_arguments(http):
    api, transport = http
    transport.replies = [(200, {"illusts": []}, {})]
    api.illust_series(7, 0, False)
    assert "Authorization" not in transport.sent[0].headers
    assert parse_qs(urlsplit(transport.sent[0].url).query) == {
        "illust_series_id": ["7"],
        "last_order": ["0"],
    }


def test_manual_pagination_merges_partial_links(http):
    api, transport = http
    params = dict(user_id=7, restrict="private", req_auth=False)
    cursor = api.parse_qs("?max_bookmark_id=0&req_auth=true", previous=params)
    assert cursor == dict(params, max_bookmark_id="0")
    assert "max_bookmark_id" not in params
    assert api.parse_qs(None, previous=params) is None
    assert api.parse_qs("?offset=", previous=params) is None
    transport.replies = [(200, {"illusts": []}, {})]
    api.user_bookmarks_illust(**cursor)
    assert "Authorization" not in transport.sent[0].headers
    assert parse_qs(urlsplit(transport.sent[0].url).query)["restrict"] == ["private"]


def test_comment_cursor_only_keeps_id_and_flag(http):
    api, transport = http
    data = dict(comments=[], comment_access_control=0, next_url="?offset=30")
    transport.replies = [(200, data, {})] * 2
    first = api.novel_comments(7, include_total_comments=False)
    api.novel_comments(**api.parse_qs(first.next_url))
    assert parse_qs(urlsplit(transport.sent[-1].url).query) == {
        "novel_id": ["7"],
        "include_total_comments": ["false"],
        "offset": ["30"],
    }


@pytest.mark.parametrize(
    "link", ["?date[]=2025-01-01", "?offset[]=1&offset[]=2", "?offset[0]=1&offset=2"]
)
def test_invalid_array_cursor_stops_before_resending(http, link):
    api, transport = http
    transport.replies = [(200, {"illusts": [], "next_url": link}, {}), (200, {}, {})]
    with pytest.raises(PixivError, match="pagination") as error:
        list(api.iter_pages("illust_ranking", max_pages=2))
    assert error.value.status_code == 200
    assert len(transport.sent) == 1


def test_manga_cursor_rejects_list_for_boolean_flag(http):
    api, transport = http
    transport.replies = [
        (200, {"next_url": "?offset=2&include_privacy_policy[]=1"}, {})
    ]
    with pytest.raises(PixivError, match="pagination"):
        list(api.iter_pages("manga_recommended"))
    assert len(transport.sent) == 1


@pytest.mark.parametrize("page", [True, 1.25, float("nan"), float("inf"), "1", None])
def test_marker_rejects_non_integer_pages(http, page):
    api, transport = http
    transport.replies = [(204, None, {})]
    with pytest.raises(ValueError):
        api.novel_marker_add(7, page)
    assert not transport.sent


def test_cancel_items_stops_at_empty_page(monkeypatch):
    async def run():
        loop = asyncio.get_running_loop()
        started = asyncio.Event()
        release = threading.Event()
        calls = []

        def fetch(self, offset=None):
            calls.append(offset)
            loop.call_soon_threadsafe(started.set)
            assert release.wait(3)
            return {"illusts": [], "next_url": "?offset=30"}

        monkeypatch.setattr(AppPixivAPI, "illust_ranking", fetch)
        async with AsyncAppPixivAPI() as api:
            items = api.iter_items("illust_ranking", max_pages=2)
            task = asyncio.create_task(items.__anext__())
            try:
                await asyncio.wait_for(started.wait(), timeout=2)
                task.cancel()
                with pytest.raises(asyncio.CancelledError):
                    await task
            finally:
                release.set()
        assert len(calls) == 1

    asyncio.run(run())
