from __future__ import annotations

import gzip
import hashlib
import json
import math
import os
import tempfile
import time
import zlib
from datetime import datetime, timezone
from itertools import chain
from pathlib import Path
from typing import IO, Any, Iterator, cast
from urllib.parse import urlsplit

import cloudscraper  # type: ignore[unused-ignore]
from requests.exceptions import ConnectionError as RequestsConnectionError
from requests.exceptions import RequestException, SSLError, Timeout
from requests.structures import CaseInsensitiveDict
from urllib3.exceptions import HTTPError as StreamError

from .policy import RequestClock, RequestPolicy
from .utils import JsonDict, ParamDict, ParsedJson, PixivError, Response


# @typechecked
class BasePixivAPI:
    """Shared HTTP, authentication and download methods for PixivInk clients."""

    client_id = "MOBrBDS8blbauoSck0ZfDbtuzpyT"
    client_secret = "lsACyCD94FhDUtGTXi3QzcFE2uU1hqtDaKeqrdwj"
    hash_secret = "28c1fdd170a5204386cb1313c7077b34f83e4aaf4aa829ce78c231e05b0bae2c"

    def __init__(
        self, *, policy: RequestPolicy | None = None, **requests_kwargs: Any
    ) -> None:
        """Configure the HTTP session and default request options."""
        self.policy = policy or RequestPolicy()
        self._clock = RequestClock()
        self._expires_at: float | None = None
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
        *,
        files: ParamDict = None,
    ) -> Response:
        """Send an HTTP request to Pixiv."""
        return self._request(method, url, headers, params, data, stream, files)

    def _request(
        self,
        method: str,
        url: str,
        headers: ParamDict | CaseInsensitiveDict[Any],
        params: ParamDict,
        data: ParamDict,
        stream: bool,
        files: ParamDict,
        *,
        refresh: bool = False,
    ) -> Response:
        retries = self.policy.max_retries if method == "GET" else 0
        attempt = 0
        unauthorized = False
        refreshed = False
        while True:
            expires_at = self._expires_at if refresh else None
            if unauthorized or not self._clock.wait(
                self.policy.min_interval, expires_at
            ):
                # Both expiry and a 401 consume the same one-time refresh.
                if refreshed:
                    raise PixivError(
                        "Access token expired before the request could be sent."
                    )
                self.auth()
                refreshed = True
                unauthorized = False
                headers = CaseInsensitiveDict(headers or {})
                headers["Authorization"] = f"Bearer {self.access_token}"
                continue
            try:
                response = self._send(method, url, headers, params, data, stream, files)
            except PixivError as exc:
                cause = exc.__cause__
                if (
                    attempt >= retries
                    or exc.status_code is not None
                    or not isinstance(cause, (Timeout, RequestsConnectionError))
                    or isinstance(cause, SSLError)
                ):
                    raise
                delay = self.policy.retry_delay(attempt, None)
            else:
                if (
                    refresh
                    and not refreshed
                    and method == "GET"
                    and response.status_code == 401
                ):
                    try:
                        self._check_status(response)
                    except PixivError as exc:
                        if exc.reason == "Rate Limit":
                            raise
                    response.close()
                    # Replay once without resetting the transient retry budget.
                    unauthorized = True
                    continue
                if attempt >= retries or response.status_code not in (
                    429,
                    500,
                    502,
                    503,
                    504,
                ):
                    return response
                if (
                    not stream
                    and response.status_code != 429
                    and self._rate_limit_body(response.text)
                ):
                    return response
                delay = self.policy.retry_delay(
                    attempt, response.headers.get("Retry-After")
                )
                if delay is None:
                    return response
                response.close()
            attempt += 1
            if delay:
                time.sleep(delay)

    def _send(
        self,
        method: str,
        url: str,
        headers: ParamDict | CaseInsensitiveDict[Any],
        params: ParamDict,
        data: ParamDict,
        stream: bool,
        files: ParamDict,
    ) -> Response:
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
            if method in ("POST", "DELETE"):
                # A 307/308 would replay the write inside Requests, outside our policy.
                options = {**self.requests_kwargs, "allow_redirects": False}
                if method == "POST" and files is not None:
                    # Requests generates the multipart boundary together with the body.
                    merged_headers.pop("Content-Type", None)
                    options["files"] = files
                send = self.requests.post if method == "POST" else self.requests.delete
                response = send(
                    url,
                    params=params,
                    data=data,
                    headers=merged_headers,
                    stream=stream,
                    **options,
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
    def _rate_limit_body(cls, body: str) -> bool:
        try:
            return cls._is_rate_limit(json.loads(body))
        except (ValueError, RecursionError):
            return False  # Preserve the HTTP error for non-JSON responses.

    @classmethod
    def _check_status(cls, response: Response, *, stream: bool = False) -> None:
        status = response.status_code
        if status == 200 or (not stream and 200 <= status < 300):
            return
        body = None if stream else response.text
        limited = status == 429 or (body and cls._rate_limit_body(body))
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

    def set_auth(
        self,
        access_token: str,
        refresh_token: str | None = None,
        *,
        expires_in: float | None = None,
    ) -> None:
        if expires_in is not None and (not math.isfinite(expires_in) or expires_in < 0):
            raise ValueError("expires_in must be finite and non-negative.")
        self._expires_at = None if expires_in is None else time.monotonic() + expires_in
        self.access_token = access_token
        self.refresh_token = refresh_token
        # Only a validated login response associates the tokens with a user.
        self.user_id = 0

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

        lifetime = payload.get("expires_in", token.get("expires_in"))
        try:
            seconds = float(lifetime)
        except (TypeError, ValueError, OverflowError):
            seconds = -1
        self.set_auth(
            access,
            refresh,
            expires_in=seconds if math.isfinite(seconds) and seconds >= 0 else None,
        )
        self.user_id = user_id
        return token

    @staticmethod
    def _download_chunks(response: Response, encoding: str) -> Iterator[bytes]:
        chunk_size = 64 * 1024
        if encoding in ("gzip", "x-gzip") and not getattr(
            response, "_content_consumed", False
        ):
            # urllib3 may yield all pixels before noticing a missing gzip trailer.
            # Read the encoded stream so GzipFile checks EOF, CRC and decoded size.
            response.raw.decode_content = False
            with gzip.GzipFile(fileobj=response.raw, mode="rb") as body:
                while chunk := body.read(chunk_size):
                    yield chunk
        else:
            yield from response.iter_content(chunk_size=chunk_size)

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
        encoding = response.headers.get("Content-Encoding", "identity").strip().lower()
        try:
            # The server can split even the HTML signature across HTTP chunks.
            chunks = BasePixivAPI._download_chunks(response, encoding)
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
        except (OSError, ValueError, EOFError, zlib.error, StreamError) as e:
            raise PixivError(
                "Download interrupted.",
                response.headers,
                status_code=response.status_code,
            ) from e

        # Content-Length counts encoded bytes, whereas iter_content yields decoded bytes.
        expected = response.headers.get("Content-Length")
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
            try:
                if not replace and target.exists():
                    return False
            except OSError as e:
                raise PixivError("Cannot check download destination.") from e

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
