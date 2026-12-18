"""``/bug`` handler 的失败文案：只要不联网就能验的那部分。"""

from __future__ import annotations

from robobo.handlers.bug import BLOCKED, RATE_LIMITED, UNAVAILABLE, friendly_reason
from robobo.http import FetchError


def test_429_is_reported_as_rate_limited() -> None:
    exc = FetchError("https://bugs.debian.org/x 请求失败（HTTP 429）", status_code=429)

    assert friendly_reason(exc) is RATE_LIMITED


def test_challenge_page_is_reported_as_blocked() -> None:
    exc = FetchError("https://bugs.debian.org/x 被反爬中间件拦截：返回的是需要执行 JS 的挑战页")

    assert friendly_reason(exc) is BLOCKED


def test_other_errors_are_reported_as_unavailable() -> None:
    exc = FetchError("ConnectError: timeout", status_code=None)

    assert friendly_reason(exc) is UNAVAILABLE
