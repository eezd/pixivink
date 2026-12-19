"""Offline request and response contracts for the additional Pixiv App API routes."""

from __future__ import annotations

import json
from datetime import date
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

import pytest
import requests

from pixivink import AppPixivAPI, PixivError
from tests.utils import ResponseFixture


@pytest.fixture
def api():
    with patch("cloudscraper.create_scraper"):
        client = AppPixivAPI()
    client.set_auth("test")
    return client


@pytest.mark.parametrize(
    "method,path,params",
    [
        ("search_options", "v1/search/options", dict(word="風景")),
        ("search_autocomplete", "v2/search/autocomplete", dict(word="雪")),
        ("trending_tags_novel", "v1/trending-tags/novel", dict(filter="for_ios")),
        ("novel_ranking", "v1/novel/ranking", dict(mode="week", offset=0)),
        ("manga_recommended", "v1/manga/recommended", dict(offset=0)),
        ("illust_series", "v1/illust/series", dict(illust_series_id=7, last_order=0)),
        ("user_illust_series", "v1/user/illust-series", dict(user_id=7, offset=0)),
        ("user_novel_series", "v1/user/novel-series", dict(user_id=7, offset=0)),
        ("illust_mypixiv", "v2/illust/mypixiv", dict(offset=0)),
        ("walkthrough_illusts", "v1/walkthrough/illusts", {}),
        ("spotlight_articles", "v1/spotlight/articles", dict(category="all", offset=0)),
        (
            "user_bookmark_tags_novel",
            "v1/user/bookmark-tags/novel",
            dict(user_id=7, restrict="private", offset=0),
        ),
        (
            "illust_bookmark_users",
            "v1/illust/bookmark/users",
            dict(illust_id=7, offset=0),
        ),
        ("novel_bookmark_users", "v1/novel/bookmark/users", dict(novel_id=7, offset=0)),
        ("novel_bookmark_detail", "v2/novel/bookmark/detail", dict(novel_id=7)),
        ("novel_markers", "v2/novel/markers", dict(offset=0)),
        ("watchlist_manga", "v1/watchlist/manga", dict(offset=0)),
        ("watchlist_novel", "v1/watchlist/novel", dict(offset=0)),
        ("stamps", "v1/stamps", {}),
        (
            "illust_comment_replies",
            "v2/illust/comment/replies",
            dict(comment_id=7, offset=0),
        ),
        (
            "novel_comment_replies",
            "v2/novel/comment/replies",
            dict(comment_id=7, offset=0),
        ),
        ("illust_report_topic_list", "v1/illust/report/topic-list", {}),
        ("user_me_state", "v1/user/me/state", {}),
        ("user_follow_detail", "v1/user/follow/detail", dict(user_id=7)),
        ("user_request_plans", "v1/user/request-plans", dict(user_id=7)),
        ("user_profile_presets", "v1/user/profile/presets", {}),
        ("notification_list", "v1/notification/list", dict(offset=0)),
        (
            "notification_view_more",
            "v1/notification/view-more",
            dict(notification_id=7, offset=0),
        ),
        ("info_latest", "v1/info/latest", {}),
        ("info_list", "v1/info/list", dict(cid=0, offset=0)),
    ],
)
def test_get(api, method, path, params):
    api.requests.get.side_effect = [
        ResponseFixture(200, text_data='{"page":{"id":1}}'),
        ResponseFixture(429),
    ]
    call = getattr(api, method)
    assert call(**params).page.id == 1
    sent = api.requests.get.call_args
    assert sent.args == (f"{api.hosts}/{path}",)
    assert params.items() <= sent.kwargs["params"].items()
    assert None not in sent.kwargs["params"].values()
    assert sent.kwargs["headers"]["Authorization"] == "Bearer test"
    with pytest.raises(PixivError, match="Rate Limit"):
        call(req_auth=False, **params)
    assert "Authorization" not in api.requests.get.call_args.kwargs["headers"]


@pytest.mark.parametrize(
    "method,path,fields",
    [
        (
            "novel_bookmark_add",
            "v2/novel/bookmark/add",
            dict(novel_id=7, restrict="private"),
        ),
        ("novel_bookmark_delete", "v1/novel/bookmark/delete", dict(novel_id=7)),
        ("novel_marker_add", "v1/novel/marker/add", dict(novel_id=7, page=1)),
        ("novel_marker_delete", "v1/novel/marker/delete", dict(novel_id=7)),
        ("watchlist_manga_add", "v1/watchlist/manga/add", dict(series_id=7)),
        ("watchlist_manga_delete", "v1/watchlist/manga/delete", dict(series_id=7)),
        ("watchlist_novel_add", "v1/watchlist/novel/add", dict(series_id=7)),
        ("watchlist_novel_delete", "v1/watchlist/novel/delete", dict(series_id=7)),
        (
            "illust_comment_add",
            "v1/illust/comment/add",
            dict(illust_id=7, comment="", stamp_id=3),
        ),
        (
            "novel_comment_add",
            "v1/novel/comment/add",
            dict(novel_id=7, comment="test", parent_comment_id=5),
        ),
        ("illust_comment_delete", "v1/illust/comment/delete", dict(comment_id=7)),
        ("novel_comment_delete", "v1/novel/comment/delete", dict(comment_id=7)),
        (
            "illust_report",
            "v2/illust/report",
            dict(illust_id=7, topic_id=1, description="test"),
        ),
        ("user_workspace_edit", "v1/user/workspace/edit", dict(pc="test", comment="")),
    ],
)
def test_post(api, method, path, fields):
    api.requests.post.side_effect = [
        ResponseFixture(200, text_data="{}"),
        ResponseFixture(500),
    ]
    params = {"fields": fields} if method == "user_workspace_edit" else fields
    call = getattr(api, method)
    assert call(**params) == {}
    sent = api.requests.post.call_args
    assert sent.args == (f"{api.hosts}/{path}",)
    assert sent.kwargs["data"] == fields
    assert sent.kwargs["headers"]["Authorization"] == "Bearer test"
    with pytest.raises(PixivError) as exc:
        call(**params)
    assert exc.value.status_code == 500
    assert api.requests.post.call_count == 2


@pytest.mark.parametrize("with_image", [True, False])
@pytest.mark.parametrize("content_type", [None, "application/x-www-form-urlencoded"])
def test_multipart_profile(api, with_image, content_type):
    if content_type:
        api.set_additional_headers({"content-type": content_type, "X-Test": "keep"})
    api.requests.post.side_effect = [
        ResponseFixture(204),
        ResponseFixture(200, text_data='{"error":{"message":"invalid"}}'),
    ]
    image = ("avatar.png", b"png", "image/png") if with_image else None
    fields = {"user_name": "测试", "comment": ""}
    assert api.user_profile_edit(fields, image) is None
    sent = api.requests.post.call_args
    assert sent.args == (api.hosts + "/v1/user/profile/edit",)
    assert sent.kwargs["headers"]["Authorization"] == "Bearer test"
    prepared = requests.Request(
        "POST",
        sent.args[0],
        headers=sent.kwargs["headers"],
        files=sent.kwargs["files"],
        data=sent.kwargs["data"],
    ).prepare()
    assert prepared.headers["Content-Type"].startswith("multipart/form-data; boundary=")
    boundary = prepared.headers["Content-Type"].split("boundary=")[1].encode()
    assert prepared.body.startswith(b"--" + boundary + b"\r\n")
    if content_type:
        assert prepared.headers["X-Test"] == "keep"
        assert api.additional_headers["Content-Type"] == content_type
    assert 'name="user_name"\r\n\r\n测试'.encode() in prepared.body
    assert b'name="comment"\r\n\r\n\r\n' in prepared.body
    assert (
        b'name="profile_image"; filename="avatar.png"' in prepared.body
    ) == with_image
    with pytest.raises(PixivError):
        api.user_profile_edit(fields, image)
    assert api.requests.post.call_count == 2


def test_invalid_inputs_do_not_write(api):
    with pytest.raises(ValueError):
        api.novel_marker_add(7, 0)
    with pytest.raises(ValueError):
        api.user_profile_edit({})
    with pytest.raises(ValueError):
        api.user_workspace_edit({"unknown": "x"})
    api.requests.post.assert_not_called()


@pytest.mark.parametrize("kind", ["illust", "novel"])
def test_tags_are_repeated_form_fields(api, kind):
    api.requests.post.return_value = ResponseFixture(200, text_data="{}")
    tags = ["海 & 空", "A,B", "C++"]
    getattr(api, kind + "_bookmark_add")(7, tags=tags)
    sent = api.requests.post.call_args
    prepared = requests.Request(
        "POST", sent.args[0], data=sent.kwargs["data"]
    ).prepare()
    assert parse_qs(prepared.body) == {
        kind + "_id": ["7"],
        "restrict": ["public"],
        "tags[]": tags,
    }


def test_search_options_and_manga_pagination(api):
    api.requests.get.return_value = ResponseFixture(
        200,
        text_data='{"novel":{"lang":{"options":[{"code":"zh-cn","name":"Chinese"}]}}}',
    )
    options = api.search_options("雪")
    assert options.novel.lang.options[0].code == "zh-cn"
    assert api.requests.get.call_args.kwargs["params"] == dict(
        word="雪",
        search_target="partial_match_for_tags",
        merge_plain_keyword_results="true",
        include_translated_tag_results="true",
        search_ai_type=0,
    )
    api.manga_recommended(
        **api.parse_qs(
            "?viewed[0]=1&viewed[1]=2&offset=30&include_ranking_illusts=false"
        )
    )
    sent = api.requests.get.call_args.kwargs["params"]
    assert sent["viewed[]"] == ["1", "2"]
    assert sent["include_ranking_illusts"] == "false"
    api.novel_ranking(date=date(2025, 1, 2))
    assert api.requests.get.call_args.kwargs["params"]["date"] == "2025-01-02"


@pytest.mark.parametrize(
    "kind,filters",
    [
        (
            "illust",
            dict(
                tool="SAI",
                ratio_pattern="portrait",
                content_type="manga",
                width_min=0,
                width_max=999,
                height_min=1,
                height_max=999,
            ),
        ),
        (
            "novel",
            dict(
                genre=1,
                is_original_only=True,
                is_replaceable_only=False,
                text_length_min=0,
                text_length_max=4999,
            ),
        ),
        ("novel", dict(word_count_min=1, word_count_max=100)),
        ("novel", dict(reading_time_min=0, reading_time_max=10)),
    ],
)
def test_search_filters_and_paging(api, kind, filters):
    api.requests.get.return_value = ResponseFixture(
        200,
        text_data=json.dumps(
            {kind + "s": [], "search_span_limit": 0, "next_url": None}
        ),
    )
    search = getattr(api, "search_" + kind)
    search(
        "C++",
        lang="zh-cn",
        search_target=None,
        bookmark_num_min=0,
        bookmark_num_max="*",
        search_ai_type=1,
        merge_plain_keyword_results=True,
        include_translated_tag_results=False,
        include_potential_violation_works=False,
        **filters,
    )
    sent = api.requests.get.call_args
    assert sent.args == (api.hosts + "/v1/search/" + kind,)
    params = sent.kwargs["params"]
    assert "search_target" not in params and "bookmark_num_max" not in params
    assert (
        params["lang"] == "zh-cn"
        and params["bookmark_num_min"] == 0
        and params["search_ai_type"] == 1
    )
    assert (
        params["include_potential_violation_works"]
        == params["include_translated_tag_results"]
        == "false"
    )
    assert params["merge_plain_keyword_results"] == "true"
    for key, value in filters.items():
        assert params[key] == (str(value).lower() if isinstance(value, bool) else value)
    url = (
        requests.Request("GET", sent.args[0], params=dict(params, offset=30))
        .prepare()
        .url
    )
    search(**api.parse_qs(url))
    sent = api.requests.get.call_args
    query = (
        requests.Request("GET", sent.args[0], params=sent.kwargs["params"])
        .prepare()
        .url
    )
    assert parse_qs(urlsplit(query).query) == parse_qs(urlsplit(url).query)


@pytest.mark.parametrize("kind", ["illust", "novel"])
def test_popular_preview(api, kind):
    api.requests.get.return_value = ResponseFixture(
        200, text_data=json.dumps({kind + "s": [], "search_span_limit": 0})
    )
    search = getattr(api, "search_" + kind)
    assert search("test", sort="popular_preview", offset=0, lang="ja").next_url is None
    sent = api.requests.get.call_args
    assert sent.args == (api.hosts + "/v1/search/popular-preview/" + kind,)
    assert sent.kwargs["params"]["lang"] == "ja"
    assert not {"sort", "offset"} & sent.kwargs["params"].keys()
    with pytest.raises(ValueError):
        search("test", sort="popular_preview", offset=30)
    api.requests.get.assert_called_once()


def test_novel_comment_versions(api):
    page = dict(
        comments=[
            dict(id=7, user=None, date="2025-01-01", comment="test", has_replies=True)
        ],
        next_url=None,
        comment_access_control=0,
    )
    api.requests.get.return_value = ResponseFixture(200, text_data=json.dumps(page))
    result = api.novel_comments(1)
    assert result.total_comments is None and result.comments[0].has_replies
    assert result.comments[0].parent_comment is None
    assert api.requests.get.call_args.args[0].endswith("/v3/novel/comments")
    assert api.requests.get.call_args.kwargs["params"] == {"novel_id": 1}
    api.requests.get.return_value = ResponseFixture(
        200, text_data=json.dumps(dict(page, total_comments=5))
    )
    assert api.novel_comments(1, include_total_comments=True).total_comments == 5
    assert api.requests.get.call_args.args[0].endswith("/v1/novel/comments")


@pytest.mark.parametrize("flag", [True, False, None])
@pytest.mark.parametrize("prefix", ["https://app-api.pixiv.net/", "/", "", None])
def test_novel_comment_pagination(api, flag, prefix):
    version = 3 if flag is None else 1
    path = f"v{version}/novel/comments"
    url = (prefix + path if prefix is not None else "") + "?novel_id=7&offset=30#end"
    page = dict(comments=[], comment_access_control=0, next_url=url)
    api.requests.get.return_value = ResponseFixture(200, text_data=json.dumps(page))
    first = api.novel_comments(7, include_total_comments=flag)
    api.novel_comments(**api.parse_qs(first.next_url))
    call = api.requests.get.call_args
    assert call.args[0] == api.hosts + "/" + path
    expected = dict(novel_id="7", offset="30")
    if flag is not None:
        expected["include_total_comments"] = str(flag).lower()
    assert call.kwargs["params"] == expected


def test_comment_link_version_and_explicit_flag(api):
    url = "/v1/novel/comments?novel_id=7&offset=30"
    assert api.parse_qs(url)["include_total_comments"] == "false"
    assert (
        api.parse_qs(url + "&include_total_comments=true")["include_total_comments"]
        == "true"
    )
    assert "include_total_comments" not in api.parse_qs(
        "/v3/novel/comments?novel_id=7&offset=30&include_total_comments=false"
    )
    assert api.parse_qs("/v1/novel/comments?offset=") is None
    assert api.parse_qs("/v3/novel/comments?include_total_comments=true") is None
    page = dict(
        comments=[],
        comment_access_control=0,
        next_url=url + "&include_total_comments=false",
    )
    api.requests.get.return_value = ResponseFixture(200, text_data=json.dumps(page))
    first = api.novel_comments(7, include_total_comments=True)
    assert first.next_url == page["next_url"]


@pytest.mark.parametrize("kind", ["illust", "novel"])
@pytest.mark.parametrize("query_only", [False, True])
def test_relative_search_paging(api, kind, query_only):
    path = "" if query_only else f"v1/search/{kind}"
    url = path + "?word=C%2B%2B&lang=zh-cn&offset=30"
    payload = {kind + "s": [], "search_span_limit": 0, "next_url": url}
    api.requests.get.return_value = ResponseFixture(200, text_data=json.dumps(payload))
    search = getattr(api, "search_" + kind)
    first = search("C++", search_target=None, lang="zh-cn")
    search(**api.parse_qs(first.next_url))
    params = api.requests.get.call_args.kwargs["params"]
    assert "search_target" not in params
    assert params["word"] == "C++" and params["lang"] == "zh-cn"
    assert params["offset"] == "30"


@pytest.mark.parametrize("kind", ["illust", "novel"])
@pytest.mark.parametrize(
    "target", ["partial_match_for_tags", "exact_match_for_tags", "", None]
)
def test_manual_search_keeps_omitted_scope(api, kind, target):
    payload = {
        kind + "s": [],
        "search_span_limit": 0,
        "next_url": "?word=C%2B%2B&offset=30#end",
    }
    api.requests.get.return_value = ResponseFixture(200, text_data=json.dumps(payload))
    search = getattr(api, "search_" + kind)
    options = {} if target == "partial_match_for_tags" else {"search_target": target}
    first = search("C++", **options)
    assert first.next_url.endswith("#end")
    search(**api.parse_qs(first.next_url))
    sent = api.requests.get.call_args.kwargs["params"]
    assert sent["word"] == "C++" and sent["offset"] == "30"
    if target is None:
        assert "search_target" not in sent
    else:
        assert sent["search_target"] == target
    list(api.iter_pages("search_" + kind, word="C++", max_pages=2, **options))
    assert api.requests.get.call_args.kwargs["params"] == sent


def test_explicit_search_scope_in_link_takes_precedence(api):
    payload = dict(
        novels=[], search_span_limit=0, next_url="?word=x&offset=30&search_target="
    )
    api.requests.get.return_value = ResponseFixture(200, text_data=json.dumps(payload))
    first = api.search_novel("x", search_target="text")
    assert api.parse_qs(first.next_url)["search_target"] == ""


def test_malformed_legacy_comment_link_keeps_status(api):
    page = dict(comments=[], comment_access_control=0, next_url="https://[")
    api.requests.get.return_value = ResponseFixture(200, text_data=json.dumps(page))
    with pytest.raises(PixivError, match="pagination link") as error:
        api.novel_comments(7, include_total_comments=True)
    assert error.value.status_code == 200
    assert isinstance(error.value.__cause__, ValueError)


def test_search_target_scope(api):
    assert (
        api.parse_qs("v1/search/novel?word=x&search_target=text")["search_target"]
        == "text"
    )
    for path in ("", "v1/search/user"):
        assert api.parse_qs(path + "?word=x&offset=30") == {"word": "x", "offset": "30"}


@pytest.mark.parametrize("kind", ["illust", "novel"])
def test_empty_search_dates(api, kind):
    payload = {kind + "s": [], "search_span_limit": 0, "next_url": None}
    api.requests.get.return_value = ResponseFixture(200, text_data=json.dumps(payload))
    search = getattr(api, "search_" + kind)
    search("x", start_date="", end_date="", filter="", offset=0, search_ai_type=0)
    params = api.requests.get.call_args.kwargs["params"]
    assert not {"start_date", "end_date"} & params.keys()
    assert params["filter"] == "" and params["offset"] == params["search_ai_type"] == 0
    search("x", start_date="", end_date=date(2025, 1, 1))
    params = api.requests.get.call_args.kwargs["params"]
    assert "start_date" not in params and params["end_date"] == "2025-01-01"
