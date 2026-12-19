"""Parse Pixiv novel markup locally without fetching linked images."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Literal

if TYPE_CHECKING:
    from .models import WebviewNovel


@dataclass(frozen=True)
class NovelImage:
    kind: Literal["pixivimage", "uploadedimage"]
    id: str
    page: int
    image_page: int | None
    metadata: Any = None

    @property
    def url(self) -> str | None:
        if not isinstance(self.metadata, dict):
            return None
        if self.kind == "uploadedimage":
            urls = self.metadata.get("urls")
        else:
            illust = self.metadata.get("illust")
            urls = illust.get("images") if isinstance(illust, dict) else None
        if isinstance(urls, dict):
            for size in (
                "original",
                "1200x1200",
                "large",
                "medium",
                "480mw",
                "240mw",
                "small",
                "url",
            ):
                url = urls.get(size)
                if isinstance(url, str) and url.startswith("https://"):
                    return url
        return None


@dataclass(frozen=True)
class NovelDocument:
    pages: tuple[str, ...]
    chapters: tuple[tuple[int, str], ...]
    images: tuple[NovelImage, ...]

    @property
    def text(self) -> str:
        return "\n\n".join(self.pages)


_MARKUP = re.compile(
    r"\[chapter:(?P<chapter>[^\]\n]+)\]"
    r"|\[(?P<kind>pixivimage|uploadedimage):(?P<id>\d+)(?:-(?P<image_page>\d+))?\]"
    r"|\[\[(?P<link>rb|jumpuri):(?P<label>[^>\]\n]+)>(?P<value>[^\]\n]+)\]\]"
)


def _metadata(source: Any, identifier: str, page: str | None) -> Any:
    if isinstance(source, dict):
        if page and f"{identifier}-{page}" in source:
            return source[f"{identifier}-{page}"]
        return source.get(identifier)
    matches = []
    for item in source or ():
        if not isinstance(item, dict):
            continue
        item_id = str(item.get("id", item.get("novelImageId")))
        if page and item_id == f"{identifier}-{page}":
            return item
        if item_id != identifier:
            continue
        if page and str(item.get("page")) == page:
            return item
        matches.append(item)
    # Keep support for a single unnumbered entry, never guess between pages.
    if len(matches) == 1 and (not page or matches[0].get("page") is None):
        return matches[0]
    return None


def parse_novel(novel: str | WebviewNovel) -> NovelDocument:
    """Extract chapters and image references, keeping unknown markup verbatim."""
    text = novel if isinstance(novel, str) else novel.text
    chapters: list[tuple[int, str]] = []
    images: list[NovelImage] = []
    pages = []

    def replace(match: re.Match[str]) -> str:
        if match["chapter"]:
            title = match["chapter"].strip()
            chapters.append((number, title))
            return title
        if match["link"]:
            return f"{match['label'].strip()}（{match['value'].strip()}）"
        kind: Literal["uploadedimage", "pixivimage"] = (
            "uploadedimage" if match["kind"] == "uploadedimage" else "pixivimage"
        )
        identifier = match["id"]
        image_page = match["image_page"]
        metadata = None
        if not isinstance(novel, str):
            source = novel.images if kind == "uploadedimage" else novel.illusts
            metadata = _metadata(source, identifier, image_page)
        images.append(
            NovelImage(
                kind,
                identifier,
                number,
                int(image_page) if image_page else None,
                metadata,
            )
        )
        # A stable placeholder retains the position of each image in the prose.
        return match[0]

    for number, page in enumerate(text.split("[newpage]"), start=1):
        pages.append(_MARKUP.sub(replace, page))
    return NovelDocument(tuple(pages), tuple(chapters), tuple(images))
