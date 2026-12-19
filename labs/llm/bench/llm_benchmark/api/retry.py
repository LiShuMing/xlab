"""Exponential backoff retry logic with per-attempt observability callbacks."""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Callable
from typing import TypeVar

import httpx

logger = logging.getLogger(__name__)

T = TypeVar("T")

RETRYABLE_STATUSES = frozenset({429, 502, 503, 504})
_TRANSIENT_400_MARKERS = (
    "sandbox grammar compile timed out",
    "grammar compile timed out",
)
_CONTEXT_LIMIT_MARKERS = (
    "maximum context length",
    "context_length_exceeded",
    "input length",
    "too long",
    "exceeds the limit",
)


def classify_retry_error(exc: BaseException) -> tuple[str, int | None, str]:
    """Classify an API exception into ``(error_class, http_status, compact_message)``."""
    if isinstance(exc, httpx.HTTPStatusError):
        status = exc.response.status_code
        body = (exc.response.text or "")[:300].replace("\n", " ")
        lower = body.lower()
        if status == 429:
            return "http_429", status, f"HTTP 429: {body}"
        if status == 413 or (
            status == 400 and any(marker in lower for marker in _CONTEXT_LIMIT_MARKERS)
        ):
            return "context_limit", status, f"HTTP {status}: {body}"
        if status == 400 and any(marker in lower for marker in _TRANSIENT_400_MARKERS):
            return "grammar_compile_timeout", status, f"HTTP 400: {body}"
        if status == 400:
            return "http_400", status, f"HTTP 400: {body}"
        if 500 <= status < 600:
            return "http_5xx", status, f"HTTP {status}: {body}"
        return f"http_{status}", status, f"HTTP {status}: {body}"
    if isinstance(exc, httpx.TimeoutException):
        return "timeout", None, f"{type(exc).__name__}: {exc}"
    if isinstance(exc, httpx.NetworkError):
        return "network_error", None, f"{type(exc).__name__}: {exc}"
    return "error", None, f"{type(exc).__name__}: {str(exc)[:240]}"


def _is_retryable_http_status(exc: object) -> bool:
    response = getattr(exc, "response", None)
    status = getattr(response, "status_code", None)
    if status in RETRYABLE_STATUSES:
        return True
    if status == 400:
        body = str(getattr(response, "text", "") or "").lower()
        return any(marker in body for marker in _TRANSIENT_400_MARKERS)
    return False


async def with_retry(
    fn: Callable[..., T],
    *args,
    max_retries: int = 5,
    initial_delay: float = 1.0,
    max_delay: float = 60.0,
    backoff_factor: float = 2.0,
    on_attempt: Callable[[int, float, float, Exception | None], None] | None = None,
    **kwargs,
) -> T:
    """Call ``fn`` with exponential backoff retry on transient errors.

    Retries on:
        - HTTP 429 (Too Many Requests)
        - HTTP 502/503/504 (Server Errors)
        - Transient HTTP 400 ``sandbox grammar compile timed out``
        - ``httpx.TimeoutException`` / ``httpx.NetworkError``

    When ``on_attempt`` is provided, it is invoked after EVERY attempt with
    ``(attempt_idx_1based, elapsed_ms, planned_backoff_ms, exc_or_none)``.
    """
    last_exception: Exception | None = None
    delay = initial_delay

    for attempt in range(max_retries + 1):
        attempt_idx = attempt + 1
        t0 = time.perf_counter()
        try:
            result = await fn(*args, **kwargs)
            elapsed_ms = (time.perf_counter() - t0) * 1000.0
            if on_attempt is not None:
                on_attempt(attempt_idx, elapsed_ms, 0.0, None)
            return result
        except httpx.HTTPStatusError as e:
            elapsed_ms = (time.perf_counter() - t0) * 1000.0
            if _is_retryable_http_status(e):
                last_exception = e
                will_retry = attempt < max_retries
                planned_backoff_ms = delay * 1000.0 if will_retry else 0.0
                if on_attempt is not None:
                    on_attempt(attempt_idx, elapsed_ms, planned_backoff_ms, e)
                if will_retry:
                    logger.warning(
                        "HTTP %d on attempt %d/%d, retrying in %.1fs...",
                        e.response.status_code,
                        attempt_idx,
                        max_retries + 1,
                        delay,
                    )
                    await asyncio.sleep(delay)
                    delay = min(delay * backoff_factor, max_delay)
                    continue
                raise
            if on_attempt is not None:
                on_attempt(attempt_idx, elapsed_ms, 0.0, e)
            raise
        except (httpx.TimeoutException, httpx.NetworkError) as e:
            elapsed_ms = (time.perf_counter() - t0) * 1000.0
            last_exception = e
            will_retry = attempt < max_retries
            planned_backoff_ms = delay * 1000.0 if will_retry else 0.0
            if on_attempt is not None:
                on_attempt(attempt_idx, elapsed_ms, planned_backoff_ms, e)
            if will_retry:
                logger.warning(
                    "%s on attempt %d/%d, retrying in %.1fs...",
                    type(e).__name__,
                    attempt_idx,
                    max_retries + 1,
                    delay,
                )
                await asyncio.sleep(delay)
                delay = min(delay * backoff_factor, max_delay)
                continue
            raise
        except Exception as e:
            elapsed_ms = (time.perf_counter() - t0) * 1000.0
            if on_attempt is not None:
                on_attempt(attempt_idx, elapsed_ms, 0.0, e)
            raise

    assert last_exception is not None
    raise last_exception
