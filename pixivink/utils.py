from __future__ import annotations

import typing
from typing import Any, Dict, Optional

import requests

if typing.TYPE_CHECKING:
    from requests.structures import CaseInsensitiveDict


# from typeguard import typechecked

ParamDict = Optional[Dict[str, Any]]
ParsedJson = Any
Response = requests.Response


# @typechecked
class PixivError(Exception):
    """Report a PixivInk request, authentication or response error."""

    def __init__(
        self,
        reason: str,
        header: dict[str, Any] | CaseInsensitiveDict[Any] | None = None,
        body: Any = None,
        status_code: int | None = None,
    ) -> None:
        self.reason = str(reason)
        self.header = header
        self.body = body
        self.status_code = status_code
        super().__init__(self.reason)

    def __str__(self) -> str:
        return self.reason


# @typechecked
class JsonDict(dict):  # type: ignore[type-arg]
    """Expose JSON object keys as dictionary entries and attributes."""

    def __getattr__(self, attr: Any) -> Any:
        return self.get(attr)

    def __setattr__(self, attr: Any, value: Any) -> None:
        self[attr] = value
