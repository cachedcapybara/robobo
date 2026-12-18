"""Debian BTS（bugs.debian.org）页面抓取与解析。"""

from __future__ import annotations

import html
import re
from dataclasses import dataclass

import httpx
from bs4 import BeautifulSoup
from bs4.element import Tag

from ..http import USER_AGENT, FetchError, fetch_text

# 直接请求 CGI 路径：``https://bugs.debian.org/<id>`` 只是一次 302，多一跳就多一次
# 被前端（Varnish）限流的机会；robots.txt 也只显式放行 ``/cgi-bin/bugreport.cgi?bug=``。
BUG_URL = "https://bugs.debian.org/cgi-bin/bugreport.cgi?bug={bug_id}"
BUG_PAGE = "https://bugs.debian.org/{bug_id}"

# bugs.debian.org 前面的 Varnish 会按 UA 分流：带 "Mozilla/5.0" 等浏览器标记的请求会被
# 挡到 JS 挑战页，其余 UA 正常放行。这里沿用全站 UA，但显式声明不支持 JS，
# 万一将来 BTS 也换上挑战中间件，优先级更低的 "no-JS" 规则能直接放行。
# 改这里之前请先实测，见 README「为什么 /bug 单独设置 UA」。
BTS_USER_AGENT = f"{USER_AGENT} (no-JS)"

BTS_HEADERS = {"User-Agent": BTS_USER_AGENT}

# <h1> 里编号是单独的链接节点，拼接后形如 "#123 标题"；<title> 里带日志前缀
_TITLE_PREFIX = re.compile(r"^(?:Debian Bug report logs?\s*[-:]\s*)", re.IGNORECASE)
_TITLE_ID = re.compile(r"^(?:Debian Bug report logs?\s*[-:]\s*)?#\s*\d+\s*[.,:]?\s*")
# 带 JS 挑战的中间件（Anubis 等）会以 200 返回一个需要执行脚本才能通过的页面
_CHALLENGE_MARKERS = ("challenge-platform", "pow_challenge", "I Challenge Thee")


@dataclass(frozen=True, slots=True)
class BugInfo:
    bug_id: str
    title: str
    package: str = ""
    severity: str = ""
    tags: tuple[str, ...] = ()
    status: str = ""


async def fetch_bug(client: httpx.AsyncClient, bug_id: str) -> BugInfo:
    url = BUG_URL.format(bug_id=bug_id)
    markup = await fetch_text(client, url, headers=BTS_HEADERS)
    if is_challenge_page(markup):
        raise FetchError(
            f"{url} 被反爬中间件拦截：返回的是需要执行 JS 的挑战页（UA: {BTS_USER_AGENT}）"
        )
    return parse_bug_page(markup, bug_id=bug_id)


def is_challenge_page(markup: str) -> bool:
    # 只扫描 <head> 之后的部分：bug 标题里出现 "anubis" 之类的字样不算，挑战页脚本才算
    lowered = markup.lower()
    head_end = lowered.find("</head>")
    body = lowered if head_end < 0 else lowered[head_end:]
    return any(marker in body for marker in _CHALLENGE_MARKERS)


def parse_bug_page(markup: str, bug_id: str) -> BugInfo:
    soup = BeautifulSoup(markup, "html.parser")

    title = _strip_title(_heading_text(soup)) or _strip_title_prefix(_title_tag_text(soup))

    package, severity, tags, status = _parse_buginfo(soup)

    return BugInfo(
        bug_id=bug_id,
        title=title or f"Bug #{bug_id}",
        package=package,
        severity=severity,
        tags=tags,
        status=status,
    )


def _heading_text(soup: BeautifulSoup) -> str:
    heading = soup.find("h1")
    if heading is None:
        return ""

    # 只取 <h1> 自身和它内部节点；bs4 会在下一个块级元素处自动闭合 <h1>，
    # 所以这里不会把后面的包信息一起吞进来
    return heading.get_text(" ", strip=True)


def _title_tag_text(soup: BeautifulSoup) -> str:
    tag = soup.find("title")
    return tag.get_text(" ", strip=True) if tag is not None else ""


def _strip_title(text: str) -> str:
    return _TITLE_ID.sub("", text).strip()


def _strip_title_prefix(text: str) -> str:
    # <title> 里只有日志前缀，没有编号
    return _TITLE_PREFIX.sub("", text).strip()


def _parse_buginfo(soup: BeautifulSoup) -> tuple[str, str, tuple[str, ...], str]:
    """取出包名、严重度、标签与状态，缺字段就留空。"""
    block = soup.find("div", class_="buginfo")

    severity = _labeled_text(block, "Severity") if block is not None else ""
    tags: tuple[str, ...] = ()
    status = _status_text(block) if block is not None else ""
    if block is not None:
        raw_tags = _labeled_text(block, "Tags")
        tags = tuple(t.strip() for t in raw_tags.split(",") if t.strip())

    return _package_name(soup), severity, tags, status


def _package_name(soup: BeautifulSoup) -> str:
    """包名在 ``pkginfo`` 里，``buginfo`` 里没有；``wnpp`` 这类伪包取 ``Affects:``。"""
    package = ""
    label = soup.find(string=re.compile(r"^\s*Package:"))
    if label is not None:
        link = label.find_next("a", class_="submitter")
        if link is not None:
            package = link.get_text(strip=True)

    affects = soup.find(string=re.compile(r"^\s*Affects:"))
    if affects is not None:
        link = affects.find_next("a")
        if link is not None:
            target = link.get_text(strip=True)
            package = f"{package} → {target}" if package else target

    return package


def _labeled_text(block: BeautifulSoup | Tag, label: str) -> str:
    pattern = re.compile(rf"^{label}:\s*", re.IGNORECASE)
    for node in block.find_all("p"):
        text = node.get_text(" ", strip=True)
        if pattern.match(text):
            return pattern.sub("", text).strip()
    return ""


def _status_text(block: BeautifulSoup | Tag) -> str:
    """折叠成一行状态：``已归档`` / ``Fixed in N`` / ``Open``。

    BTS 的 bugreport.cgi 只在 bug 关闭后才渲染 ``Done:``，所以没有 ``Done:`` 即视为未关闭。
    """
    text = block.get_text(" ", strip=True)

    parts: list[str] = []
    if re.search(r"Bug is archived", text, re.IGNORECASE):
        parts.append("已归档")

    done = re.search(r"Done:\s*(.+?)(?:\s*Bug is archived|\s*$)", text)
    if done:
        parts.append(f"Done: {done.group(1).strip()}")
    else:
        parts.append("Open")

    fixed = re.search(r"Fixed in version\s+(\S+)", text)
    if fixed:
        parts.append(f"Fixed in {fixed.group(1)}")

    return " · ".join(parts)


def format_bug(info: BugInfo) -> str:
    url = BUG_PAGE.format(bug_id=quote_id(info.bug_id))
    lines = [f"<b>#{html.escape(info.bug_id)} — {html.escape(info.title)}</b>"]

    facts: list[str] = []
    if info.package:
        facts.append(f"包：{html.escape(info.package)}")
    if info.severity:
        facts.append(f"严重度：{html.escape(info.severity)}")
    if info.status:
        facts.append(f"状态：{html.escape(info.status)}")
    if facts:
        lines.append(" · ".join(facts))

    if info.tags:
        lines.append(f"标签：{html.escape(', '.join(info.tags))}")

    lines.append(f'<a href="{html.escape(url, quote=True)}">{html.escape(url)}</a>')
    return "\n".join(lines)


def quote_id(bug_id: str) -> str:
    # bug id 已在 handler 里校验为纯数字，这里只做防御性转义
    return "".join(ch for ch in bug_id if ch.isdigit())
