"""共享的 HTTP 客户端与带重试的抓取工具。

所有出站请求都必须有超时，这是避免一个慢站点拖死整个 bot 的关键。
"""

from __future__ import annotations

import asyncio
import logging
from typing import Final
from urllib.parse import urlsplit

import httpx

log = logging.getLogger(__name__)

USER_AGENT: Final = "robobo/0.2 (+https://github.com/cachedcapybara/robobo)"
RETRY_STATUS: Final = frozenset({429, 500, 502, 503, 504})


class FetchError(RuntimeError):
    """抓取失败（网络错误、超时或服务端错误）。"""

    def __init__(
        self,
        message: str,
        *,
        status_code: int | None = None,
        detail: str = "",
        host: str = "",
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        # 对端主机（拿到了就记）
        self.host = host
        # 给日志用的附加线索（对端 IP、服务端自述原因等），不含正文
        self.detail = detail

    def diagnostic(self) -> str:
        """给 handler 写日志用的一行诊断。"""
        parts = [f"HTTP {self.status_code}"] if self.status_code else []
        if self.host:
            parts.append(f"host={self.host}")
        if self.detail:
            parts.append(self.detail)
        return "｜".join(parts)


class NotFound(FetchError):
    """目标页面返回 404。"""


def create_client(proxy: str | None = None) -> httpx.AsyncClient:
    return httpx.AsyncClient(
        timeout=httpx.Timeout(10.0, connect=5.0),
        follow_redirects=True,
        headers={"User-Agent": USER_AGENT},
        proxy=proxy,
    )


async def fetch_text(
    client: httpx.AsyncClient,
    url: str,
    *,
    headers: dict[str, str] | None = None,
    attempts: int = 3,
    backoff: float = 0.5,
) -> str:
    """GET 一个页面并返回文本，对网络错误和 5xx/429 做指数退避重试。

    ``headers`` 会覆盖客户端默认头（例如某些站点要单独指定 UA）。
    """
    last_error = "unknown error"
    last_response: httpx.Response | None = None

    for attempt in range(attempts):
        try:
            # 没有额外头时保持原样的单参数调用，假的 client 不必支持 headers 关键字
            response = await (client.get(url, headers=headers) if headers else client.get(url))
        except httpx.HTTPError as exc:
            last_error = f"{type(exc).__name__}: {exc}"
        else:
            last_response = response
            if response.status_code == 404:
                raise NotFound(url)
            if response.status_code not in RETRY_STATUS:
                if response.is_error:
                    raise FetchError(
                        f"{url} 返回 HTTP {response.status_code}",
                        status_code=response.status_code,
                        detail=_response_detail(response),
                        host=_host_of(url),
                    )
                return response.text
            last_error = f"HTTP {response.status_code}"

        if attempt + 1 < attempts:
            await asyncio.sleep(backoff * (2**attempt))

    raise FetchError(
        f"{url} 请求失败（{last_error}）",
        status_code=last_response.status_code if last_response is not None else None,
        detail=_response_detail(last_response),
        host=_host_of(url),
    )


async def fetch_text_conditional(
    client: httpx.AsyncClient,
    url: str,
    *,
    etag: str | None = None,
    attempts: int = 3,
    backoff: float = 0.5,
) -> tuple[str | None, str | None]:
    """GET 一个页面，带 ``If-None-Match`` 做条件请求。

    返回 ``(text, etag)``：内容未变时 ``text`` 为 ``None``（HTTP 304），
    ``etag`` 为响应携带的新 ETag（无则回传传入值）。
    """
    headers = {"If-None-Match": etag} if etag else None
    last_error = "unknown error"

    for attempt in range(attempts):
        try:
            if headers:
                response = await client.get(url, headers=headers)
            else:
                response = await client.get(url)
        except httpx.HTTPError as exc:
            last_error = f"{type(exc).__name__}: {exc}"
        else:
            response_etag = _response_etag(response) or etag
            if response.status_code == 304:
                return None, response_etag
            if response.status_code == 404:
                raise NotFound(url)
            if response.status_code not in RETRY_STATUS:
                if response.is_error:
                    raise FetchError(f"{url} 返回 HTTP {response.status_code}")
                return response.text, response_etag
            last_error = f"HTTP {response.status_code}"

        if attempt + 1 < attempts:
            await asyncio.sleep(backoff * (2**attempt))

    raise FetchError(f"{url} 请求失败（{last_error}）")


def _host_of(url: str) -> str:
    try:
        return urlsplit(str(url)).hostname or ""
    except ValueError:  # pragma: no cover - 只用于诊断
        return ""


def _response_detail(response: httpx.Response | None) -> str:
    """拼一段给日志看的线索：对端 IP + 服务端自述的拦截原因。"""
    if response is None:
        return ""

    parts: list[str] = []

    extensions = getattr(response, "extensions", None) or {}
    network_stream = extensions.get("network_stream")
    peer = None
    if network_stream is not None:
        getter = getattr(network_stream, "get_extra_info", None)
        if callable(getter):
            try:
                peer = getter("server_addr")
            except Exception:  # pragma: no cover - 只求诊断，不因取不到而失败
                peer = None
    if peer:
        host = peer[0]
        port = peer[1] if len(peer) > 1 else ""
        parts.append(f"对端 {host}" + (f":{port}" if port else ""))

    body = (getattr(response, "text", "") or "")[:2000]
    for line in body.splitlines():
        line = line.strip()
        if line.startswith(("Reason:", "Client IP:", "User-Agent:")):
            parts.append(line)

    return "；".join(parts)


def _response_etag(response: httpx.Response) -> str | None:
    headers = getattr(response, "headers", None)
    if headers is None:
        return None
    return headers.get("etag")
