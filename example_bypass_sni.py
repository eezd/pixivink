"""Read illustration rankings with the PixivInk ByPassSniApi client."""

import os
import sys
from datetime import datetime, timedelta

from pixivink import ByPassSniApi

sys.dont_write_bytecode = True


def main() -> None:
    api = ByPassSniApi()
    api.require_appapi_hosts()
    api.set_accept_language("en-us")

    api.auth(refresh_token=os.environ["PIXIV_REFRESH_TOKEN"])
    date = datetime.now() - timedelta(days=5)
    json_result = api.illust_ranking("day", date=date)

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
