# -*- coding: utf-8 -*-
"""
区域内的搜索：只搜当前区域的角色 / 故事 / 世界观 / 稿件，不跨区域。

返回按类型分组的结果，每条带一段命中上下文，面板点一下就能跳过去。
"""

from __future__ import annotations

from .characters import CharacterStore
from .config import Settings, get_settings
from .errors import ConfigError
from .manuscript import ManuscriptStore
from .stories import StoryStore
from .director import WorldviewStore


def _snippet(text: str, needle: str, width: int = 60) -> str:
    """在长文本里截取命中位置附近的一段，让人一眼知道为什么被搜出来"""
    body = " ".join((text or "").split())
    if not body:
        return ""
    pos = body.lower().find(needle.lower())
    if pos < 0:
        return body[:width]
    start = max(0, pos - width // 3)
    piece = body[start : start + width]
    return ("…" if start else "") + piece + ("…" if start + width < len(body) else "")


def search(settings: Settings | None = None, query: str = "", limit: int = 8) -> dict:
    s = settings or get_settings()
    q = (query or "").strip()
    if not q:
        return {"query": "", "total": 0, "groups": []}
    needle = q.lower()

    def hit(*texts: str) -> bool:
        return any(needle in (t or "").lower() for t in texts)

    groups: list[dict] = []

    # 角色：名字 / 口头禅 / 语言风格 / 事件名与描述
    chars = []
    store = CharacterStore(s)
    for name in store.list_names():
        try:
            role = store.get(name)
        except ConfigError:
            continue
        events_text = "；".join(f"{e.name}：{e.description}" for e in role.events)
        if hit(role.name, role.catchphrase, role.style, events_text):
            detail = "｜".join(x for x in (role.catchphrase, role.style) if x) or events_text
            chars.append({"kind": "character", "name": role.name, "title": role.name,
                          "snippet": _snippet(detail or "角色卡", q)})
    if chars:
        groups.append({"kind": "character", "label": "角色", "items": chars[:limit]})

    # 故事书：书名 / 核心逻辑 / 规则 / 阶段
    stories = []
    for name in StoryStore(s).list_names():
        try:
            book = StoryStore(s).get(name)
        except ConfigError:
            continue
        if hit(book.name, book.core.core_logic, " ".join(book.core.rules), " ".join(book.core.stages)):
            stories.append({"kind": "story", "name": book.name, "title": book.name,
                            "snippet": _snippet(book.core.core_logic, q)})
    if stories:
        groups.append({"kind": "story", "label": "故事书", "items": stories[:limit]})

    # 世界观：名字 / 设定
    worlds = []
    for name in WorldviewStore(s).list_names():
        try:
            world = WorldviewStore(s).get(name)
        except ConfigError:
            continue
        if hit(world.name, world.setting, world.tone):
            worlds.append({"kind": "worldview", "name": world.name, "title": world.name,
                           "snippet": _snippet(world.setting, q)})
    if worlds:
        groups.append({"kind": "worldview", "label": "世界观", "items": worlds[:limit]})

    # 已保存稿件：标题 / 正文
    scripts = []
    mstore = ManuscriptStore(s)
    for name in mstore.list_names():
        try:
            paper = mstore.get(name)
        except ConfigError:
            continue
        if hit(paper.name, paper.body, " ".join(paper.characters)):
            scripts.append({"kind": "manuscript", "name": paper.name, "title": paper.name,
                            "snippet": _snippet(paper.body, q)})
    if scripts:
        groups.append({"kind": "manuscript", "label": "稿件", "items": scripts[:limit]})

    total = sum(len(g["items"]) for g in groups)
    return {"query": q, "total": total, "groups": groups}
