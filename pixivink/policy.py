"""Opt-in request pacing and bounded GET retries."""

from __future__ import annotations

import math
import time
from dataclasses import dataclass
from email.utils import parsedate_to_datetime
from threading import Lock


@dataclass(frozen=True)
class RequestPolicy:
    """All durations are in seconds. Defaults preserve single-attempt requests."""

    min_interval: float = 0
    max_retries: int = 0
    backoff: float = 1
    max_delay: float = 60
    auto_refresh: bool = False

    def __post_init__(self) -> None:
        if type(self.max_retries) is not int or self.max_retries < 0:
            raise ValueError("max_retries must be a non-negative integer.")
        if not isinstance(self.auto_refresh, bool):
            raise ValueError("auto_refresh must be a boolean.")
        for value in (self.min_interval, self.backoff, self.max_delay):
            if not math.isfinite(value) or value < 0:
                raise ValueError("Request delays must be finite and non-negative.")

    def retry_delay(self, attempt: int, retry_after: str | None) -> float | None:
        """Never retry earlier than the server requests."""
        delay: float = min(self.max_delay, self.backoff * 2 ** min(attempt, 60))
        if retry_after:
            try:
                if retry_after.strip().isdigit():
                    wait = float(retry_after)
                else:
                    wait = parsedate_to_datetime(retry_after).timestamp() - time.time()
            except (TypeError, ValueError, OverflowError, OSError):
                return delay
            if wait > self.max_delay:
                return None
            delay = max(wait, delay)
        return delay


class RequestClock:
    def __init__(self) -> None:
        self._lock = Lock()
        self._next = 0.0

    def wait(self, interval: float, expires_at: float | None = None) -> bool:
        """Reserve a send time unless the token has expired while waiting."""
        if not interval and expires_at is None:
            return True
        with self._lock:
            remaining = self._next - time.monotonic()
            if remaining > 0:
                time.sleep(remaining)
            now = time.monotonic()
            if expires_at is not None and now >= expires_at:
                # The refresh request can use this slot instead.
                return False
            self._next = now + interval
            return True
