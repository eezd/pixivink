"""Run the notebook examples offline with the optional notebook dependencies."""

import json
import sqlite3
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock

import pandas as pd
from sqlalchemy.exc import SQLAlchemyError

from pixivink import AppPixivAPI

ROOT = Path(__file__).resolve().parents[2]


def load_example(name, client):
    path = ROOT / "notebooks" / f"{name[0].lower()}{name[1:]}.ipynb"
    source = next(
        "".join(cell["source"])
        for cell in json.loads(path.read_text(encoding="utf-8"))["cells"]
        if cell["cell_type"] == "code" and f"class {name}:" in "".join(cell["source"])
    )
    namespace = {"api": client}
    exec(compile(source, str(path), "exec"), namespace)
    return namespace[name]


def check(database):
    client = Mock(parse_qs=AppPixivAPI.parse_qs)
    crawler = load_example("PixivCrawler", client)(client, database)
    downloader = load_example("PixivDownloader", client)(database)
    crawler.randSleep = Mock()
    try:
        downloader.DBIllusts()
    except sqlite3.OperationalError:
        assert not Path(database).exists()
    else:
        raise AssertionError("Opening a missing database should fail")

    fixture = ROOT / "tests/fixtures/json/illust_ranking.json"
    works = AppPixivAPI.parse_json(fixture.read_text(encoding="utf-8")).illusts
    client.illust_ranking.side_effect = [
        Mock(illusts=works[:2], next_url="?offset=2"),
        Mock(illusts=works[1:4], next_url="?offset=4"),
    ]
    frame = crawler.GetIllustRanking("day", "2025-02-04", total=3)
    assert frame.index.tolist() == [work.id for work in works[:3]]
    assert client.illust_ranking.call_count == 2
    crawler.UpdateIllusts(pd.concat([frame, frame]))
    original = downloader.DBIllusts()
    assert original.index.tolist() == frame.index.tolist()
    assert downloader.getImageUrls(original.iloc[0], origin=False) == [
        works[0].image_urls.square_medium
    ]

    # SQLite cannot bind this value. A failed insert must undo the table replacement.
    invalid = frame.iloc[:1].copy()
    invalid["unsupported"] = [object()]
    try:
        crawler.UpdateIllusts(invalid)
    except (SQLAlchemyError, pd.errors.DatabaseError):
        pass
    else:
        raise AssertionError("SQLite accepted a non-bindable object")
    pd.testing.assert_frame_equal(original, downloader.DBIllusts())
    updated = frame.iloc[:1].assign(title="Updated")
    crawler.UpdateIllusts(updated)
    final = downloader.DBIllusts()
    assert len(final) == 3 and final.loc[works[0].id, "title"] == "Updated"


if __name__ == "__main__":
    with TemporaryDirectory() as directory:
        check(str(Path(directory) / "example.db"))
    print("Notebook checks passed")
