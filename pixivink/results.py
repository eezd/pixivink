"""A common view over response models, JSON dictionaries and empty responses."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from .models import BasePixivpyModel
from .utils import JsonDict, PixivError


def _normalize(value: Any) -> Any:
    if isinstance(value, BasePixivpyModel):
        # Iteration returns model fields and extra keys on both Pydantic versions.
        value = dict(value)
    if isinstance(value, dict):
        return JsonDict((key, _normalize(item)) for key, item in value.items())
    if isinstance(value, list):
        return [_normalize(item) for item in value]
    return value


@dataclass(frozen=True)
class ApiResponse:
    """Read a uniform snapshot without changing the endpoint's return type."""

    data: Any

    def __post_init__(self) -> None:
        object.__setattr__(self, "data", _normalize(self.data))

    @property
    def next_url(self) -> str | None:
        url = self.data.get("next_url") if isinstance(self.data, dict) else None
        if url is not None and not isinstance(url, str):
            raise PixivError("Invalid pagination link.")
        return url

    def items(self, key: str | None = None) -> list[Any]:
        """Read a top-level array or the selected collection."""
        values = self.data
        if key is not None:
            for field in key.split("."):
                values = values.get(field) if isinstance(values, dict) else None
        if not isinstance(values, list):
            raise PixivError(f"Expected a list for {key or 'response'}.")
        return values
