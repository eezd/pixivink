"""Offline regressions for current Pixiv response and request formats."""

from __future__ import annotations

import json
from datetime import date, datetime, timedelta, timezone
from io import BytesIO
from unittest.mock import Mock, patch
from urllib.parse import parse_qs, urlsplit

import pytest
import requests

from pixivink import AppPixivAPI, ByPassSniApi, PixivError
from pixivink.models import NovelNavigationInfo
from tests.utils import ResponseFixture, load_json_from_file


@pytest.fixture
def api() -> AppPixivAPI:
    with patch("cloudscraper.create_scraper"):
        client = AppPixivAPI()
    client.set_auth("test")
    return client


def response(payload: dict) -> ResponseFixture:
    return ResponseFixture(200, text_data=json.dumps(payload))


@pytest.mark.parametrize(
    "method,field", [("search_illust", "illusts"), ("search_novel", "novels")]
)
@pytest.mark.parametrize("show_ai", [None, False, True])
def test_search_options(api, method, field, show_ai):
    payload = {field: [], "search_span_limit": 0, "next_url": None}
    if show_ai is not None:
        payload["show_ai"] = show_ai
    api.requests.get.return_value = response(payload)
    page = getattr(api, method)(
        "風景", search_ai_type=0, offset=0, start_date=date(2025, 1, 1)
    )
    assert page.show_ai is show_ai
    params = api.requests.get.call_args.kwargs["params"]
    assert params["search_ai_type"] == params["offset"] == 0
    assert params["start_date"] == "2025-01-01"


@pytest.fixture
def user():
    return dict(
        id=7, name="name", account="account", profile_image_urls={"medium": "preview"}
    )


def test_nullable_background(api, user):
    profile = dict(
        webpage=None,
        gender="",
        birth="",
        birth_day="",
        birth_year=0,
        region="",
        address_id=0,
        country_code="",
        job="",
        job_id=0,
        total_follow_users=0,
        total_mypixiv_users=0,
        total_illusts=0,
        total_manga=0,
        total_novels=0,
        total_illust_bookmarks_public=0,
        total_illust_series=0,
        total_novel_series=0,
        background_image_url=None,
        twitter_account="",
        twitter_url=None,
        pawoo_url=None,
        is_premium=False,
        is_using_custom_profile_image=False,
    )
    workspace = dict.fromkeys(
        "pc monitor tool scanner tablet mouse printer desktop music desk chair comment".split(),
        "",
    )
    workspace["workspace_image_url"] = None
    api.requests.get.return_value = response(
        dict(
            user=user,
            profile=profile,
            workspace=workspace,
            profile_publicity=dict(
                gender="", region="", birth_day="", birth_year="", job="", pawoo=False
            ),
        )
    )
    detail = api.user_detail(7, version=1)
    assert detail.profile.background_image_url is None
    assert detail.user.id == 7
    assert api.requests.get.call_args.args[0].endswith("/v1/user/detail")
    assert detail.profile.total_illust_bookmarks_public == 0

    del (
        workspace["workspace_image_url"],
        profile["total_illust_bookmarks_public"],
        profile["pawoo_url"],
    )
    profile.update(
        dict.fromkeys(
            "gender birth birth_day birth_year region address_id country_code job job_id twitter_account".split()
        )
    )
    api.requests.get.return_value = response(
        dict(
            user=user,
            profile=profile,
            workspace=workspace,
            profile_publicity=dict.fromkeys(
                "gender region birth_day birth_year job".split()
            ),
        )
    )
    detail = api.user_detail(7)
    assert api.requests.get.call_args.args[0].endswith("/v2/user/detail")
    assert detail.profile.total_illust_bookmarks_public is None
    assert detail.profile.birth_year is detail.profile_publicity.gender is None


def test_user_pages(api, user):
    api.requests.get.return_value = response(dict(user=user, illusts=[], next_url=None))
    assert api.user_illusts(7, offset=0).user.id == 7
    assert api.requests.get.call_args.args[0].endswith("/v1/user/illusts")
    api.requests.get.return_value = response(
        dict(
            user_previews=[dict(user=user, illusts=[], novels=[], is_muted=False)],
            next_url=None,
        )
    )
    assert api.user_following(7, offset=0).user_previews[0].user.id == 7
    assert api.requests.get.call_args.args[0].endswith("/v1/user/following")


def test_novel_detail_and_lists(api, user):
    novel = dict(
        id=42,
        title="title",
        caption="",
        restrict=0,
        x_restrict=0,
        is_original=True,
        image_urls=dict(square_medium="", medium="", large=""),
        create_date="",
        tags=[dict(name="tag", added_by_uploaded_user=False)],
        page_count=1,
        text_length=10,
        user=user,
        series={},
        is_bookmarked=False,
        total_bookmarks=0,
        total_view=0,
        visible=True,
        total_comments=0,
        is_muted=False,
        is_mypixiv_only=False,
        is_x_restricted=False,
        novel_ai_type=0,
    )
    api.requests.get.return_value = response(dict(novel=novel))
    work = api.novel_detail(42)
    assert work.id == 42 and work.user.id == 7
    assert work.tags[0].translated_name is None
    assert api.requests.get.call_args.args[0].endswith("/v2/novel/detail")
    api.requests.get.return_value = response(
        dict(user=user, novels=[novel], next_url=None)
    )
    assert api.user_novels(7, offset=0).novels[0] == work
    assert api.requests.get.call_args.args[0].endswith("/v1/user/novels")
    assert api.user_bookmarks_novel(7, max_bookmark_id=0).novels[0] == work
    assert api.requests.get.call_args.args[0].endswith("/v1/user/bookmarks/novel")
    assert api.requests.get.call_args.kwargs["params"]["max_bookmark_id"] == 0


def test_missing_follow_state_in_bookmarks(api):
    works = load_json_from_file("illust_ranking.json")["illusts"][:2]
    works[0]["user"].pop("is_followed", None)
    works[1]["user"]["is_followed"] = False
    api.requests.get.return_value = response({"illusts": works, "next_url": None})
    page = api.user_bookmarks_illust(1)
    assert [work.user.is_followed for work in page.illusts] == [None, False]


def test_sparse_illustration_and_comments(api):
    work = load_json_from_file("illust_ranking.json")["illusts"][0]
    work.pop("series", None)
    work["tags"] = [{"name": "tag"}]
    api.requests.get.return_value = response({"illusts": [work]})
    item = api.user_bookmarks_illust(1).illusts[0]
    assert item.series is None and item.tags[0].translated_name is None
    api.requests.get.return_value = response(
        dict(comments=[dict(id=1, date="", comment="")], comment_access_control=0)
    )
    assert api.novel_comments(1).comments[0].user is None


def test_zero_bookmark_cursor(api):
    api.requests.get.return_value = response({"illusts": [], "next_url": None})
    api.user_bookmarks_illust(1, max_bookmark_id=0)
    assert api.requests.get.call_args.kwargs["params"]["max_bookmark_id"] == 0


def test_illust_comments_v3(api):
    api.requests.get.return_value = response(
        {"comments": [{"id": 2, "has_replies": True}], "next_url": None}
    )
    page = api.illust_comments(1, offset=0, include_total_comments=True)
    assert page.comments[0].has_replies
    assert "total_comments" not in page
    call = api.requests.get.call_args
    assert call.args[0] == "https://app-api.pixiv.net/v3/illust/comments"
    assert call.kwargs["params"] == {"illust_id": 1, "offset": 0}


def test_pagination_and_seed(api):
    params = api.parse_qs(
        "https://example.org/?viewed[0]=1&viewed[1]=2&viewed[]=3&offset=10&offset=20"
    )
    assert params == {"viewed": ["1", "2", "3"], "offset": "20"}
    api.requests.get.return_value = response({})
    api.illust_related(1, seed_illust_ids=2, **params)
    sent = api.requests.get.call_args.kwargs["params"]
    assert sent["viewed[]"] == ["1", "2", "3"]
    assert sent["seed_illust_ids[]"] == [2]


@pytest.mark.parametrize(
    "method,flag,args",
    [
        ("illust_recommended", "include_ranking_illusts", ()),
        ("novel_recommended", "include_ranking_novels", ()),
        ("novel_comments", "include_total_comments", (1,)),
    ],
)
def test_explicit_false(api, method, flag, args):
    api.requests.get.return_value = response(
        {
            "comments": [],
            "total_comments": 0,
            "next_url": None,
            "comment_access_control": 0,
        }
    )
    getattr(api, method)(*args, **{flag: False})
    assert api.requests.get.call_args.kwargs["params"][flag] == "false"


@pytest.mark.parametrize(
    "method,args",
    [
        ("user_detail", (1,)),
        ("user_illusts", (1,)),
        ("user_bookmarks_illust", (1,)),
        ("user_bookmarks_novel", (1,)),
        ("user_related", (1,)),
        ("user_recommended", ()),
        ("illust_follow", ()),
        ("illust_detail", (1,)),
        ("illust_comments", (1,)),
        ("illust_related", (1,)),
        ("illust_recommended", ()),
        ("novel_comments", (1,)),
        ("novel_recommended", ()),
        ("illust_ranking", ()),
        ("trending_tags_illust", ()),
        ("search_illust", ("test",)),
        ("search_novel", ("test",)),
        ("search_user", ("test",)),
        ("illust_bookmark_detail", (1,)),
        ("user_bookmark_tags_illust", (1,)),
        ("user_following", (1,)),
        ("user_follower", (1,)),
        ("user_mypixiv", (1,)),
        ("user_list", (1,)),
        ("ugoira_metadata", (1,)),
        ("user_novels", (1,)),
        ("novel_series", (1,)),
        ("novel_detail", (1,)),
        ("novel_new", ()),
        ("novel_follow", ()),
        ("webview_novel", (1,)),
        ("novel_text", (1,)),
        ("illust_new", ()),
    ],
)
def test_rate_limit_before_parsing(api, method, args):
    api.requests.get.return_value = ResponseFixture(429, text_data="private response")
    with pytest.raises(PixivError, match="^Rate Limit$") as caught:
        getattr(api, method)(*args)
    assert caught.value.status_code == 429
    api.requests.get.assert_called_once()


@pytest.mark.parametrize(
    "method,arg,data",
    [
        ("illust_bookmark_add", 1, {"illust_id": 1, "restrict": "public"}),
        ("illust_bookmark_delete", 1, {"illust_id": 1}),
        ("user_follow_add", 1, {"user_id": 1, "restrict": "public"}),
        ("user_follow_delete", 1, {"user_id": 1}),
        ("user_edit_ai_show_settings", "false", {"show_ai": "false"}),
    ],
)
def test_writes_reject_http_errors_without_retry(api, method, arg, data):
    api.requests.post.return_value = ResponseFixture(
        500, text_data='{"error":"private"}'
    )
    with pytest.raises(PixivError) as caught:
        getattr(api, method)(arg)
    assert caught.value.status_code == 500
    assert "private" not in str(caught.value)
    api.requests.post.assert_called_once()
    assert api.requests.post.call_args.kwargs["data"] == data
    assert (
        api.requests.post.call_args.kwargs["headers"]["Authorization"] == "Bearer test"
    )


@pytest.mark.parametrize(
    "status,text",
    [
        (401, "private"),
        (200, "{}"),
        (200, "not JSON"),
        (200, '{"novel":{}}'),
        (200, '{"error":{"message":"private"}}'),
    ],
)
def test_invalid_novel_response(api, status, text):
    api.requests.get.return_value = ResponseFixture(status, text_data=text)
    with pytest.raises(PixivError) as caught:
        api.novel_detail(1)
    assert caught.value.status_code == status
    assert "private" not in str(caught.value)


def test_novel_text_honors_no_auth(api):
    api.access_token = None
    api.requests.get.return_value = ResponseFixture(
        200, text_data="novel: {invalid}, isOwnWork"
    )
    with pytest.raises(PixivError, match="Invalid novel JSON"):
        api.novel_text(1, req_auth=False)
    assert "Authorization" not in api.requests.get.call_args.kwargs["headers"]


def test_dns_fallback():
    api = ByPassSniApi()
    with patch("pixivink.bapi.requests.get") as get:
        get.side_effect = [
            response_mock({}),
            response_mock({"Answer": []}),
            requests.Timeout(),
            response_mock(
                {
                    "Answer": [
                        {"type": 5, "data": "example.org"},
                        {"type": 1, "data": "192.0.2.1"},
                    ]
                }
            ),
        ]
        assert api.require_appapi_hosts() == "https://192.0.2.1"
        get.side_effect = requests.ConnectionError()
        assert api.require_appapi_hosts() is False


def response_mock(data):
    result = Mock()
    result.json.return_value = data
    return result


@pytest.mark.parametrize(
    "payload",
    [{}, {"comments": None}, {"comments": [None]}, {"comments": [], "next_url": 2}],
)
def test_malformed_comment_page(api, payload):
    api.requests.get.return_value = response(payload)
    with pytest.raises(PixivError, match="comments") as caught:
        api.illust_comments(1)
    assert caught.value.status_code == 200


def test_comment_pagination_and_empty_last_page(api):
    api.requests.get.side_effect = [
        response(
            {
                "comments": [{"id": 1}],
                "next_url": "https://app-api.pixiv.net/v3/illust/comments?illust_id=1&offset=30",
            }
        ),
        response({"comments": [], "next_url": None, "comment_access_control": 0}),
    ]
    first = api.illust_comments(1)
    last = api.illust_comments(**api.parse_qs(first.next_url))
    assert api.requests.get.call_args.kwargs["params"] == {
        "illust_id": "1",
        "offset": "30",
    }
    assert last.comments == [] and last.comment_access_control == 0
    assert api.parse_qs(last.next_url) is None


@pytest.mark.parametrize("status", [200, 400, 401, 403, 503])
@pytest.mark.parametrize("method", ["auth", "illust_ranking", "webview_novel", "raw"])
def test_json_rate_limit(api, status, method):
    limited = ResponseFixture(status, text_data='{"error":{"message":"Rate Limit"}}')
    api.requests.get.return_value = api.requests.post.return_value = limited
    with pytest.raises(PixivError, match="^Rate Limit$") as caught:
        if method == "auth":
            api.auth(refresh_token="initial")
        elif method == "illust_ranking":
            api.illust_ranking()
        else:
            api.webview_novel(1, raw=method == "raw")
    assert caught.value.status_code == status
    assert api.access_token == "test"
    assert api.requests.get.call_count + api.requests.post.call_count == 1


def test_raw_webview_requires_no_novel_model(api):
    html = "<html><body>Reader</body></html>"
    api.requests.get.return_value = ResponseFixture(200, text_data=html)
    assert api.webview_novel(1, raw=True) == html


@pytest.mark.parametrize("text", ["null", "true", '"private"', '{"error":"private"}'])
def test_invalid_write_result(api, text):
    api.requests.post.return_value = ResponseFixture(200, text_data=text)
    with pytest.raises(PixivError) as caught:
        api.user_follow_add(1)
    assert caught.value.status_code == 200
    assert "private" not in repr(caught.value)
    api.requests.post.assert_called_once()


def test_http_error_from_session_hook(api):
    failed = requests.Response()
    failed.status_code = 503
    failed.headers["Retry-After"] = "60"
    failed.raw = BytesIO(b"private")
    failed.close()
    error = requests.HTTPError("private", response=failed)
    api.requests.get.side_effect = error
    with pytest.raises(PixivError) as caught:
        api.illust_ranking()
    assert caught.value.__cause__ is error
    assert caught.value.status_code == 503
    assert caught.value.header["Retry-After"] == "60"
    assert "private" not in str(caught.value)


def test_timeout_without_response(api):
    error = requests.Timeout("private")
    api.requests.get.side_effect = error
    with pytest.raises(PixivError) as caught:
        api.illust_ranking()
    assert caught.value.__cause__ is error
    assert caught.value.status_code is None
    assert "private" not in str(caught.value)
    api.requests.get.assert_called_once()


@pytest.mark.parametrize(
    "url", [None, "", "https://example.org/", "?offset=", "?filter=&offset=", "?=123"]
)
def test_no_next_page_without_parameters(api, url):
    assert api.parse_qs(url) is None


def test_encoded_pagination_with_blank_filter(api):
    query = api.parse_qs(
        "https://example.org/?word=C%2B%2B+%26+%E9%9B%AA&filter=&offset=0#end"
    )
    assert query == {"word": "C++ & 雪", "filter": "", "offset": "0"}
    api.requests.get.return_value = response(
        {"novels": [], "next_url": None, "search_span_limit": 0}
    )
    api.search_novel(
        **query, merge_plain_keyword_results=False, include_translated_tag_results=True
    )
    params = api.requests.get.call_args.kwargs["params"]
    assert params["filter"] == ""
    assert params["merge_plain_keyword_results"] == "false"
    assert params["include_translated_tag_results"] == "true"


def test_recommendation_array_roundtrip(api):
    ids = [str(i) for i in range(30)]
    url = "https://example.org/?offset=30&" + "&".join(
        f"viewed%5B{i}%5D={i}" for i in ids
    )
    api.requests.get.return_value = response({})
    api.illust_recommended(**api.parse_qs(url))
    call = api.requests.get.call_args
    prepared = requests.Request(
        "GET", call.args[0], params=call.kwargs["params"]
    ).prepare()
    assert parse_qs(urlsplit(prepared.url).query)["viewed[]"] == ids


@pytest.mark.parametrize("method", ["illust_recommended", "novel_recommended"])
@pytest.mark.parametrize(
    "value,expected",
    [(False, "false"), (True, "true"), ("false", "false"), (None, None)],
)
def test_recommendation_flags(api, method, value, expected):
    api.requests.get.return_value = response({})
    getattr(api, method)(
        include_privacy_policy=value,
        include_ranking_label="TRUE",
        offset=0,
        max_bookmark_id_for_recommend=0,
    )
    params = api.requests.get.call_args.kwargs["params"]
    if expected is None:
        assert "include_privacy_policy" not in params
    else:
        assert params["include_privacy_policy"] == expected
    assert params["include_ranking_label"] == "true"
    assert params["max_bookmark_id_for_recommend"] == params["offset"] == 0


def test_novel_series_cursor(api):
    api.requests.get.return_value = response(
        {"next_url": "https://example.org/?series_id=2&last_order=30"}
    )
    page = api.novel_series(2, last_order=0)
    assert api.requests.get.call_args.kwargs["params"]["last_order"] == 0
    api.novel_series(**api.parse_qs(page.next_url))
    assert api.requests.get.call_args.kwargs["params"]["last_order"] == "30"


@pytest.mark.parametrize(
    "value,expected", [(False, "false"), (True, "true"), ("false", "false")]
)
def test_ai_setting_form(api, value, expected):
    api.requests.post.return_value = response({})
    api.user_edit_ai_show_settings(value)
    api.requests.post.assert_called_once()
    assert api.requests.post.call_args.kwargs["data"] == {"show_ai": expected}


def test_dates_preserve_the_requested_calendar_day(api):
    api.requests.get.return_value = response({})
    api.illust_ranking(
        date=datetime(2025, 1, 1, 0, 30, tzinfo=timezone(timedelta(hours=9)))
    )
    assert api.requests.get.call_args.kwargs["params"]["date"] == "2025-01-01"
    api.illust_ranking(date=date(999, 2, 3))
    assert api.requests.get.call_args.kwargs["params"]["date"] == "0999-02-03"


def test_viewable_novel_navigation_without_message():
    entry = NovelNavigationInfo.model_validate(
        dict(id=7, title="Title", viewable=True, content_order="1", cover_url="")
    )
    assert entry.viewable_message is None


@pytest.mark.parametrize("method", ["webview_novel", "novel_text"])
def test_novel_reader_preserves_script_like_text(api, method):
    text = 'First line\n}, isOwnWork: false, "novel": {}\n最終行'
    novel = dict(
        id="42",
        title="Title",
        seriesId=None,
        seriesTitle=None,
        seriesIsWatched=None,
        userId="1",
        coverUrl="",
        tags=[],
        caption="",
        cdate="",
        rating=dict(like=0, bookmark=0, view=0),
        text=text,
        marker=None,
        illusts=[],
        images=[],
        seriesNavigation=None,
        glossaryItems=[],
        replaceableItemIds=[],
        aiType=0,
        isOriginal=True,
    )
    if method == "novel_text":
        for key in ("seriesId", "seriesTitle", "seriesIsWatched", "seriesNavigation"):
            del novel[key]
    html = "reader({novel: " + json.dumps(novel, indent=2) + ", isOwnWork: false})"
    api.requests.get.return_value = ResponseFixture(200, text_data=html)
    work = getattr(api, method)(42)
    assert work.text == text and work.user_id == "1"
    assert work.series_id is work.series_title is work.series_is_watched is None
    assert work.series_navigation is None
    if method == "novel_text":
        assert work.novel_text == text
    call = api.requests.get.call_args
    assert call.args[0] == api.hosts + "/webview/v2/novel"
    assert call.kwargs["params"]["id"] == 42


@pytest.mark.parametrize(
    "method,path,params,field",
    [
        (
            "user_related",
            "v1/user/related",
            {"seed_user_id": 7, "offset": 0},
            "user_previews",
        ),
        ("user_recommended", "v1/user/recommended", {"offset": 0}, "user_previews"),
        (
            "illust_follow",
            "v2/illust/follow",
            {"restrict": "private", "offset": 0},
            "illusts",
        ),
        ("illust_detail", "v1/illust/detail", {"illust_id": 7}, "illust"),
        (
            "illust_related",
            "v2/illust/related",
            {"illust_id": 7, "offset": 0},
            "illusts",
        ),
        ("illust_recommended", "v1/illust/recommended", {"offset": 0}, "illusts"),
        (
            "novel_recommended",
            "v1/novel/recommended",
            {"already_recommended": "2,3", "offset": 0},
            "novels",
        ),
        (
            "illust_ranking",
            "v1/illust/ranking",
            {"mode": "week", "offset": 0},
            "illusts",
        ),
        (
            "trending_tags_illust",
            "v1/trending-tags/illust",
            {"filter": "for_ios"},
            "trend_tags",
        ),
        (
            "search_user",
            "v1/search/user",
            {"word": "a+b", "offset": 0},
            "user_previews",
        ),
        (
            "illust_bookmark_detail",
            "v2/illust/bookmark/detail",
            {"illust_id": 7},
            "bookmark_detail",
        ),
        (
            "user_bookmark_tags_illust",
            "v1/user/bookmark-tags/illust",
            {"user_id": 7, "offset": 0},
            "bookmark_tags",
        ),
        (
            "user_follower",
            "v1/user/follower",
            {"user_id": 7, "offset": 0},
            "user_previews",
        ),
        (
            "user_mypixiv",
            "v1/user/mypixiv",
            {"user_id": 7, "offset": 0},
            "user_previews",
        ),
        ("user_list", "v2/user/list", {"user_id": 7, "offset": 0}, "users"),
        ("ugoira_metadata", "v1/ugoira/metadata", {"illust_id": 7}, "ugoira_metadata"),
        (
            "novel_series",
            "v2/novel/series",
            {"series_id": 7, "last_order": 0},
            "novels",
        ),
        ("novel_new", "v1/novel/new", {"max_novel_id": 0}, "novels"),
        (
            "novel_follow",
            "v1/novel/follow",
            {"restrict": "private", "offset": 0},
            "novels",
        ),
        ("illust_new", "v1/illust/new", {"max_illust_id": 0}, "illusts"),
    ],
)
def test_read_requests(api, method, path, params, field):
    item = {"id": 7}
    data = item if field in {"illust", "bookmark_detail", "ugoira_metadata"} else [item]
    api.requests.get.return_value = response({field: data})
    page = getattr(api, method)(**params)
    assert getattr(page, field) == data
    api.requests.get.assert_called_once()
    call = api.requests.get.call_args
    assert call.args[0] == f"{api.hosts}/{path}"
    assert call.kwargs["headers"]["Authorization"] == "Bearer test"
    assert params.items() <= call.kwargs["params"].items()


def test_public_illust_recommendations(api):
    api.requests.get.return_value = response({"illusts": []})
    assert (
        api.illust_recommended(req_auth=False, bookmark_illust_ids=[2, 3]).illusts == []
    )
    call = api.requests.get.call_args
    assert call.args[0].endswith("/v1/illust/recommended-nologin")
    assert call.kwargs["params"]["bookmark_illust_ids"] == "2,3"
    assert "Authorization" not in call.kwargs["headers"]


@pytest.mark.parametrize(
    "method,path,params",
    [
        (
            "illust_bookmark_add",
            "v2/illust/bookmark/add",
            {"illust_id": 7, "restrict": "private", "tags": "風景"},
        ),
        ("illust_bookmark_delete", "v1/illust/bookmark/delete", {"illust_id": 7}),
        (
            "user_follow_add",
            "v1/user/follow/add",
            {"user_id": 7, "restrict": "private"},
        ),
        ("user_follow_delete", "v1/user/follow/delete", {"user_id": 7}),
        (
            "user_edit_ai_show_settings",
            "v1/user/ai-show-settings/edit",
            {"setting": False},
        ),
    ],
)
def test_write_success(api, method, path, params):
    api.requests.post.return_value = response({})
    assert getattr(api, method)(**params) == {}
    api.requests.post.assert_called_once()
    call = api.requests.post.call_args
    assert call.args[0] == f"{api.hosts}/{path}"
    expected = dict(params)
    if "tags" in expected:
        expected["tags[]"] = expected.pop("tags")
    if "setting" in expected:
        expected = {"show_ai": "false"}
    assert call.kwargs["data"] == expected
    api.requests.post.return_value = ResponseFixture(204)
    assert getattr(api, method)(**params) is None


def test_sparse_user_detail(api, user):
    profile = dict(
        total_follow_users=0,
        total_mypixiv_users=0,
        total_illusts=0,
        total_manga=0,
        total_novels=0,
        total_illust_series=0,
        total_novel_series=0,
        is_premium=False,
        is_using_custom_profile_image=False,
    )
    data = dict(user=user, profile=profile, workspace={}, profile_publicity={})
    api.requests.get.return_value = response(data)
    detail = api.user_detail(7)
    assert detail.profile.birth_year is detail.profile.twitter_account is None
    assert detail.workspace.pc is detail.profile_publicity.gender is None
    del profile["total_novels"]
    api.requests.get.return_value = response(data)
    with pytest.raises(PixivError, match="Invalid UserInfoDetailed"):
        api.user_detail(7)
