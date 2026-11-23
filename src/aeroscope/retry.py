"""Capped exponential backoff with full jitter (spec section 7).

Only ``TransientProviderError`` (429/500/502/503/504 and timeouts) is retried.
A server Retry-After is honored as-is when it is within ``max_retry_after``;
a longer one is treated as a failure rather than stalling the run.
"""

from __future__ import annotations

import random
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import TypeVar

from aeroscope.errors import ProviderError, RateLimitError

T = TypeVar("T")

RETRY_STATUSES = frozenset({429, 500, 502, 503, 504})


@dataclass
class RetryPolicy:
    max_attempts: int = 4
    base_delay: float = 0.5
    max_delay: float = 8.0
    max_retry_after: float = 30.0
    sleep: Callable[[float], None] = field(default=time.sleep, repr=False)
    rand: Callable[[], float] = field(default=random.random, repr=False)

    def backoff(self, attempt: int) -> float:
        """Delay before retry number ``attempt`` (1-based): uniform(0, min(cap, base*2^(n-1)))."""
        return self.rand() * min(self.max_delay, self.base_delay * 2 ** (attempt - 1))


def call_with_retry(
    fn: Callable[[], T],
    policy: RetryPolicy,
    on_retry: Callable[[int, ProviderError, float], None] | None = None,
) -> tuple[T, int]:
    """Run ``fn``; return (result, attempts). Re-raises the last error with ``attempts`` set."""
    attempt = 0
    while True:
        attempt += 1
        try:
            return fn(), attempt
        except ProviderError as exc:
            exc.attempts = attempt
            if not exc.retriable or attempt >= policy.max_attempts:
                raise
            if isinstance(exc, RateLimitError) and exc.retry_after is not None:
                if exc.retry_after > policy.max_retry_after:
                    raise
                delay = exc.retry_after
            else:
                delay = policy.backoff(attempt)
            if on_retry:
                on_retry(attempt, exc, delay)
            policy.sleep(delay)
