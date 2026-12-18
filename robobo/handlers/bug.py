"""``/bug`` —— 查询 Debian Bug Tracking System。"""

from __future__ import annotations

import logging
import re

from telegram import Update
from telegram.ext import ContextTypes

from ..deps import http_client
from ..http import FetchError, NotFound
from ..services.bts import fetch_bug, format_bug
from .common import reply_html

log = logging.getLogger(__name__)

BUG_RE = re.compile(r"^\d{1,9}$")

USAGE = "用法：<code>/bug 编号</code>"

RATE_LIMITED = (
    "bugs.debian.org 正在限流（HTTP 429），可能是本机出口 IP 被它的反爬规则盯上了。\n"
    "通常过一阵会自己恢复；一直这样的话需要换个出口或走代理。"
)

BLOCKED = "bugs.debian.org 返回了反爬拦截页，稍后再试～"

UNAVAILABLE = "bugs.debian.org 暂时连不上，稍后再试～"


async def bug_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    message = update.effective_message

    args = context.args or []
    if not args:
        await reply_html(message, USAGE)
        return

    raw = args[0].strip()
    if not BUG_RE.fullmatch(raw):
        await reply_html(message, "不要用奇怪的东西调戏我啊喂～")
        return

    try:
        info = await fetch_bug(http_client(context), raw)
    except NotFound:
        await reply_html(message, "好像木有这个 bug")
        return
    except FetchError as exc:
        log.warning("BTS lookup failed for #%s: %s | %s", raw, exc, exc.diagnostic())
        await reply_html(message, friendly_reason(exc))
        return

    await reply_html(message, format_bug(info))


def friendly_reason(exc: FetchError) -> str:
    """把异常翻译成用户能看懂、且能据此判断的一句话。"""
    if exc.status_code == 429:
        return RATE_LIMITED
    if "挑战页" in str(exc):
        return BLOCKED
    return UNAVAILABLE
