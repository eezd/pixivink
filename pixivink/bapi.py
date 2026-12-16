from __future__ import annotations

import logging
from ipaddress import IPv4Address
from typing import Any

import requests
from requests_toolbelt.adapters import host_header_ssl  # type: ignore[unused-ignore]

from .aapi import AppPixivAPI

logger = logging.getLogger(__name__)


# @typechecked
class ByPassSniApi(AppPixivAPI):
    def __init__(self, **requests_kwargs: Any) -> None:
        """Configure the HTTP session and default request options."""
        super(AppPixivAPI, self).__init__(**requests_kwargs)
        session = requests.Session()
        session.mount("https://", host_header_ssl.HostHeaderSSLAdapter())
        self.requests = session

    def require_appapi_hosts(
        self, hostname: str = "app-api.secure.pixiv.net", timeout: int = 3
    ) -> str | bool:
        """通过 DoH 服务请求真实的 IP 地址。"""
        URLS = (
            "https://1.0.0.1/dns-query",
            "https://1.1.1.1/dns-query",
            "https://doh.dns.sb/dns-query",
            "https://cloudflare-dns.com/dns-query",
        )
        headers = {"Accept": "application/dns-json"}
        params = {
            "name": hostname,
            "type": "A",
            "do": "false",
            "cd": "false",
        }

        for url in URLS:
            try:
                response = requests.get(
                    url, headers=headers, params=params, timeout=timeout
                )
                response.raise_for_status()
                answers = response.json()["Answer"]
                for answer in answers:
                    if answer.get("type", 1) == 1:
                        address = IPv4Address(answer["data"])
                        self.hosts = f"https://{address}"
                        return self.hosts
            except (
                requests.RequestException,
                KeyError,
                ValueError,
                TypeError,
                AttributeError,
            ):
                logger.debug("Unable to resolve hostname via %s", url, exc_info=True)

        return False
