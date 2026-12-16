#!/usr/bin/env python
"""Request English tag translations with PixivInk."""

import os
import sys
from datetime import datetime, timedelta

from pixivink import AppPixivAPI

sys.dont_write_bytecode = True


def main() -> None:
    aapi = AppPixivAPI()
    aapi.set_accept_language("en-us")

    aapi.auth(refresh_token=os.environ["PIXIV_REFRESH_TOKEN"])
    date = datetime.now() - timedelta(days=5)
    json_result = aapi.illust_ranking("day", date=date)

    print("Illustrations and tags with English translations where available")

    for illust in json_result.illusts[:3]:
        print(
            'Illustration: "'
            + str(illust.title)
            + '"\nTags: '
            + str(illust.tags)
            + "\n"
        )


if __name__ == "__main__":
    main()
