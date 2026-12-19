"""Batch downloads use the same atomic file handling as single downloads."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Iterable, Iterator, Literal
from urllib.parse import urlsplit

from .utils import PixivError

if TYPE_CHECKING:
    from .api import BasePixivAPI


@dataclass(frozen=True)
class DownloadResult:
    url: str
    path: Path | None
    status: Literal["saved", "skipped", "failed"]
    error: PixivError | None = None


def downloads(
    client: BasePixivAPI, urls: Iterable[str], folder: Path, replace: bool
) -> Iterator[DownloadResult]:
    if isinstance(urls, str):
        raise TypeError("Pass an iterable of URLs, not a single string.")
    folder.mkdir(parents=True, exist_ok=True)
    names: dict[Path, str] = {}
    for url in urls:
        target = None
        try:
            link = urlsplit(url)
            name = link.path.rsplit("/", 1)[-1]
            if (
                link.scheme not in ("https", "http")
                or not link.hostname
                or name in ("", ".", "..")
                or any(char in name for char in ("\\", ":", "\x00"))
            ):
                raise PixivError("Invalid download URL or filename.")
            target = folder / name
            if names.setdefault(target, url) != url:
                raise PixivError("Conflicting batch filenames.")
            saved = client.download(url, path=folder, name=name, replace=replace)
        except PixivError as exc:
            yield DownloadResult(url, target, "failed", exc)
        except (ValueError, OSError) as exc:
            reason = (
                "Cannot save download."
                if isinstance(exc, OSError)
                else "Invalid download URL."
            )
            error = PixivError(reason)
            error.__cause__ = exc
            yield DownloadResult(url, target, "failed", error)
        else:
            yield DownloadResult(url, target, "saved" if saved else "skipped")
