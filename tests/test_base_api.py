from __future__ import annotations

import gzip
import json
import typing
from datetime import datetime, timezone
from io import BytesIO
from json import JSONDecodeError
from pathlib import Path
from typing import Any
from unittest.mock import Mock, patch

import pytest
from requests import Response
from urllib3.response import HTTPResponse

from pixivink import PixivError
from pixivink.api import BasePixivAPI

if typing.TYPE_CHECKING:
    from tests.conftest import ResponseFixture


class TestBasePixivAPI:
    @patch("cloudscraper.create_scraper")
    def test_request_call_get(
        self,
        scraper_mock: Mock,
        pixiv_url_common: str,
        pixiv_response_200: ResponseFixture,
    ) -> None:
        scraper_mock.return_value.get.return_value = pixiv_response_200

        api = BasePixivAPI()
        scraper_mock.assert_called_once()

        res = api.requests_call(method="GET", url=pixiv_url_common)
        assert res == pixiv_response_200

        scraper_mock.return_value.get.assert_called_once_with(
            pixiv_url_common, headers={}, params=None, stream=False
        )

    @patch("cloudscraper.create_scraper")
    def test_request_call_post(
        self,
        scraper_mock: Mock,
        pixiv_url_common: str,
        pixiv_post_payload: dict[str, Any],
        pixiv_response_201: ResponseFixture,
    ) -> None:
        scraper_mock.return_value.post.return_value = pixiv_response_201

        api = BasePixivAPI()
        scraper_mock.assert_called_once()

        res = api.requests_call(
            method="POST", url=pixiv_url_common, data=pixiv_post_payload
        )
        assert res == pixiv_response_201

        scraper_mock.return_value.post.assert_called_once_with(
            pixiv_url_common,
            allow_redirects=False,
            headers={},
            params=None,
            stream=False,
            data=pixiv_post_payload,
        )

    @patch("cloudscraper.create_scraper")
    def test_request_call_delete(
        self,
        scraper_mock: Mock,
        pixiv_url_common: str,
        pixiv_post_payload: dict[str, Any],
        pixiv_response_200: ResponseFixture,
    ) -> None:
        scraper_mock.return_value.delete.return_value = pixiv_response_200

        api = BasePixivAPI()
        scraper_mock.assert_called_once()

        res = api.requests_call(
            method="DELETE", url=pixiv_url_common, data=pixiv_post_payload
        )
        assert res == pixiv_response_200

        scraper_mock.return_value.delete.assert_called_once_with(
            pixiv_url_common,
            allow_redirects=False,
            headers={},
            params=None,
            stream=False,
            data=pixiv_post_payload,
        )

    @patch("cloudscraper.create_scraper")
    def test_request_call_unknown_method(
        self,
        scraper_mock: Mock,
        pixiv_url_common: str,
        pixiv_response_200: ResponseFixture,
    ) -> None:
        scraper_mock.return_value.delete.return_value = pixiv_response_200

        api = BasePixivAPI()
        scraper_mock.assert_called_once()

        with pytest.raises(PixivError):
            api.requests_call(method="UNKNOWN", url=pixiv_url_common)

        scraper_mock.return_value.get.assert_not_called()
        scraper_mock.return_value.post.assert_not_called()
        scraper_mock.return_value.delete.assert_not_called()
        scraper_mock.return_value.options.assert_not_called()
        scraper_mock.return_value.head.assert_not_called()
        scraper_mock.return_value.put.assert_not_called()
        scraper_mock.return_value.patch.assert_not_called()

    @patch("cloudscraper.create_scraper")
    def test_set_accept_language(
        self,
        scraper_mock: Mock,
        accept_language_header_dict: dict[str, str],
    ) -> None:
        api = BasePixivAPI()
        scraper_mock.assert_called_once()

        api.set_accept_language("en-us")

        for header, header_value in accept_language_header_dict.items():
            assert header in api.additional_headers
            assert api.additional_headers.get(header) == header_value

    @patch("cloudscraper.create_scraper")
    def test_set_additional_headers(
        self,
        scraper_mock: Mock,
        additional_headers_dict: dict[str, str],
    ) -> None:
        api = BasePixivAPI()
        scraper_mock.assert_called_once()

        api.set_additional_headers(additional_headers_dict)

        for header, header_value in additional_headers_dict.items():
            assert header in api.additional_headers
            assert api.additional_headers.get(header) == header_value

    @patch("cloudscraper.create_scraper")
    def test_parse_json_valid(
        self,
        scraper_mock: Mock,
        valid_json_str: str,
    ) -> None:
        api = BasePixivAPI()
        scraper_mock.assert_called_once()

        res = api.parse_json(valid_json_str)
        assert json.loads(valid_json_str) == res

    @patch("cloudscraper.create_scraper")
    def test_parse_json_invalid(
        self,
        scraper_mock: Mock,
        invalid_json_str: str,
    ) -> None:
        api = BasePixivAPI()
        scraper_mock.assert_called_once()

        with pytest.raises(JSONDecodeError):
            api.parse_json(invalid_json_str)

    @patch("cloudscraper.create_scraper")
    def test_require_auth(
        self,
        scraper_mock: Mock,
    ) -> None:
        api = BasePixivAPI()
        scraper_mock.assert_called_once()

        assert api.access_token is None

        with pytest.raises(PixivError):
            api.require_auth()

    @patch("cloudscraper.create_scraper")
    def test_download(
        self, scraper_mock: Mock, pixiv_image_url: str, tmp_path: Path
    ) -> None:
        api = BasePixivAPI()
        scraper_mock.assert_called_once()
        get = scraper_mock.return_value.get
        get.return_value = image_response(b"image")
        target = tmp_path / pixiv_image_url.split("/")[-1]
        assert api.download(pixiv_image_url, path=str(tmp_path))
        assert target.read_bytes() == b"image"
        assert not api.download(pixiv_image_url, path=str(tmp_path))
        get.assert_called_once_with(
            pixiv_image_url,
            headers={"Referer": "https://app-api.pixiv.net/"},
            params=None,
            stream=True,
        )
        get.return_value = image_response(b"new")
        assert api.download(pixiv_image_url, path=str(tmp_path), replace=True)
        assert target.read_bytes() == b"new"
        assert list(tmp_path.iterdir()) == [target]


def image_response(data: bytes, status: int = 200) -> Response:
    response = Response()
    response.status_code = status
    response.headers["Content-Length"] = str(len(data))
    response.raw = BytesIO(data)
    return response


@pytest.mark.parametrize("failure", ["404", "short", "interrupted", "empty"])
@pytest.mark.parametrize("existing", [False, True])
def test_download_failure(tmp_path: Path, failure: str, existing: bool) -> None:
    target = tmp_path / "page.jpg"
    if existing:
        target.write_bytes(b"original")
    response = image_response(b"partial")
    if failure == "404":
        response.status_code = 404
    elif failure == "short":
        response.headers["Content-Length"] = "100"
    elif failure == "empty":
        response = image_response(b"")
    else:
        response.raw = Mock(spec=BytesIO)
        response.raw.read.side_effect = [b"partial", ConnectionResetError()]
    with patch("cloudscraper.create_scraper") as scraper:
        scraper.return_value.get.return_value = response
        with pytest.raises(PixivError) as caught:
            BasePixivAPI().download(
                "https://example.org/page.jpg", path=str(tmp_path), replace=existing
            )
    assert caught.value.status_code == response.status_code
    if existing:
        assert target.read_bytes() == b"original"
    assert list(tmp_path.iterdir()) == ([target] if existing else [])


def test_stream_ownership_and_http_error() -> None:
    output = BytesIO()
    with patch("cloudscraper.create_scraper") as scraper:
        scraper.return_value.get.side_effect = [
            image_response(b"error", 404),
            image_response(b"ok"),
        ]
        api = BasePixivAPI()
        with pytest.raises(PixivError):
            api.download("url", fname=output)
        assert output.getvalue() == b""
        assert api.download("url", fname=output)
        assert output.getvalue() == b"ok"


def test_short_write_is_not_success() -> None:
    output = Mock()
    output.write.return_value = 1
    with patch("cloudscraper.create_scraper") as scraper:
        scraper.return_value.get.return_value = image_response(b"image")
        with pytest.raises(PixivError, match="Download interrupted"):
            BasePixivAPI().download("url", fname=output)
    output.close.assert_not_called()


@patch("pixivink.api.datetime")
def test_auth_utc_timestamp_and_state(clock: Mock) -> None:
    data = {
        "response": {
            "user": {"id": "123"},
            "access_token": "access",
            "refresh_token": "refresh",
        }
    }
    with patch("cloudscraper.create_scraper") as scraper:
        clock.now.return_value = datetime(2025, 1, 1, tzinfo=timezone.utc)
        post = scraper.return_value.post
        post.return_value = Mock(status_code=200, text=json.dumps(data))
        api = BasePixivAPI()
        api.auth(refresh_token="initial")
        clock.now.assert_called_once_with(timezone.utc)
        assert (
            post.call_args.kwargs["headers"]["x-client-time"]
            == "2025-01-01T00:00:00+00:00"
        )
        assert (api.user_id, api.access_token, api.refresh_token) == (
            "123",
            "access",
            "refresh",
        )


@pytest.mark.parametrize(
    "text",
    [
        "invalid",
        "{}",
        '{"response":null}',
        '{"response":{"user":{"id":123},"access_token":"private","refresh_token":null}}',
    ],
)
def test_malformed_auth_preserves_state(text: str) -> None:
    with patch("cloudscraper.create_scraper") as scraper:
        scraper.return_value.post.return_value = Mock(status_code=200, text=text)
        api = BasePixivAPI()
        api.set_auth("old", "refresh")
        with pytest.raises(PixivError) as caught:
            api.auth()
        assert "private" not in str(caught.value)
        assert (api.user_id, api.access_token, api.refresh_token) == (
            0,
            "old",
            "refresh",
        )


@pytest.mark.parametrize(
    "media,content",
    [
        ("text/html; charset=UTF-8", b"error"),
        ("application/problem+json", b"error"),
        ("application/json", b"{}"),
        ("application/octet-stream", b"  <!DOCTYPE html>"),
        ("image/jpeg", b'{"error":"private"}'),
    ],
)
def test_download_rejects_error_page(tmp_path, media, content):
    target = tmp_path / "work.jpg"
    target.write_bytes(b"old")
    output = BytesIO()
    with patch("cloudscraper.create_scraper") as scraper:
        client = BasePixivAPI()
        for destination in (target, output):
            result = image_response(content)
            result.headers["Content-Type"] = media
            scraper.return_value.get.return_value = result
            with pytest.raises(PixivError) as caught:
                client.download("url", fname=destination, replace=True)
            assert caught.value.status_code == 200
            assert result.raw.closed
    assert target.read_bytes() == b"old" and output.getvalue() == b""
    assert list(tmp_path.iterdir()) == [target]


def test_buffered_response_and_filename(tmp_path):
    result = image_response(b"image")
    # A response hook may have read the body already.
    assert result.content == b"image"
    with patch("cloudscraper.create_scraper") as scraper:
        scraper.return_value.get.side_effect = [result, image_response(b"original")]
        client = BasePixivAPI()
        assert client.download(
            "https://example.org/work.jpg?size=2#preview", path=tmp_path
        )
        assert client.download("url", fname=tmp_path / "original.jpg")
    assert (tmp_path / "work.jpg").read_bytes() == b"image"
    assert (tmp_path / "original.jpg").read_bytes() == b"original"


def test_concurrent_save_preserves_winner(tmp_path):
    target = tmp_path / "work.jpg"

    def competing_download(*args, **kwargs):
        target.write_bytes(b"first")
        return image_response(b"second")

    with patch("cloudscraper.create_scraper") as scraper:
        scraper.return_value.get.side_effect = competing_download
        assert not BasePixivAPI().download("url", fname=target)
    assert target.read_bytes() == b"first"
    assert list(tmp_path.iterdir()) == [target]


def test_replace_error_cleans_pending(tmp_path):
    target = tmp_path / "work.jpg"
    target.write_bytes(b"old")
    with patch("cloudscraper.create_scraper") as scraper:
        scraper.return_value.get.return_value = image_response(b"new")
        with patch.object(Path, "replace", side_effect=PermissionError("private")):
            with pytest.raises(PixivError) as caught:
                BasePixivAPI().download("url", fname=target, replace=True)
    assert isinstance(caught.value.__cause__, PermissionError)
    assert caught.value.status_code == 200
    assert "private" not in str(caught.value)
    assert target.read_bytes() == b"old"
    assert list(tmp_path.iterdir()) == [target]


def test_download_path_check_error(tmp_path):
    with patch("cloudscraper.create_scraper") as scraper:
        client = BasePixivAPI()
        with patch.object(Path, "exists", side_effect=PermissionError("private")):
            with pytest.raises(PixivError) as caught:
                client.download("url", fname=tmp_path / "image.jpg")
        scraper.return_value.get.assert_not_called()
    assert isinstance(caught.value.__cause__, PermissionError)
    assert caught.value.status_code is None
    assert "private" not in str(caught.value)


@pytest.mark.parametrize("with_length", [True, False])
@pytest.mark.parametrize("truncated", [False, True])
def test_compressed_download(tmp_path, truncated, with_length):
    content = b"\xff\xd8" + b"pixels" * 1024
    compressed = gzip.compress(content)
    result = image_response(compressed)
    result.headers["Content-Encoding"] = "gzip"
    if not with_length:
        del result.headers["Content-Length"]
    result.raw = HTTPResponse(
        body=BytesIO(compressed[:-5] if truncated else compressed),
        headers=result.headers,
        preload_content=False,
    )
    target = tmp_path / "image.jpg"
    target.write_bytes(b"old")
    with patch("cloudscraper.create_scraper") as scraper:
        scraper.return_value.get.return_value = result
        client = BasePixivAPI()
        if truncated:
            with pytest.raises(PixivError):
                client.download("url", fname=target, replace=True)
            assert target.read_bytes() == b"old"
            assert list(tmp_path.iterdir()) == [target]
        else:
            assert client.download("url", fname=target, replace=True)
            assert target.read_bytes() == content


@pytest.mark.parametrize(
    "parts",
    [
        [b"<ht", b"ML>oops"],
        [b"\xef", b"\xbb\xbf ", b'{"error":1}'],
        [b" ", b"<!doct", b"ype HTML>"],
    ],
)
def test_download_split_error_signature(parts, tmp_path):
    target = tmp_path / "preview.jpg"
    target.write_bytes(b"original")
    output = BytesIO()
    with patch("cloudscraper.create_scraper") as scraper:
        for dest in (target, output):
            result = image_response(b"".join(parts))
            result.raw = Mock(spec=BytesIO)
            result.raw.read.side_effect = parts + [b""]
            scraper.return_value.get.return_value = result
            with pytest.raises(PixivError, match="Unexpected download content"):
                BasePixivAPI().download("url", fname=dest, replace=True)
    assert output.getvalue() == b""
    assert target.read_bytes() == b"original"
    assert list(tmp_path.iterdir()) == [target]


def test_download_preserves_multiple_small_chunks():
    parts = [b"\xff", b"\xd8", b"a" * 130, b"b" * 1000]
    result = image_response(b"".join(parts))
    result.raw = Mock(spec=BytesIO)
    result.raw.read.side_effect = parts + [b""]
    output = BytesIO()
    with patch("cloudscraper.create_scraper") as scraper:
        scraper.return_value.get.return_value = result
        assert BasePixivAPI().download("url", fname=output)
    assert output.getvalue() == b"".join(parts)
