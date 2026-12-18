"""Plexarm — one retry policy for a busy answer, shared by the hooks that retry.

A busy Plexarm answers `429` or `503`, with `Retry-After`. Only those are retried.

- At most `MAX_ATTEMPTS` attempts in all (a hook passes `HOOK_MAX_ATTEMPTS`).
- After attempt `n` fails busy, it waits `max(Retry-After, U(0, 2^(n-1))) + U(0, 1)` seconds, with 1 when there is no `Retry-After`.
- No attempt starts past `TOTAL_BUDGET_SECONDS`, counted from the first.

Each attempt is numbered from 1 and sent as the `X-Plexarm-Attempt` header.
Each hook keeps a fallback that sends once.
"""

from __future__ import annotations

import random
import time
from collections.abc import Callable

#: The statuses a busy answer carries. Nothing else is retried.
RETRY_STATUSES = frozenset({429, 503})

#: Attempts in all, the first one included.
MAX_ATTEMPTS = 3

#: A hook allows one retry.
HOOK_MAX_ATTEMPTS = 2

#: No attempt starts later than this after the first one started.
TOTAL_BUDGET_SECONDS = 5.0

#: The wait when a busy answer has no readable `Retry-After`.
DEFAULT_RETRY_AFTER_SECONDS = 1.0

#: The request header that carries the attempt number, from 1.
ATTEMPT_HEADER = "X-Plexarm-Attempt"


def retry_after_seconds(value: str | None) -> float | None:
    """`Retry-After` as seconds: None when absent, the number when it is whole
    seconds, and infinity for anything else."""
    if value is None:
        return None
    value = value.strip()
    if value.isdigit():
        return float(value)
    return float("inf")


def delay_seconds(attempt: int, retry_after: float | None, rand: Callable[[], float] = random.random) -> float:
    """The wait after attempt `attempt` (from 1) was answered busy."""
    floor = DEFAULT_RETRY_AFTER_SECONDS if retry_after is None else retry_after
    return max(floor, rand() * 2 ** (attempt - 1)) + rand()


def with_retry(
    attempt_once: Callable[[int], tuple[int, float | None]],
    *,
    max_attempts: int = MAX_ATTEMPTS,
    budget_seconds: float = TOTAL_BUDGET_SECONDS,
    sleep: Callable[[float], None] = time.sleep,
    clock: Callable[[], float] = time.monotonic,
    rand: Callable[[], float] = random.random,
) -> tuple[int, int]:
    """Run `attempt_once(n)` until it is not busy or the policy says stop.
    `attempt_once` returns `(status, retry_after)`: the HTTP status (0 for no answer) and
    `retry_after_seconds` of the answer. This returns `(last status, attempts made)`."""
    started = clock()
    attempt = 1
    status, retry_after = attempt_once(attempt)
    while status in RETRY_STATUSES and attempt < max_attempts:
        wait = delay_seconds(attempt, retry_after, rand)
        if clock() - started + wait > budget_seconds:
            break
        sleep(wait)
        attempt += 1
        status, retry_after = attempt_once(attempt)
    return status, attempt
