#!/usr/bin/env python
"""Explore PixivInk queries for illustrations, authors and novels."""

from __future__ import annotations

import os
import sys
from typing import Any

from pixivink import AppPixivAPI

sys.dont_write_bytecode = True

# Enabling this example adds a bookmark to the authenticated account.
_TEST_WRITE = False

# Optional request settings shared by all PixivInk calls in this example.
_REQUESTS_KWARGS: dict[str, Any] = {}


def _preview_illust(illusts: list[Any]) -> None:
    for illust in illusts[:1]:
        print(f">>> {illust.title}, large preview: {illust.image_urls.large}")


def _preview_novel(novels: list[Any]) -> None:
    for novel in novels[:1]:
        print(
            f">>> {novel.title}, text_length: {novel.text_length}, series: {novel.series}"
        )


def appapi_illust(aapi: AppPixivAPI) -> None:
    json_result = aapi.illust_detail(59580629)
    print(json_result)
    illust = json_result.illust
    print(f">>> {illust.title}, large preview: {illust.image_urls.large}")

    json_result = aapi.illust_comments(59580629)
    print(json_result)


def appapi_recommend(aapi: AppPixivAPI) -> None:
    json_result = aapi.illust_recommended()
    print(json_result)
    _preview_illust(json_result.illusts)

    # get next page
    next_qs = aapi.parse_qs(json_result.next_url)
    if next_qs is not None:
        json_result = aapi.illust_recommended(**next_qs)
        # print(json_result)
        _preview_illust(json_result.illusts)

    json_result = aapi.illust_related(59580629)
    print(json_result)
    _preview_illust(json_result.illusts)

    # get next page
    next_qs = aapi.parse_qs(json_result.next_url, previous={"illust_id": 59580629})
    if next_qs is not None:
        json_result = aapi.illust_related(**next_qs)
        # print(json_result)
        _preview_illust(json_result.illusts)


def appapi_users(aapi: AppPixivAPI) -> None:
    json_result = aapi.user_detail(275527)
    print(json_result)
    user = json_result.user
    print(f"{user.name}(@{user.account}) region={json_result.profile.region}")

    json_result = aapi.user_illusts(275527)
    print(json_result)
    _preview_illust(json_result.illusts)

    # get next page
    next_qs = aapi.parse_qs(json_result.next_url, previous={"user_id": 275527})
    if next_qs is not None:
        json_result = aapi.user_illusts(**next_qs)
        # print(json_result)
        _preview_illust(json_result.illusts)

    json_result = aapi.user_bookmarks_illust(2088434)
    print(json_result)
    _preview_illust(json_result.illusts)

    json_result = aapi.user_bookmarks_novel(42862448)
    print(json_result)
    _preview_novel(json_result.novels)

    json_result = aapi.user_following(7314824)
    print(json_result)
    for user_preview in json_result.user_previews[:1]:
        print(f">>> {user_preview.user.name}(@{user_preview.user.account})")

    next_qs = aapi.parse_qs(json_result.next_url, previous={"user_id": 7314824})
    if next_qs is not None:
        json_result = aapi.user_following(**next_qs)
        # print(json_result)
        for user_preview in json_result.user_previews[:1]:
            print(f">>> {user_preview.user.name}(@{user_preview.user.account})")

    json_result = aapi.user_follower(275527)
    print(json_result)

    json_result = aapi.user_mypixiv(275527)
    print(json_result)

    json_result = aapi.user_related(275527)
    print(json_result)

    json_result = aapi.user_bookmark_tags_illust(9373351)
    print(json_result)


def appapi_search(aapi: AppPixivAPI) -> None:
    first_tag: str = ""
    response = aapi.trending_tags_illust()
    for trend_tag in response.trend_tags[:10]:
        if not first_tag:
            first_tag = trend_tag.tag
        print(f"{trend_tag.tag} -  {trend_tag.illust.title}(id={trend_tag.illust.id})")

    json_result = aapi.search_illust(
        first_tag or "風景", search_target="partial_match_for_tags"
    )
    print(json_result)
    _preview_illust(json_result.illusts)

    # get next page
    next_qs = aapi.parse_qs(json_result.next_url)
    if next_qs is not None:
        json_result = aapi.search_illust(**next_qs)
        # print(json_result)
        _preview_illust(json_result.illusts)

    # novel
    json_result = aapi.search_novel("FGO", search_target="keyword", lang="zh-cn")
    print(json_result)
    for novel in json_result.novels[:1]:
        print(f">>> {novel.title}, cover: {novel.image_urls.large}")

    # get next page
    next_qs = aapi.parse_qs(json_result.next_url)
    if next_qs is not None:
        json_result = aapi.search_novel(**next_qs)
        # print(json_result)
        for novel in json_result.novels[:1]:
            print(f">>> {novel.title}, cover: {novel.image_urls.large}")

    json_result = aapi.search_illust(
        "AI生成", search_target="exact_match_for_tags", search_ai_type=1
    )
    # Pixiv filters the AI flag, independently of the tags supplied by the author.
    for illust in json_result.illusts[:1]:
        print(illust)


def appapi_user_search(aapi: AppPixivAPI) -> None:
    json_result = aapi.illust_ranking("day_male")
    if not json_result.illusts:
        return
    name = json_result.illusts[0].user.name
    print(f">>> {name}")

    json_result = aapi.search_user(name)
    print(json_result)
    for user in json_result.user_previews[:1]:
        _preview_illust(user.illusts)

    # get next page
    next_qs = aapi.parse_qs(json_result.next_url, previous={"word": name})
    if next_qs is not None:
        json_result = aapi.search_user(**next_qs)
        # print(json_result)
        for user in json_result.user_previews[:1]:
            _preview_illust(user.illusts)


def appapi_ranking(aapi: AppPixivAPI) -> None:
    json_result = aapi.illust_ranking("day_male")
    print(json_result)
    _preview_illust(json_result.illusts)

    # get next page
    next_qs = aapi.parse_qs(json_result.next_url, previous={"mode": "day_male"})
    if next_qs is not None:
        json_result = aapi.illust_ranking(**next_qs)
        # print(json_result)
        _preview_illust(json_result.illusts)

    # 2016-07-15 日的过去一周排行
    json_result = aapi.illust_ranking("week", date="2016-07-15")
    print(json_result)
    _preview_illust(json_result.illusts)


def appapi_auth_api(aapi: AppPixivAPI) -> None:
    json_result = aapi.illust_follow(req_auth=True)
    print(json_result)
    _preview_illust(json_result.illusts)

    # get next page
    next_qs = aapi.parse_qs(json_result.next_url)
    if next_qs is not None:
        json_result = aapi.illust_follow(req_auth=True, **next_qs)
        # print(json_result)
        _preview_illust(json_result.illusts)

    json_result = aapi.illust_recommended(req_auth=True)
    print(json_result)
    _preview_illust(json_result.illusts)


def appapi_bookmark_add(aapi: AppPixivAPI) -> None:
    illust_id = 74187223
    tags = ["Fate/GO", "50000users入り", "私服"]
    aapi.illust_bookmark_add(illust_id, tags=tags)
    json_result = aapi.illust_bookmark_detail(illust_id)
    print(json_result.bookmark_detail)
    tags_added = [
        tag.name for tag in json_result.bookmark_detail.tags if tag.is_registered
    ]
    print(f">>> {illust_id}, tags added: {tags_added}")


def appapi_novel(aapi: AppPixivAPI) -> None:
    json_result = aapi.novel_recommended()
    print(json_result)
    _preview_novel(json_result.novels)

    # get next page
    next_qs = aapi.parse_qs(json_result.next_url)
    if next_qs is not None:
        json_result = aapi.novel_recommended(**next_qs)
        _preview_novel(json_result.novels)

    json_result = aapi.user_novels(59216290)
    print(json_result)
    _preview_novel(json_result.novels)

    # get next page
    next_qs = aapi.parse_qs(json_result.next_url, previous={"user_id": 59216290})
    if next_qs is not None:
        json_result = aapi.user_novels(**next_qs)
        _preview_novel(json_result.novels)

    json_result = aapi.novel_series(1206600)
    print(json_result)
    detail = json_result.novel_series_detail
    print(f">>> {detail.title}, total_character_count: {detail.total_character_count}")

    # get next page
    next_qs = aapi.parse_qs(json_result.next_url, previous={"series_id": 1206600})
    if next_qs is not None:
        json_result = aapi.novel_series(**next_qs)
        detail = json_result.novel_series_detail
        print(
            f">>> {detail.title}, total_character_count: {detail.total_character_count}"
        )

    novel_id = 12438689
    novel = aapi.novel_detail(novel_id)
    print(novel)
    print(
        f">>> {novel.title}, text_length: {novel.text_length}, series: {novel.series}"
    )

    json_result = aapi.novel_text(novel_id)
    print(json_result)
    print(f">>> {novel.title}, novel_text: {json_result.novel_text}")

    json_result = aapi.novel_follow()
    print(json_result)
    _preview_novel(json_result.novels)

    # List the comments of the novel
    json_result = aapi.novel_comments(novel_id)
    print(f"Total comments = {novel.total_comments}")
    for comment in json_result.comments:
        author = comment.user.name if comment.user else "[unknown]"
        parent = comment.parent_comment
        if parent:
            recipient = parent.user.name if parent.user else "[unknown]"
            author = f"{author} replied to {recipient}"
        print(f"{author} at {comment.date} : {comment.comment}")


def main() -> None:
    aapi = AppPixivAPI(**_REQUESTS_KWARGS)

    aapi.auth(refresh_token=os.environ["PIXIV_REFRESH_TOKEN"])

    appapi_illust(aapi)
    appapi_recommend(aapi)
    appapi_users(aapi)
    appapi_search(aapi)
    appapi_user_search(aapi)
    appapi_ranking(aapi)
    if _TEST_WRITE:
        appapi_bookmark_add(aapi)
    appapi_novel(aapi)

    appapi_auth_api(aapi)


if __name__ == "__main__":
    main()
