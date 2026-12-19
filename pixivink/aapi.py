# To keep code compatibility with previous versions:
# ruff: noqa: A002: Function argument `filter` is shadowing a Python builtin
# To keep code compatibility with previous versions:
# ruff: noqa: ARG002: Unused method argument: `req_auth`

from __future__ import annotations

import datetime as dt
import json
import re
import urllib.parse as up
from itertools import islice
from pathlib import Path
from typing import Any, Iterable, Iterator, Literal, Union

try:
    # Python>=3.10
    from typing import TypeAlias
except ImportError:
    from typing_extensions import TypeAlias

from pydantic import ValidationError
from requests.structures import CaseInsensitiveDict

from . import models
from .api import BasePixivAPI
from .downloads import DownloadResult, downloads
from .models import ModelT
from .pagination import PAGE_FIELDS, check_limit, check_page_request, pages
from .policy import RequestPolicy
from .results import ApiResponse
from .utils import JsonDict, ParamDict, ParsedJson, PixivError, Response

# from typeguard import typechecked
_FILTER: TypeAlias = Literal["for_ios", "for_android", ""]
_TYPE: TypeAlias = Literal["illust", "manga", ""]
_RESTRICT: TypeAlias = Literal["public", "private", ""]
_CONTENT_TYPE: TypeAlias = Literal["illust", "manga", ""]
_MODE: TypeAlias = Literal[
    "day",
    "week",
    "month",
    "day_male",
    "day_female",
    "week_original",
    "week_rookie",
    "day_manga",
    "day_r18",
    "day_male_r18",
    "day_female_r18",
    "week_r18",
    "week_r18g",
    "",
]
_SEARCH_TARGET: TypeAlias = Literal[
    "partial_match_for_tags",
    "exact_match_for_tags",
    "title_and_caption",
    "keyword",
    "text",
    "",
]
_SORT: TypeAlias = Literal["date_desc", "date_asc", "popular_desc", ""]
_ILLUST_SORT: TypeAlias = Literal[
    _SORT, "popular_preview", "popular_male_desc", "popular_female_desc"
]
_NOVEL_SORT: TypeAlias = Literal[_SORT, "popular_preview"]
_DURATION: TypeAlias = Literal[
    "within_last_day", "within_last_week", "within_last_month", "", None
]
_BOOL: TypeAlias = Literal["true", "false"]

DateOrStr = Union[dt.date, str]

# Only these pagination arguments accept a list in the public method signature.
_ARRAY_PARAMS = {
    "viewed",
    "seed_illust_ids",
    "already_recommended",
    "bookmark_illust_ids",
    "include_privacy_policy",
}

# Empty filters can override endpoint defaults. Ignore blank cursors and IDs.
_ALLOW_BLANK = {
    "filter",
    "type",
    "restrict",
    "content_type",
    "sort",
    "mode",
    "search_target",
    "duration",
    "tag",
}


# App-API (6.x - app-api.pixiv.net)
# noinspection PyShadowingBuiltins
# @typechecked
class AppPixivAPI(BasePixivAPI):
    """PixivInk client for illustrations, novels, users and bookmarks."""

    def __init__(
        self, *, policy: RequestPolicy | None = None, **requests_kwargs: Any
    ) -> None:
        """Pass default request options to the HTTP client."""
        super().__init__(policy=policy, **requests_kwargs)

    def iter_pages(
        self, method: str, *, max_pages: int | None = None, **params: Any
    ) -> Iterator[ApiResponse]:
        """Yield normalized pages lazily, preserving query options across cursors."""
        return pages(self, method, max_pages, params)

    def iter_items(
        self,
        method: str,
        *,
        key: str | None = None,
        limit: int | None = None,
        max_pages: int | None = None,
        **params: Any,
    ) -> Iterator[Any]:
        """Yield collection entries in server order without prefetching."""
        check_limit(limit)
        results = self.iter_pages(method, max_pages=max_pages, **params)
        items = (
            item for page in results for item in page.items(key or PAGE_FIELDS[method])
        )
        return islice(items, limit)

    def download_many(
        self, urls: Iterable[str], *, path: str | Path = ".", replace: bool = False
    ) -> list[DownloadResult]:
        """Download sequentially, collecting a status for each URL in input order."""
        return list(downloads(self, urls, Path(path), replace))

    # noinspection HttpUrlsUsage
    def set_api_proxy(self, proxy_hosts: str = "http://app-api.pixivlite.com") -> None:
        """Set the base URL for Pixiv App API requests."""
        self.hosts = proxy_hosts

    # Check auth and set BearerToken to headers
    def no_auth_requests_call(
        self,
        method: str,
        url: str,
        headers: ParamDict = None,
        params: ParamDict = None,
        data: ParamDict = None,
        req_auth: bool = True,
        *,
        files: ParamDict = None,
    ) -> Response:
        if method == "GET":
            check_page_request(url, params)
        headers_ = CaseInsensitiveDict(headers or {})
        if self.hosts != "https://app-api.pixiv.net":
            headers_["host"] = "app-api.pixiv.net"
        if "user-agent" not in headers_:
            # Set User-Agent if not provided
            headers_["app-os"] = "ios"
            headers_["app-os-version"] = "14.6"
            headers_["user-agent"] = "PixivIOSApp/7.13.3 (iOS 14.6; iPhone13,2)"

        if req_auth:
            self.require_auth()
            headers_["Authorization"] = f"Bearer {self.access_token}"
            if (
                self.policy.auto_refresh
                and self.refresh_token
                and self.hosts == "https://app-api.pixiv.net"
                and url.startswith(self.hosts + "/")
            ):
                return self._request(
                    method, url, headers_, params, data, False, files, refresh=True
                )
        if files is not None:
            return self.requests_call(method, url, headers_, params, data, files=files)
        return self.requests_call(method, url, headers_, params, data)

    def parse_result(self, res: Response) -> ParsedJson:
        data = self._json_response(res)
        if isinstance(data, dict) and isinstance(data.get("next_url"), str):
            # Validate while the HTTP status is still available to the caller.
            try:
                self.parse_qs(data["next_url"])
            except PixivError as exc:
                exc.status_code = res.status_code
                raise
        return data

    def _load_result(self, res: Response, model: type[ModelT], /) -> ModelT:
        return self._load_model(self.parse_result(res), model, res)

    @staticmethod
    def _load_model(data: ParsedJson, model: type[ModelT], res: Response) -> ModelT:
        try:
            return model.model_validate(data)
        except ValidationError as e:
            msg = f"Invalid {model.__name__} response."
            raise PixivError(msg, res.headers, data, res.status_code) from e

    @classmethod
    def format_bool(cls, bool_value: bool | str | None) -> _BOOL:
        if isinstance(bool_value, bool):
            return "true" if bool_value else "false"
        if isinstance(bool_value, str) and bool_value.lower() in {"true", "1"}:
            return "true"
        return "false"

    @classmethod
    def _format_date(cls, date: DateOrStr) -> str:
        if isinstance(date, dt.date):
            return dt.date.isoformat(date)
        # `Pixiv` raises an error if the date is not in the format `YYYY-MM-DD`
        assert isinstance(date, str)
        return date

    @staticmethod
    def _split_page_url(url: str) -> up.SplitResult:
        try:
            return up.urlsplit(url)
        except ValueError as exc:
            raise PixivError("Invalid pagination link.") from exc

    @staticmethod
    def _page_params(query: str) -> dict[str, str | list[str] | None]:
        result_qs: dict[str, str | list[str] | None] = {}
        for key, value in up.parse_qsl(query, keep_blank_values=True):
            if not key or (not value and key not in _ALLOW_BLANK):
                continue
            # Preserve the order of both viewed[] and viewed[0], viewed[1].
            if "[" in key and key.endswith("]"):
                name = key.split("[", 1)[0]
                values = result_qs.get(name)
                if name not in _ARRAY_PARAMS or isinstance(values, str):
                    raise PixivError("Invalid pagination array parameter.")
                if isinstance(values, list):
                    values.append(value)
                else:
                    result_qs[name] = [value]
            else:
                if isinstance(result_qs.get(key), list):
                    raise PixivError("Invalid pagination array parameter.")
                result_qs[key] = value
        return result_qs

    @classmethod
    def parse_qs(
        cls, next_url: str | None, *, previous: dict[str, Any] | None = None
    ) -> dict[str, Any] | None:
        """Merge an optional previous query with the next cursor, retaining caller auth."""
        if not next_url:
            return None
        parsed = cls._split_page_url(next_url)
        result_qs = cls._page_params(parsed.query)
        path = parsed.path.strip("/")
        result_qs.pop("req_auth", None)
        if path == "v3/novel/comments":
            result_qs.pop("include_total_comments", None)
        if not any(result_qs.values()):
            return None
        merged = {**(previous or {}), **result_qs}
        if path in ("v1/search/illust", "v1/search/novel") and previous is None:
            # A standalone search URL without a scope requests keyword matches.
            merged.setdefault("search_target", None)
        elif (
            path == "v1/novel/comments" and merged.get("include_total_comments") is None
        ):
            merged["include_total_comments"] = "false"
        elif path == "v3/novel/comments":
            merged.pop("include_total_comments", None)
        return merged

    @classmethod
    def _page_url(
        cls, next_url: str | None, path: str, **defaults: str | int | None
    ) -> str | None:
        if not next_url:
            return next_url
        # A bare query cannot distinguish work searches from user searches.
        if next_url.startswith("?"):
            next_url = path + next_url
        link = cls._split_page_url(next_url)
        if link.path.strip("/") != path.strip("/"):
            return next_url
        query = cls._page_params(link.query)
        if not any(query.values()):
            return next_url
        missing = {
            key: value
            for key, value in defaults.items()
            if value is not None and key not in query
        }
        if not missing:
            return next_url
        return link._replace(query=f"{link.query}&{up.urlencode(missing)}").geturl()

    def _query_params(self, params: dict[str, Any]) -> dict[str, Any]:
        query = {}
        for key, value in params.items():
            if value is None:
                continue
            if isinstance(value, dt.date):
                value = self._format_date(value)
            elif isinstance(value, bool):
                value = self.format_bool(value)
            query[key] = value
        return query

    def _get_response(self, path: str, req_auth: bool, **params: Any) -> Response:
        return self.no_auth_requests_call(
            "GET",
            f"{self.hosts}/{path}",
            params=self._query_params(params),
            req_auth=req_auth,
        )

    def _get(self, path: str, req_auth: bool, **params: Any) -> ParsedJson:
        return self.parse_result(self._get_response(path, req_auth, **params))

    def _post(self, path: str, req_auth: bool, **fields: Any) -> ParsedJson:
        data = {key: value for key, value in fields.items() if value is not None}
        response = self.no_auth_requests_call(
            "POST", f"{self.hosts}/{path}", data=data, req_auth=req_auth
        )
        return self._post_result(response)

    def _post_result(self, response: Response) -> ParsedJson:
        if response.status_code == 204:
            return None
        return self.parse_result(response)

    # 用户详情
    def user_detail(
        self,
        user_id: int | str,
        filter: _FILTER = "for_ios",
        req_auth: bool = True,
        *,
        version: Literal[1, 2] = 2,
    ) -> models.UserInfoDetailed:
        """Fetch a profile. Use version=1 for legacy fields such as public bookmark totals."""
        if version not in (1, 2):
            raise ValueError("Unsupported user detail version.")
        url = f"{self.hosts}/v{version}/user/detail"
        params = {
            "user_id": user_id,
            "filter": filter,
        }
        r = self.no_auth_requests_call("GET", url, params=params, req_auth=req_auth)
        return self._load_result(r, models.UserInfoDetailed)

    # 用户作品列表
    ## type: [illust, manga]
    def user_illusts(
        self,
        user_id: int | str,
        type: _TYPE = "illust",
        filter: _FILTER = "for_ios",
        offset: int | str | None = None,
        req_auth: bool = True,
    ) -> models.UserIllustrations:
        url = f"{self.hosts}/v1/user/illusts"
        params = {
            "user_id": user_id,
            "filter": filter,
        }
        if type is not None:
            params["type"] = type
        if offset is not None:
            params["offset"] = offset
        r = self.no_auth_requests_call("GET", url, params=params, req_auth=req_auth)
        return self._load_result(r, models.UserIllustrations)

    # 用户收藏作品列表
    # tag: 从 user_bookmark_tags_illust 获取的收藏标签
    def user_bookmarks_illust(
        self,
        user_id: int | str,
        restrict: _RESTRICT = "public",
        filter: _FILTER = "for_ios",
        max_bookmark_id: int | str | None = None,
        tag: str | None = None,
        req_auth: bool = True,
    ) -> models.UserBookmarksIllustrations:
        url = f"{self.hosts}/v1/user/bookmarks/illust"
        params = {
            "user_id": user_id,
            "restrict": restrict,
            "filter": filter,
        }
        if max_bookmark_id is not None:
            params["max_bookmark_id"] = max_bookmark_id
        if tag is not None:
            params["tag"] = tag
        r = self.no_auth_requests_call("GET", url, params=params, req_auth=req_auth)
        return self._load_result(r, models.UserBookmarksIllustrations)

    # 用户收藏小说列表
    def user_bookmarks_novel(
        self,
        user_id: int | str,
        restrict: _RESTRICT = "public",
        filter: _FILTER = "for_ios",
        max_bookmark_id: int | str | None = None,
        tag: str | None = None,
        req_auth: bool = True,
    ) -> models.UserBookmarksNovel:
        url = f"{self.hosts}/v1/user/bookmarks/novel"
        params = {
            "user_id": user_id,
            "restrict": restrict,
            "filter": filter,
        }
        if max_bookmark_id is not None:
            params["max_bookmark_id"] = max_bookmark_id
        if tag is not None:
            params["tag"] = tag
        r = self.no_auth_requests_call("GET", url, params=params, req_auth=req_auth)
        return self._load_result(r, models.UserBookmarksNovel)

    def user_related(
        self,
        seed_user_id: int | str,
        filter: _FILTER = "for_ios",
        offset: int | str | None = None,
        req_auth: bool = True,
    ) -> ParsedJson:
        url = f"{self.hosts}/v1/user/related"
        params = {
            "filter": filter,
            # Pixiv warns to put seed_user_id at the end -> put offset here
            "offset": offset if offset else 0,
            "seed_user_id": seed_user_id,
        }
        r = self.no_auth_requests_call("GET", url, params=params, req_auth=req_auth)
        return self.parse_result(r)

    def user_recommended(
        self,
        filter: _FILTER = "for_ios",
        offset: int | str | None = None,
        req_auth: bool = True,
    ) -> ParsedJson:
        url = f"{self.hosts}/v1/user/recommended"
        params = {
            "filter": filter,
        }
        if offset is not None:
            params["offset"] = offset  # type: ignore[assignment]

        r = self.no_auth_requests_call("GET", url, params=params, req_auth=req_auth)
        return self.parse_result(r)

    # 关注用户的新作
    # restrict: [public, private, all]
    def illust_follow(
        self,
        restrict: Literal[_RESTRICT, "all"] = "public",
        offset: int | str | None = None,
        req_auth: bool = True,
    ) -> ParsedJson:
        url = f"{self.hosts}/v2/illust/follow"
        params: dict[str, str | int] = {
            "restrict": restrict,
        }
        if offset is not None:
            params["offset"] = offset
        r = self.no_auth_requests_call("GET", url, params=params, req_auth=req_auth)
        return self.parse_result(r)

    # 插画或漫画详情
    def illust_detail(
        self,
        illust_id: int | str,
        req_auth: bool = True,
        *,
        filter: _FILTER | None = None,
    ) -> ParsedJson:
        return self._get(
            "v1/illust/detail", req_auth, illust_id=illust_id, filter=filter
        )

    # 作品评论
    def illust_comments(
        self,
        illust_id: int | str,
        offset: int | str | None = None,
        include_total_comments: str | bool | None = None,
        req_auth: bool = True,
    ) -> ParsedJson:
        """Fetch comments. Pixiv v3 no longer supplies a total count."""
        url = f"{self.hosts}/v3/illust/comments"
        params = {
            "illust_id": illust_id,
        }
        if offset is not None:
            params["offset"] = offset
        r = self.no_auth_requests_call("GET", url, params=params, req_auth=req_auth)
        page = self.parse_result(r)
        if (
            not isinstance(page, dict)
            or not isinstance(page.get("comments"), list)
            or any(not isinstance(item, dict) for item in page["comments"])
            or (
                page.get("next_url") is not None
                and not isinstance(page["next_url"], str)
            )
        ):
            raise PixivError(
                "Invalid illustration comments response.",
                r.headers,
                page,
                r.status_code,
            )
        return page

    # 相关作品列表
    def illust_related(
        self,
        illust_id: int | str,
        filter: _FILTER = "for_ios",
        seed_illust_ids: int | str | list[str] | None = None,
        offset: int | str | None = None,
        viewed: str | list[str] | None = None,
        req_auth: bool = True,
    ) -> ParsedJson:
        url = f"{self.hosts}/v2/illust/related"
        params: dict[str, Any] = {
            "illust_id": illust_id,
            "filter": filter,
            "offset": offset,
        }
        if isinstance(seed_illust_ids, (int, str)):
            params["seed_illust_ids[]"] = [seed_illust_ids]
        elif isinstance(seed_illust_ids, list):
            params["seed_illust_ids[]"] = seed_illust_ids
        if isinstance(viewed, str):
            params["viewed[]"] = [viewed]
        elif isinstance(viewed, list):
            params["viewed[]"] = viewed
        r = self.no_auth_requests_call("GET", url, params=params, req_auth=req_auth)
        return self.parse_result(r)

    # 插画推荐 (Home - Main)
    # content_type: [illust, manga]
    def illust_recommended(
        self,
        content_type: _CONTENT_TYPE = "illust",
        include_ranking_label: bool | str = True,
        filter: _FILTER = "for_ios",
        max_bookmark_id_for_recommend: int | str | None = None,
        min_bookmark_id_for_recent_illust: int | str | None = None,
        offset: int | str | None = None,
        include_ranking_illusts: str | bool | None = None,
        bookmark_illust_ids: str | list[int | str] | None = None,
        include_privacy_policy: bool | str | list[int | str] | None = None,
        viewed: str | list[str] | None = None,
        req_auth: bool = True,
    ) -> ParsedJson:
        """Fetch recommendations. Only the logged-out endpoint uses bookmark_illust_ids."""
        if req_auth:
            url = f"{self.hosts}/v1/illust/recommended"
        else:
            url = f"{self.hosts}/v1/illust/recommended-nologin"
        params: dict[str, Any] = {
            "content_type": content_type,
            "include_ranking_label": self.format_bool(include_ranking_label),
            "filter": filter,
        }
        if max_bookmark_id_for_recommend is not None:
            params["max_bookmark_id_for_recommend"] = max_bookmark_id_for_recommend
        if min_bookmark_id_for_recent_illust is not None:
            params["min_bookmark_id_for_recent_illust"] = (
                min_bookmark_id_for_recent_illust
            )
        if offset is not None:
            params["offset"] = offset
        if include_ranking_illusts is not None:
            params["include_ranking_illusts"] = self.format_bool(
                include_ranking_illusts
            )
        if isinstance(viewed, str):
            params["viewed[]"] = [viewed]
        elif isinstance(viewed, list):
            params["viewed[]"] = viewed

        if not req_auth and isinstance(bookmark_illust_ids, (str, list)):
            params["bookmark_illust_ids"] = (
                ",".join(str(iid) for iid in bookmark_illust_ids)
                if isinstance(bookmark_illust_ids, list)
                else bookmark_illust_ids
            )

        if include_privacy_policy is not None:
            params["include_privacy_policy"] = (
                self.format_bool(include_privacy_policy)
                if isinstance(include_privacy_policy, bool)
                else include_privacy_policy
            )

        r = self.no_auth_requests_call("GET", url, params=params, req_auth=req_auth)
        return self.parse_result(r)

    # 小说作品评论
    def novel_comments(
        self,
        novel_id: int | str,
        offset: int | str | None = None,
        include_total_comments: str | bool | None = None,
        req_auth: bool = True,
    ) -> models.NovelComments:
        """Fetch v3 comments. Explicit include_total_comments selects the legacy v1 format."""
        version = 3 if include_total_comments is None else 1
        path = f"/v{version}/novel/comments"
        url = self.hosts + path
        params = {
            "novel_id": novel_id,
        }
        if offset is not None:
            params["offset"] = offset
        flag = None
        if include_total_comments is not None:
            flag = self.format_bool(include_total_comments)
            params["include_total_comments"] = flag
        r = self.no_auth_requests_call("GET", url, params=params, req_auth=req_auth)
        page = self._load_result(r, models.NovelComments)
        page.next_url = self._page_url(
            page.next_url, path, novel_id=novel_id, include_total_comments=flag
        )
        return page

    # 小说推荐
    def novel_recommended(
        self,
        include_ranking_label: bool | str = True,
        filter: _FILTER = "for_ios",
        offset: int | str | None = None,
        include_ranking_novels: str | bool | None = None,
        already_recommended: str | list[str] | None = None,
        max_bookmark_id_for_recommend: int | str | None = None,
        include_privacy_policy: bool | str | list[int | str] | None = None,
        req_auth: bool = True,
    ) -> ParsedJson:
        url = f"{self.hosts}/v1/novel/recommended"
        params: dict[str, Any] = {
            "include_ranking_label": self.format_bool(include_ranking_label),
            "filter": filter,
        }
        if offset is not None:
            params["offset"] = offset
        if include_ranking_novels is not None:
            params["include_ranking_novels"] = self.format_bool(include_ranking_novels)
        if max_bookmark_id_for_recommend is not None:
            params["max_bookmark_id_for_recommend"] = max_bookmark_id_for_recommend
        if already_recommended:
            if isinstance(already_recommended, str):
                params["already_recommended"] = already_recommended
            elif isinstance(already_recommended, list):
                params["already_recommended"] = ",".join(
                    str(iid) for iid in already_recommended
                )
        if include_privacy_policy is not None:
            params["include_privacy_policy"] = (
                self.format_bool(include_privacy_policy)
                if isinstance(include_privacy_policy, bool)
                else include_privacy_policy
            )

        r = self.no_auth_requests_call("GET", url, params=params, req_auth=req_auth)
        return self.parse_result(r)

    # 作品排行
    # mode: [day, week, month, day_male, day_female, week_original, week_rookie, day_manga]
    # date: '2016-08-01'
    # mode (Past): [day, week, month, day_male, day_female, week_original, week_rookie,
    #               day_r18, day_male_r18, day_female_r18, week_r18, week_r18g]
    def illust_ranking(
        self,
        mode: _MODE = "day",
        filter: _FILTER = "for_ios",
        date: DateOrStr | None = None,
        offset: int | str | None = None,
        req_auth: bool = True,
    ) -> ParsedJson:
        url = f"{self.hosts}/v1/illust/ranking"
        params: dict[str, Any] = {
            "mode": mode,
            "filter": filter,
        }
        if date:
            params["date"] = self._format_date(date)
        if offset is not None:
            params["offset"] = offset
        r = self.no_auth_requests_call("GET", url, params=params, req_auth=req_auth)
        return self.parse_result(r)

    def trending_tags_illust(
        self,
        filter: _FILTER = "for_ios",
        req_auth: bool = True,
        *,
        include_translated_tag_results: _BOOL | bool | None = None,
    ) -> ParsedJson:
        return self._get(
            "v1/trending-tags/illust",
            req_auth,
            filter=filter,
            include_translated_tag_results=include_translated_tag_results,
        )

    def trending_tags_novel(
        self,
        filter: _FILTER = "for_ios",
        req_auth: bool = True,
        *,
        include_translated_tag_results: _BOOL | bool | None = None,
    ) -> ParsedJson:
        return self._get(
            "v1/trending-tags/novel",
            req_auth,
            filter=filter,
            include_translated_tag_results=include_translated_tag_results,
        )

    def search_options(
        self,
        word: str,
        search_target: _SEARCH_TARGET | None = "partial_match_for_tags",
        merge_plain_keyword_results: _BOOL | bool = True,
        include_translated_tag_results: _BOOL | bool = True,
        search_ai_type: Literal[0, 1] | None = 0,
        req_auth: bool = True,
    ) -> ParsedJson:
        """Get available language codes, tools, novel genres and bookmark ranges."""
        return self._get(
            "v1/search/options",
            req_auth,
            word=word,
            search_target=search_target,
            merge_plain_keyword_results=self.format_bool(merge_plain_keyword_results),
            include_translated_tag_results=self.format_bool(
                include_translated_tag_results
            ),
            search_ai_type=search_ai_type,
        )

    def search_autocomplete(
        self,
        word: str,
        merge_plain_keyword_results: _BOOL | bool = True,
        req_auth: bool = True,
    ) -> ParsedJson:
        return self._get(
            "v2/search/autocomplete",
            req_auth,
            word=word,
            merge_plain_keyword_results=self.format_bool(merge_plain_keyword_results),
        )

    def _search(
        self, kind: str, req_auth: bool, **params: Any
    ) -> tuple[Response, dict[str, Any]]:
        # Popular previews are a separate, single-page resource.
        if params["sort"] == "popular_preview":
            if params["offset"] not in (0, "0", None):
                raise ValueError("Popular previews do not support pagination.")
            del params["sort"], params["offset"]
            kind = f"popular-preview/{kind}"
        for key in (
            "merge_plain_keyword_results",
            "include_translated_tag_results",
            "include_potential_violation_works",
            "is_original_only",
            "is_replaceable_only",
        ):
            if params.get(key) is not None:
                params[key] = self.format_bool(params[key])
        for key in ("start_date", "end_date"):
            if params[key] == "":
                del params[key]
        for key in ("bookmark_num_min", "bookmark_num_max"):
            if params[key] == "*":
                del params[key]
        query = self._query_params(params)
        response = self.no_auth_requests_call(
            "GET", f"{self.hosts}/v1/search/{kind}", params=query, req_auth=req_auth
        )
        return response, {k: v for k, v in query.items() if k != "offset"}

    def search_illust(
        self,
        word: str,
        search_target: _SEARCH_TARGET | None = "partial_match_for_tags",
        sort: _ILLUST_SORT = "date_desc",
        duration: _DURATION = None,
        start_date: DateOrStr | None = None,
        end_date: DateOrStr | None = None,
        filter: _FILTER = "for_ios",
        search_ai_type: Literal[0, 1] | None = None,
        offset: int | str | None = None,
        req_auth: bool = True,
        *,
        lang: str | None = None,
        bookmark_num_min: int | str | None = None,
        bookmark_num_max: int | str | None = None,
        include_potential_violation_works: _BOOL | bool | None = None,
        merge_plain_keyword_results: _BOOL | bool | None = None,
        include_translated_tag_results: _BOOL | bool | None = None,
        tool: str | None = None,
        ratio_pattern: Literal["landscape", "portrait", "square"] | None = None,
        content_type: str | None = None,
        width_min: int | str | None = None,
        width_max: int | str | None = None,
        height_min: int | str | None = None,
        height_max: int | str | None = None,
    ) -> models.SearchIllustrations:
        """Search illustrations and manga. Use lang for work language and search_ai_type=1 to exclude AI works."""
        r, query = self._search(
            "illust",
            req_auth,
            word=word,
            search_target=search_target,
            sort=sort,
            duration=duration,
            start_date=start_date,
            end_date=end_date,
            filter=filter,
            search_ai_type=search_ai_type,
            offset=offset,
            lang=lang,
            bookmark_num_min=bookmark_num_min,
            bookmark_num_max=bookmark_num_max,
            include_potential_violation_works=include_potential_violation_works,
            merge_plain_keyword_results=merge_plain_keyword_results,
            include_translated_tag_results=include_translated_tag_results,
            tool=tool,
            ratio_pattern=ratio_pattern,
            content_type=content_type,
            width_min=width_min,
            width_max=width_max,
            height_min=height_min,
            height_max=height_max,
        )
        page = self._load_result(r, models.SearchIllustrations)
        page.next_url = self._page_url(page.next_url, "/v1/search/illust", **query)
        return page

    def search_novel(
        self,
        word: str,
        search_target: _SEARCH_TARGET | None = "partial_match_for_tags",
        sort: _NOVEL_SORT = "date_desc",
        merge_plain_keyword_results: _BOOL | bool = "true",
        include_translated_tag_results: _BOOL | bool = "true",
        start_date: DateOrStr | None = None,
        end_date: DateOrStr | None = None,
        filter: str | None = None,
        search_ai_type: Literal[0, 1] | None = None,
        offset: int | str | None = None,
        req_auth: bool = True,
        *,
        lang: str | None = None,
        bookmark_num_min: int | str | None = None,
        bookmark_num_max: int | str | None = None,
        include_potential_violation_works: _BOOL | bool | None = None,
        genre: int | str | None = None,
        is_original_only: _BOOL | bool | None = None,
        is_replaceable_only: _BOOL | bool | None = None,
        text_length_min: int | str | None = None,
        text_length_max: int | str | None = None,
        word_count_min: int | str | None = None,
        word_count_max: int | str | None = None,
        reading_time_min: int | str | None = None,
        reading_time_max: int | str | None = None,
    ) -> models.SearchNovel:
        """Search novels. Use lang for work language and search_ai_type=1 to exclude AI works."""
        r, query = self._search(
            "novel",
            req_auth,
            word=word,
            search_target=search_target,
            sort=sort,
            merge_plain_keyword_results=merge_plain_keyword_results,
            include_translated_tag_results=include_translated_tag_results,
            start_date=start_date,
            end_date=end_date,
            filter=filter,
            search_ai_type=search_ai_type,
            offset=offset,
            lang=lang,
            bookmark_num_min=bookmark_num_min,
            bookmark_num_max=bookmark_num_max,
            include_potential_violation_works=include_potential_violation_works,
            genre=genre,
            is_original_only=is_original_only,
            is_replaceable_only=is_replaceable_only,
            text_length_min=text_length_min,
            text_length_max=text_length_max,
            word_count_min=word_count_min,
            word_count_max=word_count_max,
            reading_time_min=reading_time_min,
            reading_time_max=reading_time_max,
        )
        page = self._load_result(r, models.SearchNovel)
        page.next_url = self._page_url(page.next_url, "/v1/search/novel", **query)
        return page

    def search_user(
        self,
        word: str,
        sort: _SORT = "date_desc",
        duration: _DURATION = None,
        filter: _FILTER = "for_ios",
        offset: int | str | None = None,
        req_auth: bool = True,
    ) -> ParsedJson:
        url = f"{self.hosts}/v1/search/user"
        params: dict[str, Any] = {
            "word": word,
            "sort": sort,
            "filter": filter,
        }
        if duration is not None:
            params["duration"] = duration
        if offset is not None:
            params["offset"] = offset
        r = self.no_auth_requests_call("GET", url, params=params, req_auth=req_auth)
        return self.parse_result(r)

    # 作品收藏详情
    def illust_bookmark_detail(
        self, illust_id: int | str, req_auth: bool = True
    ) -> ParsedJson:
        url = f"{self.hosts}/v2/illust/bookmark/detail"
        params = {
            "illust_id": illust_id,
        }
        r = self.no_auth_requests_call("GET", url, params=params, req_auth=req_auth)
        return self.parse_result(r)

    # 新增收藏
    def illust_bookmark_add(
        self,
        illust_id: int | str,
        restrict: _RESTRICT = "public",
        tags: str | list[str] | None = None,
        req_auth: bool = True,
    ) -> ParsedJson:
        return self._post(
            "v2/illust/bookmark/add",
            req_auth,
            illust_id=illust_id,
            restrict=restrict,
            **{"tags[]": tags},
        )

    # 删除收藏
    def illust_bookmark_delete(
        self, illust_id: int | str, req_auth: bool = True
    ) -> ParsedJson:
        return self._post("v1/illust/bookmark/delete", req_auth, illust_id=illust_id)

    # 关注用户
    def user_follow_add(
        self,
        user_id: int | str,
        restrict: _RESTRICT = "public",
        req_auth: bool = True,
    ) -> ParsedJson:
        return self._post(
            "v1/user/follow/add", req_auth, user_id=user_id, restrict=restrict
        )

    # 取消关注用户
    def user_follow_delete(
        self, user_id: int | str, req_auth: bool = True
    ) -> ParsedJson:
        return self._post("v1/user/follow/delete", req_auth, user_id=user_id)

    # 设置用户选项中是否展现AI生成作品
    def user_edit_ai_show_settings(
        self, setting: _BOOL | bool, req_auth: bool = True
    ) -> ParsedJson:
        return self._post(
            "v1/user/ai-show-settings/edit",
            req_auth,
            show_ai=self.format_bool(setting) if isinstance(setting, bool) else setting,
        )

    # 用户收藏标签列表
    def user_bookmark_tags_illust(
        self,
        user_id: int | str,
        restrict: _RESTRICT = "public",
        offset: int | str | None = None,
        req_auth: bool = True,
    ) -> ParsedJson:
        url = f"{self.hosts}/v1/user/bookmark-tags/illust"
        params: dict[str, Any] = {
            "user_id": user_id,
            "restrict": restrict,
        }
        if offset is not None:
            params["offset"] = offset
        r = self.no_auth_requests_call("GET", url, params=params, req_auth=req_auth)
        return self.parse_result(r)

    # Following用户列表
    def user_following(
        self,
        user_id: int | str,
        restrict: _RESTRICT = "public",
        offset: int | str | None = None,
        req_auth: bool = True,
        *,
        filter: _FILTER = "for_android",
    ) -> models.UserFollowing:
        url = f"{self.hosts}/v1/user/following"
        params = {
            "user_id": user_id,
            "filter": filter,
            "restrict": restrict,
        }
        if offset is not None:
            params["offset"] = offset

        r = self.no_auth_requests_call("GET", url, params=params, req_auth=req_auth)
        return self._load_result(r, models.UserFollowing)

    # Followers用户列表
    def user_follower(
        self,
        user_id: int | str,
        filter: _FILTER = "for_ios",
        offset: int | str | None = None,
        req_auth: bool = True,
    ) -> ParsedJson:
        url = f"{self.hosts}/v1/user/follower"
        params = {
            "user_id": user_id,
            "filter": filter,
        }
        if offset is not None:
            params["offset"] = offset

        r = self.no_auth_requests_call("GET", url, params=params, req_auth=req_auth)
        return self.parse_result(r)

    # 好P友
    def user_mypixiv(
        self,
        user_id: int | str,
        offset: int | str | None = None,
        req_auth: bool = True,
        *,
        filter: _FILTER = "for_android",
    ) -> ParsedJson:
        url = f"{self.hosts}/v1/user/mypixiv"
        params = {
            "user_id": user_id,
            "filter": filter,
        }
        if offset is not None:
            params["offset"] = offset

        r = self.no_auth_requests_call("GET", url, params=params, req_auth=req_auth)
        return self.parse_result(r)

    # 黑名单用户
    def user_list(
        self,
        user_id: int | str,
        filter: _FILTER = "for_ios",
        offset: int | str | None = None,
        req_auth: bool = True,
    ) -> ParsedJson:
        url = f"{self.hosts}/v2/user/list"
        params = {
            "user_id": user_id,
            "filter": filter,
        }
        if offset is not None:
            params["offset"] = offset

        r = self.no_auth_requests_call("GET", url, params=params, req_auth=req_auth)
        return self.parse_result(r)

    # 获取ugoira信息
    def ugoira_metadata(
        self, illust_id: int | str, req_auth: bool = True
    ) -> ParsedJson:
        url = f"{self.hosts}/v1/ugoira/metadata"
        params = {
            "illust_id": illust_id,
        }

        r = self.no_auth_requests_call("GET", url, params=params, req_auth=req_auth)
        return self.parse_result(r)

    # 用户小说列表
    def user_novels(
        self,
        user_id: int | str,
        filter: _FILTER = "for_ios",
        offset: int | str | None = None,
        req_auth: bool = True,
    ) -> models.UserNovels:
        url = f"{self.hosts}/v1/user/novels"
        params = {
            "user_id": user_id,
            "filter": filter,
        }
        if offset is not None:
            params["offset"] = offset
        r = self.no_auth_requests_call("GET", url, params=params, req_auth=req_auth)
        return self._load_result(r, models.UserNovels)

    # 小说系列详情
    def novel_series(
        self,
        series_id: int | str,
        filter: _FILTER = "for_ios",
        last_order: int | str | None = None,
        req_auth: bool = True,
    ) -> ParsedJson:
        url = f"{self.hosts}/v2/novel/series"
        params = {
            "series_id": series_id,
            "filter": filter,
        }
        if last_order is not None:
            params["last_order"] = last_order
        r = self.no_auth_requests_call("GET", url, params=params, req_auth=req_auth)
        return self.parse_result(r)

    # 小说详情
    def novel_detail(
        self,
        novel_id: int | str,
        req_auth: bool = True,
    ) -> models.NovelInfo:
        url = f"{self.hosts}/v2/novel/detail"
        params = {
            "novel_id": novel_id,
        }

        r = self.no_auth_requests_call("GET", url, params=params, req_auth=req_auth)
        response_json = self.parse_result(r)
        novel = response_json.get("novel") if isinstance(response_json, dict) else None
        return self._load_model(novel, models.NovelInfo, r)

    def novel_new(
        self,
        filter: _FILTER = "for_ios",
        max_novel_id: int | str | None = None,
        req_auth: bool = True,
    ) -> ParsedJson:
        url = f"{self.hosts}/v1/novel/new"
        params: dict[str, Any] = {
            "filter": filter,
        }
        if max_novel_id is not None:
            params["max_novel_id"] = max_novel_id
        r = self.no_auth_requests_call("GET", url, params=params, req_auth=req_auth)
        return self.parse_result(r)

    # 正在关注的用户的新小说
    # restrict: [public, private, all]
    def novel_follow(
        self,
        restrict: Literal[_RESTRICT, "all"] = "public",
        offset: int | str | None = None,
        req_auth: bool = True,
    ) -> ParsedJson:
        url = f"{self.hosts}/v1/novel/follow"
        params: dict[str, Any] = {"restrict": restrict, "offset": offset}
        r = self.no_auth_requests_call("GET", url, params=params, req_auth=req_auth)
        return self.parse_result(r)

    # 小说 (webview)
    #  raw=True, return html content directly
    def webview_novel(
        self,
        novel_id: int | str,
        raw: bool = False,
        req_auth: bool = True,
    ) -> models.WebviewNovel | str:
        # change new endpoint due to #337
        url = f"{self.hosts}/webview/v2/novel"
        params = {
            "id": novel_id,
            "viewer_version": "20221031_ai",
        }

        r = self.no_auth_requests_call("GET", url, params=params, req_auth=req_auth)
        self._check_status(r)
        text = r.text
        # Pixiv can send a JSON error in place of the reader HTML, even on HTTP 200.
        if text.lstrip().startswith("{"):
            self.parse_result(r)
            raise PixivError("Expected novel HTML.", r.headers, text, r.status_code)
        if raw:
            return text

        # Only locate the start. The reader's JS delimiters can also occur in prose.
        match = re.search(r"\bnovel:\s*(?=\{)", text)
        if not match:
            raise PixivError("Missing novel content.", r.headers, r.text, r.status_code)
        try:
            json_data, _ = json.JSONDecoder(object_hook=JsonDict).raw_decode(
                text, match.end()
            )
        except (ValueError, RecursionError) as e:
            raise PixivError(
                "Invalid novel JSON.", r.headers, r.text, r.status_code
            ) from e
        return self._load_model(json_data, models.WebviewNovel, r)

    # 小说正文 (deprecated)
    def novel_text(
        self, novel_id: int | str, req_auth: bool = True
    ) -> models.WebviewNovel:
        # /v1/novel/text no longer exist
        json_obj = self.webview_novel(novel_id=novel_id, raw=False, req_auth=req_auth)
        assert isinstance(json_obj, models.WebviewNovel)
        json_obj.novel_text = json_obj.text  # type: ignore[attr-defined]
        return json_obj

    # 大家的新作
    # content_type: [illust, manga]
    def illust_new(
        self,
        content_type: _CONTENT_TYPE = "illust",
        filter: _FILTER = "for_ios",
        max_illust_id: int | str | None = None,
        req_auth: bool = True,
    ) -> ParsedJson:
        url = f"{self.hosts}/v1/illust/new"
        params: dict[str, Any] = {
            "content_type": content_type,
            "filter": filter,
        }
        if max_illust_id is not None:
            params["max_illust_id"] = max_illust_id
        r = self.no_auth_requests_call("GET", url, params=params, req_auth=req_auth)
        return self.parse_result(r)

    # 排行榜、推荐与系列
    def novel_ranking(
        self,
        mode: str = "day",
        filter: _FILTER = "for_ios",
        date: DateOrStr | None = None,
        offset: int | str | None = None,
        req_auth: bool = True,
    ) -> ParsedJson:
        """Fetch ranked novels for a mode and optional calendar date."""
        return self._get(
            "v1/novel/ranking",
            req_auth,
            mode=mode,
            filter=filter,
            date=date,
            offset=offset,
        )

    def manga_recommended(
        self,
        include_ranking_illusts: bool | str = True,
        include_privacy_policy: bool | str = True,
        filter: _FILTER = "for_ios",
        offset: int | str | None = None,
        viewed: str | list[str] | None = None,
        req_auth: bool = True,
    ) -> ParsedJson:
        """Fetch the manga feed with its own ranking and pagination cursor."""
        return self._get(
            "v1/manga/recommended",
            req_auth,
            include_ranking_illusts=self.format_bool(include_ranking_illusts),
            include_privacy_policy=self.format_bool(include_privacy_policy),
            filter=filter,
            offset=offset,
            **{"viewed[]": viewed},
        )

    def illust_series(
        self,
        illust_series_id: int | str,
        last_order: int | str | None = None,
        req_auth: bool = True,
        *,
        offset: int | str | None = None,
    ) -> ParsedJson:
        """Read a series using the offset from next_url, retaining legacy last_order calls."""
        return self._get(
            "v1/illust/series",
            req_auth,
            illust_series_id=illust_series_id,
            last_order=last_order,
            offset=offset,
        )

    def user_illust_series(
        self, user_id: int | str, offset: int | str | None = None, req_auth: bool = True
    ) -> ParsedJson:
        return self._get(
            "v1/user/illust-series", req_auth, user_id=user_id, offset=offset
        )

    def user_novel_series(
        self, user_id: int | str, offset: int | str | None = None, req_auth: bool = True
    ) -> ParsedJson:
        return self._get(
            "v1/user/novel-series", req_auth, user_id=user_id, offset=offset
        )

    def illust_mypixiv(
        self, offset: int | str | None = None, req_auth: bool = True
    ) -> ParsedJson:
        return self._get("v2/illust/mypixiv", req_auth, offset=offset)

    def walkthrough_illusts(self, req_auth: bool = True) -> ParsedJson:
        return self._get("v1/walkthrough/illusts", req_auth)

    def spotlight_articles(
        self,
        category: str = "all",
        filter: _FILTER = "for_ios",
        offset: int | str | None = None,
        req_auth: bool = True,
    ) -> ParsedJson:
        """List Pixivision articles in the app feed."""
        return self._get(
            "v1/spotlight/articles",
            req_auth,
            category=category,
            filter=filter,
            offset=offset,
        )

    # 收藏与阅读书签
    def user_bookmark_tags_novel(
        self,
        user_id: int | str,
        restrict: _RESTRICT = "public",
        offset: int | str | None = None,
        req_auth: bool = True,
    ) -> ParsedJson:
        return self._get(
            "v1/user/bookmark-tags/novel",
            req_auth,
            user_id=user_id,
            restrict=restrict,
            offset=offset,
        )

    def illust_bookmark_users(
        self,
        illust_id: int | str,
        filter: _FILTER = "for_android",
        offset: int | str | None = None,
        req_auth: bool = True,
    ) -> ParsedJson:
        return self._get(
            "v1/illust/bookmark/users",
            req_auth,
            illust_id=illust_id,
            filter=filter,
            offset=offset,
        )

    def novel_bookmark_users(
        self,
        novel_id: int | str,
        filter: _FILTER = "for_android",
        offset: int | str | None = None,
        req_auth: bool = True,
    ) -> ParsedJson:
        return self._get(
            "v1/novel/bookmark/users",
            req_auth,
            novel_id=novel_id,
            filter=filter,
            offset=offset,
        )

    def novel_bookmark_detail(
        self, novel_id: int | str, req_auth: bool = True
    ) -> ParsedJson:
        return self._get("v2/novel/bookmark/detail", req_auth, novel_id=novel_id)

    def novel_bookmark_add(
        self,
        novel_id: int | str,
        restrict: _RESTRICT = "public",
        tags: str | list[str] | None = None,
        req_auth: bool = True,
    ) -> ParsedJson:
        return self._post(
            "v2/novel/bookmark/add",
            req_auth,
            novel_id=novel_id,
            restrict=restrict,
            **{"tags[]": tags},
        )

    def novel_bookmark_delete(
        self, novel_id: int | str, req_auth: bool = True
    ) -> ParsedJson:
        return self._post("v1/novel/bookmark/delete", req_auth, novel_id=novel_id)

    def novel_markers(
        self, offset: int | str | None = None, req_auth: bool = True
    ) -> ParsedJson:
        """List saved reading positions, independent of novel bookmarks."""
        return self._get("v2/novel/markers", req_auth, offset=offset)

    def novel_marker_add(
        self, novel_id: int | str, page: int, req_auth: bool = True
    ) -> ParsedJson:
        """Save a reading position. Page numbers start at 1."""
        if type(page) is not int or page < 1:
            raise ValueError("Page numbers must be positive integers.")
        return self._post("v1/novel/marker/add", req_auth, novel_id=novel_id, page=page)

    def novel_marker_delete(
        self, novel_id: int | str, req_auth: bool = True
    ) -> ParsedJson:
        return self._post("v1/novel/marker/delete", req_auth, novel_id=novel_id)

    # 追更列表
    def watchlist_manga(
        self, offset: int | str | None = None, req_auth: bool = True
    ) -> ParsedJson:
        return self._get("v1/watchlist/manga", req_auth, offset=offset)

    def watchlist_novel(
        self, offset: int | str | None = None, req_auth: bool = True
    ) -> ParsedJson:
        return self._get("v1/watchlist/novel", req_auth, offset=offset)

    def watchlist_manga_add(
        self, series_id: int | str, req_auth: bool = True
    ) -> ParsedJson:
        return self._post("v1/watchlist/manga/add", req_auth, series_id=series_id)

    def watchlist_manga_delete(
        self, series_id: int | str, req_auth: bool = True
    ) -> ParsedJson:
        return self._post("v1/watchlist/manga/delete", req_auth, series_id=series_id)

    def watchlist_novel_add(
        self, series_id: int | str, req_auth: bool = True
    ) -> ParsedJson:
        return self._post("v1/watchlist/novel/add", req_auth, series_id=series_id)

    def watchlist_novel_delete(
        self, series_id: int | str, req_auth: bool = True
    ) -> ParsedJson:
        return self._post("v1/watchlist/novel/delete", req_auth, series_id=series_id)

    # 评论和贴图
    def stamps(self, req_auth: bool = True) -> ParsedJson:
        return self._get("v1/stamps", req_auth)

    def illust_comment_replies(
        self,
        comment_id: int | str,
        offset: int | str | None = None,
        req_auth: bool = True,
    ) -> ParsedJson:
        return self._get(
            "v2/illust/comment/replies", req_auth, comment_id=comment_id, offset=offset
        )

    def novel_comment_replies(
        self,
        comment_id: int | str,
        offset: int | str | None = None,
        req_auth: bool = True,
    ) -> ParsedJson:
        return self._get(
            "v2/novel/comment/replies", req_auth, comment_id=comment_id, offset=offset
        )

    def illust_comment_add(
        self,
        illust_id: int | str,
        comment: str,
        parent_comment_id: int | str | None = None,
        stamp_id: int | str | None = None,
        req_auth: bool = True,
    ) -> ParsedJson:
        return self._post(
            "v1/illust/comment/add",
            req_auth,
            illust_id=illust_id,
            comment=comment,
            parent_comment_id=parent_comment_id,
            stamp_id=stamp_id,
        )

    def novel_comment_add(
        self,
        novel_id: int | str,
        comment: str,
        parent_comment_id: int | str | None = None,
        stamp_id: int | str | None = None,
        req_auth: bool = True,
    ) -> ParsedJson:
        return self._post(
            "v1/novel/comment/add",
            req_auth,
            novel_id=novel_id,
            comment=comment,
            parent_comment_id=parent_comment_id,
            stamp_id=stamp_id,
        )

    def illust_comment_delete(
        self, comment_id: int | str, req_auth: bool = True
    ) -> ParsedJson:
        return self._post("v1/illust/comment/delete", req_auth, comment_id=comment_id)

    def novel_comment_delete(
        self, comment_id: int | str, req_auth: bool = True
    ) -> ParsedJson:
        return self._post("v1/novel/comment/delete", req_auth, comment_id=comment_id)

    def illust_report_topic_list(self, req_auth: bool = True) -> ParsedJson:
        return self._get("v1/illust/report/topic-list", req_auth)

    def illust_report(
        self,
        illust_id: int | str,
        topic_id: int | str,
        description: str,
        req_auth: bool = True,
    ) -> ParsedJson:
        return self._post(
            "v2/illust/report",
            req_auth,
            illust_id=illust_id,
            topic_id=topic_id,
            description=description,
        )

    # 用户资料和通知
    def user_me_state(self, req_auth: bool = True) -> ParsedJson:
        return self._get("v1/user/me/state", req_auth)

    def user_follow_detail(
        self, user_id: int | str, req_auth: bool = True
    ) -> ParsedJson:
        return self._get("v1/user/follow/detail", req_auth, user_id=user_id)

    def user_request_plans(
        self, user_id: int | str, req_auth: bool = True
    ) -> ParsedJson:
        return self._get("v1/user/request-plans", req_auth, user_id=user_id)

    def user_profile_presets(self, req_auth: bool = True) -> ParsedJson:
        return self._get("v1/user/profile/presets", req_auth)

    def user_profile_edit(
        self,
        fields: dict[str, str],
        profile_image: tuple[str, bytes, str] | None = None,
        req_auth: bool = True,
    ) -> ParsedJson:
        """Submit profile fields as multipart parts, optionally with (filename, bytes, MIME type)."""
        supported = {
            "user_name",
            "gender",
            "address",
            "country",
            "job",
            "webpage",
            "twitter",
            "comment",
            "birthday",
        }
        if fields.keys() - supported or (not fields and profile_image is None):
            raise ValueError("Empty or unsupported profile fields.")
        parts: dict[str, Any] = {key: (None, value) for key, value in fields.items()}
        if profile_image is not None:
            parts["profile_image"] = profile_image
        response = self.no_auth_requests_call(
            "POST", f"{self.hosts}/v1/user/profile/edit", req_auth=req_auth, files=parts
        )
        return self._post_result(response)

    def user_workspace_edit(
        self, fields: dict[str, str], req_auth: bool = True
    ) -> ParsedJson:
        """Submit workspace fields as a form. Empty strings clear fields."""
        supported = {
            "pc",
            "monitor",
            "tool",
            "scanner",
            "tablet",
            "mouse",
            "printer",
            "desktop",
            "music",
            "desk",
            "chair",
            "comment",
        }
        if not fields or fields.keys() - supported:
            raise ValueError("Empty or unsupported workspace fields.")
        return self._post("v1/user/workspace/edit", req_auth, **fields)

    def notification_list(
        self, offset: int | str | None = None, req_auth: bool = True
    ) -> ParsedJson:
        return self._get("v1/notification/list", req_auth, offset=offset)

    def notification_view_more(
        self,
        notification_id: int | str,
        offset: int | str | None = None,
        req_auth: bool = True,
    ) -> ParsedJson:
        return self._get(
            "v1/notification/view-more",
            req_auth,
            notification_id=notification_id,
            offset=offset,
        )

    def info_latest(self, req_auth: bool = True) -> ParsedJson:
        return self._get("v1/info/latest", req_auth)

    def info_list(
        self, cid: int | str, offset: int | str | None = None, req_auth: bool = True
    ) -> ParsedJson:
        return self._get("v1/info/list", req_auth, cid=cid, offset=offset)
