"""Asyncio adapter. Each client owns a serialized HTTP session."""

from __future__ import annotations

import asyncio
from concurrent.futures import ThreadPoolExecutor
from contextvars import copy_context
from functools import partial, wraps
from pathlib import Path
from typing import Any, AsyncIterator, Callable, Coroutine, Iterable, Iterator

from .aapi import AppPixivAPI
from .downloads import DownloadResult, downloads
from .pagination import PAGE_FIELDS, check_limit
from .results import ApiResponse


class AsyncAppPixivAPI:
    """Await the same business methods as AppPixivAPI, without blocking the event loop."""

    def __init__(self, **options: Any) -> None:
        self._client = AppPixivAPI(**options)
        self._executor = ThreadPoolExecutor(max_workers=1)
        self._closing: asyncio.Future[Any] | None = None

    async def __aenter__(self) -> AsyncAppPixivAPI:
        if self._closing is not None:
            raise RuntimeError("Client is closed.")
        return self

    async def __aexit__(self, *exc: Any) -> None:
        await self.aclose()

    async def aclose(self) -> None:
        if self._closing is None:
            loop = asyncio.get_running_loop()
            # A cancelled await cannot interrupt a Requests call already in progress.
            self._closing = loop.run_in_executor(
                self._executor, self._client.requests.close
            )
            self._executor.shutdown(wait=False)
        await asyncio.shield(self._closing)

    async def _run(self, fn: Callable[..., Any], *args: Any, **kwargs: Any) -> Any:
        if self._closing is not None:
            raise RuntimeError("Client is closed.")
        loop = asyncio.get_running_loop()
        return await loop.run_in_executor(
            self._executor, copy_context().run, partial(fn, *args, **kwargs)
        )

    def __getattr__(self, name: str) -> Callable[..., Coroutine[Any, Any, Any]]:
        if name.startswith("_") or not callable(getattr(AppPixivAPI, name, None)):
            raise AttributeError(name)
        method = getattr(self._client, name)

        @wraps(method)
        async def call(*args: Any, **kwargs: Any) -> Any:
            return await self._run(method, *args, **kwargs)

        return call

    @property
    def user_id(self) -> int | str:
        return self._client.user_id

    @property
    def refresh_token(self) -> str | None:
        return self._client.refresh_token

    async def _iterate(self, iterator: Iterator[Any]) -> AsyncIterator[Any]:
        end = object()
        while True:
            item = await self._run(next, iterator, end)
            if item is end:
                return
            yield item

    def iter_pages(self, method: str, **params: Any) -> AsyncIterator[ApiResponse]:
        return self._iterate(self._client.iter_pages(method, **params))

    async def iter_items(
        self,
        method: str,
        *,
        key: str | None = None,
        limit: int | None = None,
        max_pages: int | None = None,
        **params: Any,
    ) -> AsyncIterator[Any]:
        check_limit(limit)
        if limit == 0:
            return
        # A synchronous next(item) can fetch arbitrarily many empty pages.
        async for page in self.iter_pages(method, max_pages=max_pages, **params):
            for item in page.items(key or PAGE_FIELDS[method]):
                yield item
                if limit is not None:
                    limit -= 1
                    if not limit:
                        return

    async def download_many(
        self, urls: Iterable[str], *, path: str | Path = ".", replace: bool = False
    ) -> list[DownloadResult]:
        """Submit one file at a time so cancellation stops the rest of the batch."""
        batch = downloads(self._client, urls, Path(path), replace)
        return [result async for result in self._iterate(batch)]
