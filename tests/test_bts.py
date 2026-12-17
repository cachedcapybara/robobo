"""BTS 抓取层的单元测试：不联网，只用假的 client。"""

from __future__ import annotations

import asyncio

import pytest

from robobo.http import FetchError
from robobo.services import bts

PAGE = """
<html><body>
  <h1>Debian Bug report logs - <a href="mailto:1102132@bugs.debian.org">#1102132</a><br>
  ITP: anubis</h1>
  <div class="buginfo"><p>Severity: wishlist</p></div>
</body></html>
"""

CHALLENGE = """
<html><head><title>I Challenge Thee</title></head>
<body><script>const m = document.cookie.match(/pow_challenge=([^;]+)/);</script></body></html>
"""


class FakeResponse:
    def __init__(self, text: str, status_code: int = 200) -> None:
        self.text = text
        self.status_code = status_code

    @property
    def is_error(self) -> bool:
        return self.status_code >= 400


class FakeClient:
    def __init__(self, response: FakeResponse) -> None:
        self.response = response
        self.calls: list[tuple[str, dict | None]] = []

    async def get(self, url: str, headers: dict | None = None) -> FakeResponse:
        self.calls.append((url, headers))
        return self.response


def test_fetch_bug_uses_cgi_url_and_dedicated_ua() -> None:
    async def run() -> None:
        client = FakeClient(FakeResponse(PAGE))

        info = await bts.fetch_bug(client, "1102132")

        assert info.title == "ITP: anubis"
        url, headers = client.calls[0]
        assert url == "https://bugs.debian.org/cgi-bin/bugreport.cgi?bug=1102132"
        assert headers == bts.BTS_HEADERS
        assert "Mozilla" not in bts.BTS_USER_AGENT
        assert "no-JS" in bts.BTS_USER_AGENT

    asyncio.run(run())


def test_fetch_bug_rejects_challenge_page() -> None:
    async def run() -> None:
        client = FakeClient(FakeResponse(CHALLENGE))

        with pytest.raises(FetchError, match="挑战页"):
            await bts.fetch_bug(client, "1102132")

    asyncio.run(run())


def test_is_challenge_page_ignores_bug_title_mentions() -> None:
    # bug 标题里出现 anubis 是正常内容，不算挑战页
    page = (
        "<html><head><title>#1102132 - ITP: anubis</title></head>"
        '<body><div class="buginfo"><p>Severity: wishlist</p></div></body></html>'
    )

    assert bts.is_challenge_page(page) is False
    assert bts.is_challenge_page(CHALLENGE) is True
