"""Cursor handling shared by the synchronous and asynchronous clients."""

from __future__ import annotations

from contextvars import ContextVar
from inspect import signature
from typing import TYPE_CHECKING, Any, Iterator
from urllib.parse import urlencode

from .results import ApiResponse
from .utils import PixivError

if TYPE_CHECKING:
    from .aapi import AppPixivAPI

# Only explicit read methods can be repeated. Never dispatch a URL from a response.
COLLECTIONS = {
    "illusts": "search_illust illust_ranking illust_related illust_follow illust_new illust_recommended illust_series illust_mypixiv manga_recommended user_illusts user_bookmarks_illust",
    "novels": "search_novel novel_ranking novel_new novel_follow novel_recommended novel_series user_novels user_bookmarks_novel",
    "comments": "illust_comments novel_comments illust_comment_replies novel_comment_replies",
    "user_previews": "user_related user_recommended user_following user_follower user_mypixiv search_user",
    "users": "illust_bookmark_users novel_bookmark_users user_list",
    "bookmark_tags": "user_bookmark_tags_illust user_bookmark_tags_novel",
    "spotlight_articles": "spotlight_articles",
    "illust_series_details": "user_illust_series",
    "novel_series_details": "user_novel_series",
    "marked_novels": "novel_markers",
    "series": "watchlist_manga watchlist_novel",
    "notifications": "notification_list notification_view_more",
    "categorized_info.info_list": "info_list",
}
PAGE_FIELDS = {
    method: key for key, names in COLLECTIONS.items() for method in names.split()
}


# Scope the history to one fetch, never to the session or a suspended iterator.
_page_history: ContextVar[set[str] | None] = ContextVar("page_history", default=None)


def check_page_request(url: str, params: dict[str, Any] | None) -> None:
    seen = _page_history.get()
    if seen is None:
        return
    # Consume this check before auth, retries or user response hooks can run.
    _page_history.set(None)
    fields = sorted((k, v) for k, v in (params or {}).items() if v is not None)
    marker = url + "?" + urlencode(fields, doseq=True)
    if marker in seen:
        raise PixivError("Repeated pagination cursor.")
    seen.add(marker)


def check_limit(value: int | None) -> None:
    if value is not None and (type(value) is not int or value < 0):
        raise ValueError("Limits must be non-negative integers or None.")


def pages(
    client: AppPixivAPI, method: str, max_pages: int | None, params: dict[str, Any]
) -> Iterator[ApiResponse]:
    check_limit(max_pages)
    if method not in PAGE_FIELDS:
        raise ValueError("Expected a paginated read method.")
    fetch = getattr(client, method)
    allowed = set(signature(fetch).parameters)
    seen: set[str] = set()
    count = 0
    while max_pages is None or count < max_pages:
        token = _page_history.set(seen)
        try:
            page = ApiResponse(fetch(**params))
        finally:
            _page_history.reset(token)
        yield page
        count += 1
        if count == max_pages:
            return
        cursor = client.parse_qs(page.next_url, previous=params)
        if cursor is None:
            return
        if cursor.keys() - allowed:
            raise PixivError("Unsupported pagination parameters.")
        # Unlike the illustration and novel feeds, manga accepts only a boolean flag.
        if method == "manga_recommended" and isinstance(
            cursor.get("include_privacy_policy"), list
        ):
            raise PixivError("Invalid pagination array parameter.")
        params = cursor
