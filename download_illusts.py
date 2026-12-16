#!/usr/bin/env python
"""Download ranked illustrations with PixivInk using four output options."""

import os
import sys
from io import BytesIO
from urllib.parse import urlsplit

from pixivink import AppPixivAPI, ByPassSniApi

sys.dont_write_bytecode = True


def main() -> None:
    sni = False
    if not sni:
        api = AppPixivAPI()
    else:
        api = ByPassSniApi()
        api.require_appapi_hosts()
    api.auth(refresh_token=os.environ["PIXIV_REFRESH_TOKEN"])

    json_result = api.illust_ranking("day", date="2019-01-01")

    directory = "illusts"
    if not os.path.exists(directory):
        os.makedirs(directory)  # noqa: PTH103

    # Save up to four works from the daily ranking.
    for idx, illust in enumerate(json_result.illusts[:4]):
        image_url = (
            illust.meta_single_page.original_image_url or illust.image_urls.large
        )
        print(f"{illust.title}: {image_url}")

        extension = os.path.splitext(urlsplit(image_url).path)[1]

        # Use the URL basename, a custom name, a filename or a binary stream.
        if idx == 0:
            api.download(image_url, path=directory, name=None)
        elif idx == 1:
            name = f"illust_id_{illust.id}{extension}"
            api.download(image_url, path=directory, name=name)
        elif idx == 2:  # noqa: PLR2004
            fname = f"illust_{illust.id}{extension}"
            api.download(image_url, path=directory, fname=fname)
        else:
            # Complete the stream download before creating a new destination.
            destination = os.path.join(directory, f"illust_{illust.id}{extension}")
            if os.path.exists(destination):
                continue
            with BytesIO() as output:
                api.download(image_url, fname=output)
                try:
                    with open(destination, "xb") as image:
                        image.write(output.getbuffer())
                except FileExistsError:
                    continue


if __name__ == "__main__":
    main()
