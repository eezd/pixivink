from __future__ import annotations

import hashlib
import json
import os
import tempfile
from datetime import datetime, timezone
from itertools import chain
from pathlib import Path
from typing import IO, Any, cast
from urllib.parse import urlsplit

import cloudscraper  # type: ignore[unused-ignore]
from requests.exceptions import RequestException
from requests.structures import CaseInsensitiveDict
from urllib3.exceptions import HTTPError as StreamError

from .utils import JsonDict, ParamDict, ParsedJson, PixivError, Response


# @typechecked
class BasePixivAPI:
    """Shared HTTP, authentication and download methods for PixivInk clients."""

    client_id = "MOBrBDS8blbauoSck0ZfDbtuzpyT"
    client_secret = "lsACyCD94FhDUtGTXi3QzcFE2uU1hqtDaKeqrdwj"
    hash_secret = "28c1fdd170a5204386cb1313c7077b34f83e4aaf4aa829ce78c231e05b0bae2c"

    def __init__(self, **requests_kwargs: Any) -> None:
        """Configure the HTTP session and default request options."""
        self.user_id: int | str = 0
        self.access_token: str | None = None
        self.refresh_token: str | None = None
        self.hosts = "https://app-api.pixiv.net"

        # self.requests = requests.Session()
        self.requests = cloudscraper.create_scraper()  # fix due to #140
        self.additional_headers = CaseInsensitiveDict(
            requests_kwargs.pop("headers", {}),
        )  # type: CaseInsensitiveDict[Any]
        self.requests_kwargs = requests_kwargs

    def set_additional_headers(self, headers: ParamDict) -> None:
        """Replace the default headers. Per-request headers take precedence."""
        self.additional_headers = CaseInsensitiveDict(headers)

    # 设置HTTP的Accept-Language (用于获取tags的对应语言translated_name)
    # language: en-us, zh-cn, ...
    def set_accept_language(self, language: str) -> None:
        """Set the preferred language for translated tags."""
        self.additional_headers["Accept-Language"] = language

    @classmethod
    def parse_json(cls, json_str: str | bytes) -> ParsedJson:
        """Decode JSON objects as dictionaries with attribute access."""
        return json.loads(json_str, object_hook=JsonDict)

    def require_auth(self) -> None:
        if self.access_token is None:
            msg = "Authentication required. Call auth(refresh_token=...) or set_auth() first."
            raise PixivError(msg)

    def requests_call(
        self,
        method: str,
        url: str,
        headers: ParamDict | CaseInsensitiveDict[Any] | None = None,
        params: ParamDict | None = None,
        data: ParamDict | None = None,
        stream: bool = False,
    ) -> Response:
        """Send an HTTP request to Pixiv."""
        merged_headers = self.additional_headers.copy()
        if headers:
            # Use the headers in the parameter to override the
            # additional_headers setting.
            merged_headers.update(headers)
        try:
            if method == "GET":
                response = self.requests.get(
                    url,
                    params=params,
                    headers=merged_headers,
                    stream=stream,
                    **self.requests_kwargs,
                )
                return cast(Response, response)
            if method == "POST":
                response = self.requests.post(
                    url,
                    params=params,
                    data=data,
                    headers=merged_headers,
                    stream=stream,
                    **self.requests_kwargs,
                )
                return cast(Response, response)
            if method == "DELETE":
                response = self.requests.delete(
                    url,
                    params=params,
                    data=data,
                    headers=merged_headers,
                    stream=stream,
                    **self.requests_kwargs,
                )
                return cast(Response, response)
            msg = f"Unknown method: {method}"
            raise PixivError(msg)
        except PixivError:
            raise
        except Exception as e:
            # A response hook may already have closed the body. Never read it here.
            failed = e.response if isinstance(e, RequestException) else None
            msg = f"{method} request failed ({type(e).__name__})."
            if failed is None:
                raise PixivError(msg) from e
            if failed.raw is not None:
                failed.close()
            if failed.status_code == 429:
                msg = "Rate Limit"
            raise PixivError(msg, failed.headers, status_code=failed.status_code) from e

    @staticmethod
    def _is_rate_limit(data: ParsedJson) -> bool:
        error = data.get("error") if isinstance(data, dict) else None
        return isinstance(error, dict) and error.get("message") == "Rate Limit"

    @classmethod
    def _check_status(cls, response: Response, *, stream: bool = False) -> None:
        status = response.status_code
        if status == 200 or (not stream and 200 <= status < 300):
            return
        body = None if stream else response.text
        limited = status == 429
        if body and status in (400, 401):
            try:
                limited = cls._is_rate_limit(json.loads(body))
            except (ValueError, RecursionError):
                pass  # Preserve the HTTP error even for non-JSON responses.
        message = "Rate Limit" if limited else f"Unexpected HTTP status {status}."
        raise PixivError(message, response.headers, body, status)

    def _json_response(self, response: Response) -> ParsedJson:
        self._check_status(response)
        text = response.text
        try:
            data = self.parse_json(text)
        except (ValueError, RecursionError) as e:
            raise PixivError(
                "Invalid JSON response.", response.headers, text, response.status_code
            ) from e
        if isinstance(data, dict) and data.get("error"):
            raise PixivError(
                "Rate Limit"
                if self._is_rate_limit(data)
                else "Pixiv returned an API error.",
                response.headers,
                text,
                response.status_code,
            )
        if not isinstance(data, (dict, list)):
            raise PixivError(
                "Invalid API response.", response.headers, text, response.status_code
            )
        return data

    def set_auth(self, access_token: str, refresh_token: str | None = None) -> None:
        self.access_token = access_token
        self.refresh_token = refresh_token

    def login(self, username: str, password: str) -> Any:
        return self.auth(username=username, password=password)

    def set_client(self, client_id: str, client_secret: str) -> None:
        self.client_id = client_id
        self.client_secret = client_secret

    def auth(
        self,
        username: str | None = None,
        password: str | None = None,
        refresh_token: str | None = None,
        headers: ParamDict = None,
    ) -> ParsedJson:
        """Authenticate with Pixiv and store the returned tokens on this client."""
        client_time = datetime.now(timezone.utc).isoformat(timespec="seconds")
        headers_ = CaseInsensitiveDict(headers or {})
        headers_["x-client-time"] = client_time
        headers_["x-client-hash"] = hashlib.md5(
            (client_time + self.hash_secret).encode("utf-8")
        ).hexdigest()
        # Allow mock UA due to #171: https://github.com/upbit/pixivpy/issues/171
        if "user-agent" not in headers_:
            headers_["app-os"] = "ios"
            headers_["app-os-version"] = "14.6"
            headers_["user-agent"] = "PixivIOSApp/7.13.3 (iOS 14.6; iPhone13,2)"

        # noinspection PyUnresolvedReferences
        if not hasattr(self, "hosts") or self.hosts == "https://app-api.pixiv.net":
            auth_hosts = "https://oauth.secure.pixiv.net"
        else:
            # noinspection PyUnresolvedReferences
            auth_hosts = self.hosts  # BAPI解析成IP的场景
            headers_["host"] = "oauth.secure.pixiv.net"
        url = f"{auth_hosts}/auth/token"
        data = {
            "get_secure_url": 1,
            "client_id": self.client_id,
            "client_secret": self.client_secret,
        }

        if username and password:
            data["grant_type"] = "password"
            data["username"] = username
            data["password"] = password
        elif refresh_token or self.refresh_token:
            data["grant_type"] = "refresh_token"
            data["refresh_token"] = refresh_token or self.refresh_token
        else:
            msg = "[ERROR] auth() but no password or refresh_token is set."
            raise PixivError(msg)

        r = self.requests_call("POST", url, headers=headers_, data=data)
        token = self._json_response(r)
        try:
            payload = token["response"]
            user_id = payload["user"]["id"]
            access = payload["access_token"]
            refresh = payload["refresh_token"]
            if not (
                isinstance(user_id, (str, int))
                and str(user_id).isdigit()
                and int(user_id) > 0
                and isinstance(access, str)
                and access.strip()
                and isinstance(refresh, str)
                and refresh.strip()
            ):
                raise ValueError("Invalid authentication fields.")
        except (KeyError, TypeError, ValueError) as e:
            raise PixivError(
                "Invalid authentication response.", r.headers, r.text, r.status_code
            ) from e

        self.user_id = user_id
        self.set_auth(access, refresh)
        return token

    @staticmethod
    def _copy_download(response: Response, output: IO[bytes]) -> None:
        media = (
            response.headers.get("Content-Type", "").partition(";")[0].strip().lower()
        )
        if (
            media.startswith("text/")
            or media in ("application/json", "application/xml")
            or media.endswith("+json")
            or media == "application/xhtml+xml"
        ):
            raise PixivError(
                "Unexpected download content.",
                response.headers,
                status_code=response.status_code,
            )

        size = 0
        try:
            # The server can split even the HTML signature across HTTP chunks.
            chunks = iter(response.iter_content(chunk_size=64 * 1024))
            first = b""
            for chunk in chunks:
                first += chunk
                signature = first[:128].lstrip()
                if signature.startswith(b"\xef\xbb\xbf"):
                    signature = signature[3:].lstrip()
                if signature.lower().startswith(
                    (b"<!doctype html", b"<html", b"{", b"[")
                ):
                    raise PixivError(
                        "Unexpected download content.",
                        response.headers,
                        status_code=response.status_code,
                    )
                if len(first) >= 128:
                    break
            for chunk in chain((first,), chunks):
                if not chunk:
                    continue
                if output.write(chunk) != len(chunk):
                    raise OSError("Incomplete write to download destination.")
                size += len(chunk)
        except (OSError, ValueError, StreamError) as e:
            raise PixivError(
                "Download interrupted.",
                response.headers,
                status_code=response.status_code,
            ) from e

        # Content-Length counts encoded bytes, whereas iter_content yields decoded bytes.
        expected = response.headers.get("Content-Length")
        encoding = response.headers.get("Content-Encoding", "identity").lower()
        if not size or (
            expected is not None
            and encoding == "identity"
            and str(size) != expected.strip().lstrip("0")
        ):
            raise PixivError(
                "Incomplete download.",
                response.headers,
                status_code=response.status_code,
            )

    def download(
        self,
        url: str,
        prefix: str = "",
        path: str | os.PathLike[str] = os.path.curdir,
        name: str | None = None,
        replace: bool = False,
        fname: str | os.PathLike[str] | IO[bytes] | None = None,
        referer: str = "https://app-api.pixiv.net/",
    ) -> bool:
        """Save an image to a path or binary stream. Return False for a skipped file."""
        target = None
        if fname is None or isinstance(fname, (str, os.PathLike)):
            filename = name or fname or os.path.basename(urlsplit(url).path)
            if not filename or filename in (".", ".."):
                raise PixivError("Missing download filename.")
            target = Path(path) / (prefix + os.fspath(filename))
            if not replace and target.exists():
                return False

        with self.requests_call(
            "GET", url, headers={"Referer": referer}, stream=True
        ) as response:
            self._check_status(response, stream=True)
            if target is None:
                self._copy_download(response, cast(IO[bytes], fname))
                return True

            # Publish only complete files. A concurrent download may finish first.
            pending = None
            try:
                with tempfile.NamedTemporaryFile(
                    dir=target.parent, delete=False
                ) as temp:
                    pending = Path(temp.name)
                    self._copy_download(response, temp)
                if replace:
                    pending.replace(target)
                    pending = None
                else:
                    try:
                        os.link(pending, target)
                    except FileExistsError:
                        return False
            except OSError as e:
                raise PixivError(
                    "Cannot save download.",
                    response.headers,
                    status_code=response.status_code,
                ) from e
            finally:
                if pending is not None:
                    pending.unlink(missing_ok=True)
        return True
