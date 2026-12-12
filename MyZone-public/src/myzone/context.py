# -*- coding: utf-8 -*-
"""
发给模型的历史裁剪。

会话在内存里保留全量（面板能翻完整记录），但每次请求只把最近若干字的历史带给模型：
- num_ctx 默认 4096，长会话硬塞全量历史，早期内容会被后端静默丢掉，人设开始漂；
- 上下文越长，本地模型越慢，还容易在中间走神。

规则：system 全部保留，其余从最新往回塞，塞不下就截断，并在截断处留一句提示。
预算可用 MYZONE_HISTORY_CHARS 调整（单位：字符，不含 system 提示词）。
"""

from __future__ import annotations

import os

from .models import ChatMessage

DEFAULT_HISTORY_CHARS = 4000
MIN_KEEP = 2  # 至少带上最近一问一答，否则模型会完全不知道刚才在聊什么
TRIM_NOTE = "（前面的对话过长，已省略；以下是同一场对话的后续。）"


def history_budget() -> int:
    raw = os.environ.get("MYZONE_HISTORY_CHARS")
    if raw:
        try:
            return max(200, int(raw))
        except ValueError:
            pass
    return DEFAULT_HISTORY_CHARS


def _role(item) -> str:
    return item["role"] if isinstance(item, dict) else item.role


def _content(item) -> str:
    return item["content"] if isinstance(item, dict) else item.content


def _note_like(item) -> object:
    """按输入的类型（dict / ChatMessage）造一条提示消息"""
    if isinstance(item, dict):
        return {"role": "system", "content": TRIM_NOTE}
    return ChatMessage(role="system", content=TRIM_NOTE)


def trim_history(messages, budget: int | None = None) -> list:
    """
    裁剪历史：system 全留 + 最近若干条。没超预算时原样返回（不做无谓改动）。
    messages 可以是 ChatMessage 列表，也可以是 dict 列表（导演模式传的就是 dict）。
    """
    items = list(messages)
    if not items:
        return items
    budget = budget if budget is not None else history_budget()

    systems = [m for m in items if _role(m) == "system"]
    rest = [m for m in items if _role(m) != "system"]
    if sum(len(_content(m)) for m in rest) <= budget:
        return items

    kept: list = []
    used = 0
    for item in reversed(rest):
        size = len(_content(item))
        # 已经够 MIN_KEEP 条、再加这条又超预算，就从这里截断
        if kept and used + size > budget and len(kept) >= MIN_KEEP:
            break
        kept.append(item)
        used += size

    kept.reverse()
    return systems + [_note_like(kept[0] if kept else items[0])] + kept
