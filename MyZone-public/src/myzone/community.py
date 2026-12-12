# -*- coding: utf-8 -*-
"""社区 · 新闻：角色库里的角色自己造新闻；点开看千字长文；点赞 / 不喜欢调这类话题的出现频率。"""

from __future__ import annotations

import json
import re
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path

from .characters import CharacterStore
from .client import ClientCache
from .config import Settings, get_settings
from .configstore import ConfigStore
from .errors import ConfigError, NotFoundError
from .models import NewsBoard, NewsItem, NewsIntensity
from .textutil import first_json
from .prompts import (
    INTENSITY_LABELS,
    build_community_detail_prompt,
    build_community_news_prompt,
)

MAX_NEWS = 3          # 版面固定三条
POOL_LIMIT = 8        # 角色太多时，只在提示词里放前 8 个，避免上下文白烧
SCORE_MIN, SCORE_MAX = -6, 6


def _now() -> datetime:
    return datetime.now(timezone.utc)


def clamp_score(value: int) -> int:
    return max(SCORE_MIN, min(SCORE_MAX, int(value)))


def topic_frequency(score: int) -> str:
    """把点赞 / 不喜欢的累积分数翻成人话：这类话题下次出现得更多还是更少。"""
    if score >= 3:
        return "频繁"
    if score >= 1:
        return "略多"
    if score == 0:
        return "正常"
    if score >= -2:
        return "降低"
    return "尽量避开"


class TasteStore:
    """话题偏好（落盘）：社区的记性，决定下一次刷新往哪边偏。"""

    def __init__(self, settings: Settings | None = None):
        self.settings = settings or get_settings()

    @property
    def path(self) -> Path:
        return self.settings.community_dir / "taste.json"

    def load(self) -> dict:
        blank = {"话题": {}, "更新时间": ""}
        if not self.path.is_file():
            return blank
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            return blank
        if not isinstance(data, dict):
            return blank
        if not isinstance(data.get("话题"), dict):
            data["话题"] = {}
        return data

    def save(self, data: dict) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        data["更新时间"] = _now().isoformat()
        self.path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")

    def bump(self, topic: str, reaction: str) -> dict:
        """点赞 +1 分，不喜欢 -2 分（不喜欢更伤，一次就明显降频）"""
        topic = (topic or "综合").strip() or "综合"
        data = self.load()
        entry = data["话题"].setdefault(topic, {"点赞": 0, "不喜欢": 0, "评分": 0})
        if reaction == "like":
            entry["点赞"] = int(entry.get("点赞", 0)) + 1
            entry["评分"] = clamp_score(int(entry.get("评分", 0)) + 1)
        else:
            entry["不喜欢"] = int(entry.get("不喜欢", 0)) + 1
            entry["评分"] = clamp_score(int(entry.get("评分", 0)) - 2)
        self.save(data)
        return data


class CommunityService:
    """
    社区新闻服务：
    - refresh：一次出三条（标题 + 导语 + 话题 + 角色），按劲爆等级与话题偏好生成
    - open_news：点开才写约 1000 字正文，写完缓存在这次版面里
    - feedback：点赞 / 不喜欢，改话题评分，影响下一次刷新的话题分布
    """

    def __init__(
        self,
        settings: Settings | None = None,
        client_factory=None,
        clients: ClientCache | None = None,
    ):
        self.settings = settings or get_settings()
        self.characters = CharacterStore(self.settings)
        self.config_store = ConfigStore(self.settings)
        # clients 可由上层注入：所有玩法共用一个缓存，gguf 只加载一次
        self.clients = clients or ClientCache(self.config_store, client_factory)
        self.taste = TasteStore(self.settings)
        self._board: NewsBoard | None = None
        self._lock = threading.RLock()

    @property
    def client_factory(self):
        """测试可直接替换：service.client_factory = lambda cfg: FakeClient()"""
        return self.clients.factory

    @client_factory.setter
    def client_factory(self, value):
        self.clients.factory = value

    def _client(self):
        return self.clients.get()

    def reset_client(self) -> None:
        self.clients.reset()

    def reset_memory(self) -> None:
        """切区域时调用：把上一区域的会话 / 草稿 / 版面全部丢掉，避免跨区域串味"""
        with self._lock:
            self._board = None

    # ---------------- 话题偏好 ----------------
    def list_taste(self) -> list[dict]:
        data = self.taste.load()
        rows = []
        for topic, entry in data["话题"].items():
            if not isinstance(entry, dict):
                continue
            score = int(entry.get("评分", 0))
            rows.append(
                {
                    "topic": topic,
                    "like": int(entry.get("点赞", 0)),
                    "dislike": int(entry.get("不喜欢", 0)),
                    "score": score,
                    "frequency": topic_frequency(score),
                }
            )
        rows.sort(key=lambda row: (-row["score"], row["topic"]))
        return rows

    def _preference_lines(self) -> list[str]:
        return [
            f"- {row['topic']}：{row['frequency']}（评分 {row['score']}，赞 {row['like']} / 踩 {row['dislike']}）"
            for row in self.list_taste()
        ]

    # ---------------- 新闻板 ----------------
    def get_board(self) -> NewsBoard | None:
        with self._lock:
            return self._board.model_copy(deep=True) if self._board else None

    def refresh(self, intensity: NewsIntensity = "normal") -> NewsBoard:
        names = self.characters.list_names()
        if not names:
            raise ConfigError("角色库是空的：先建至少一个角色，社区才有新闻可写")
        roles = [self.characters.get(name) for name in names[:POOL_LIMIT]]
        prompt = build_community_news_prompt(roles, intensity, self._preference_lines(), self.settings)
        raw = self._client().chat([{"role": "user", "content": prompt}])
        specs = parse_news_list(raw)

        valid = set(names)
        items: list[NewsItem] = []
        for spec in specs:
            if len(items) >= MAX_NEWS:
                break
            cast = [name for name in spec["cast"] if name in valid]
            if not cast:
                cast = _rotate_cast(names, len(items))
            items.append(
                NewsItem(
                    id=_new_id(),
                    title=spec["title"],
                    lede=spec["lede"],
                    topic=spec["topic"] or "综合",
                    cast=cast,
                    intensity=intensity,
                )
            )
        while len(items) < MAX_NEWS:  # 模型少给几条时用角色轮流补，保证版面永远三条
            items.append(_placeholder_item(names, intensity, len(items)))

        board = NewsBoard(intensity=intensity, items=items)
        with self._lock:
            self._board = board
            return board.model_copy(deep=True)

    def _find(self, news_id: str) -> NewsItem:
        with self._lock:
            board = self._board
            if board is None:
                raise NotFoundError("还没有刷新过新闻")
            for item in board.items:
                if item.id == news_id:
                    return item
        raise NotFoundError(f"新闻不存在: {news_id}")

    def open_news(self, news_id: str) -> NewsItem:
        """点开一条新闻：首次点开才让模型写正文，之后直接用缓存"""
        item = self._find(news_id)
        if not item.body:
            prompt = build_community_detail_prompt(item, self.settings)
            body = self._client().chat([{"role": "user", "content": prompt}])
            item.body = (body or "").strip() or "（模型这次没写出正文，再点一次或刷新新闻试试）"
        return item.model_copy(deep=True)

    def feedback(self, news_id: str, reaction: str) -> tuple[NewsItem, list[dict]]:
        """点赞 / 不喜欢：同一条只记一次，改话题评分（下一次刷新按它调频率）"""
        if reaction not in ("like", "dislike"):
            raise ConfigError("reaction 只能是 like 或 dislike")
        item = self._find(news_id)
        changed = item.reaction != reaction
        item.reaction = reaction
        if changed:
            self.taste.bump(item.topic, reaction)
        return item.model_copy(deep=True), self.list_taste()


def _new_id() -> str:
    return uuid.uuid4().hex[:10]


def _rotate_cast(names: list[str], index: int) -> list[str]:
    first = names[index % len(names)]
    if len(names) == 1:
        return [first]
    second = names[(index + 1) % len(names)]
    return [first, second]


def _placeholder_item(names: list[str], intensity: NewsIntensity, index: int) -> NewsItem:
    cast = _rotate_cast(names, index)
    lead = "、".join(cast)
    return NewsItem(
        id=_new_id(),
        title=f"{lead} 的一件小事在社区里传开了",
        lede=f"有人拍到 {lead} 在街上做了件说不清的小事，评论区已经吵成一片。",
        topic="日常轶事",
        cast=cast,
        intensity=intensity,
    )


# ---------------------------------------------------------------- 解析
_FIELD_ALIASES = {
    "title": ("标题", "title", "headline", "题目"),
    "lede": ("导语", "摘要", "简介", "summary", "lede"),
    "topic": ("话题", "分类", "tag", "topic"),
    "cast": ("角色", "主人公", "登场", "cast", "characters"),
}


def _first_json(raw: str):
    """从回答里取一份新闻列表：裸数组、对象里的 news / items、或单条新闻对象都能吃"""
    data = first_json(raw)
    if isinstance(data, list):
        return data
    if isinstance(data, dict):
        for key in ("news", "items", "新闻", "列表", "data"):
            if isinstance(data.get(key), list):
                return data[key]
        if "标题" in data or "title" in data:
            return [data]
    return None


def _as_text(value) -> str:
    if isinstance(value, str):
        return value.strip()
    if isinstance(value, (int, float)):
        return str(value)
    return ""


def _as_cast(value) -> list[str]:
    if isinstance(value, str):
        parts = re.split(r"[、，,/／|]+", value)
    elif isinstance(value, list):
        parts = [str(v) for v in value]
    else:
        parts = []
    out = []
    for part in parts:
        name = _strip_markers(part)
        if name and name not in out:
            out.append(name)
    return out[:3]


def _spec_from_dict(raw: dict) -> dict | None:
    if not isinstance(raw, dict):
        return None
    flat = {str(k): v for k, v in raw.items()}
    title = ""
    for key in _FIELD_ALIASES["title"]:
        title = _as_text(flat.get(key))
        if title:
            break
    if not title:
        return None
    spec = {"title": title[:80]}
    for key in ("lede", "topic"):
        value = ""
        for alias in _FIELD_ALIASES[key]:
            value = _as_text(flat.get(alias))
            if value:
                break
        spec[key] = value[:240]
    cast: list[str] = []
    for alias in _FIELD_ALIASES["cast"]:
        if alias in flat:
            cast = _as_cast(flat[alias])
            break
    spec["cast"] = cast
    return spec


def _strip_markers(text: str) -> str:
    text = re.sub(r"\*\*(.*?)\*\*", r"\1", (text or "").strip())
    text = re.sub(r"^[-*•]+\s*", "", text)
    text = re.sub(r"^\d+[.、)]\s*", "", text)
    return text.strip()


def _match_field(text: str):
    for key, aliases in _FIELD_ALIASES.items():
        for alias in aliases:
            m = re.match(rf"^{re.escape(alias)}\s*[：:]\s*(.*)$", text)
            if m:
                return key, m.group(1).strip()
    return None


def _parse_text_news(raw: str) -> list[dict]:
    """模型不守 JSON 时兜底：按「标题：/导语：/话题：/角色：」分块解析"""
    out: list[dict] = []
    current: dict | None = None
    for line in (raw or "").splitlines():
        text = _strip_markers(line)
        if not text:
            continue
        hit = _match_field(text)
        if hit:
            key, value = hit
            if key == "title":
                if current and current.get("title"):
                    out.append(current)
                current = {"title": value[:80], "lede": "", "topic": "", "cast": []}
            elif current is None:
                continue
            elif key == "cast":
                current["cast"] = _as_cast(value)
            else:
                current[key] = (current.get(key, "") + " " + value).strip()[:240]
            continue
        if current and not current.get("lede"):
            current["lede"] = text[:240]
    if current and current.get("title"):
        out.append(current)
    return [spec for spec in (_spec_from_dict(spec) for spec in out) if spec]


def parse_news_list(raw: str) -> list[dict]:
    """把模型回答解析成新闻规格列表；JSON 与分节文本都吃"""
    data = _first_json(raw)
    if isinstance(data, list):
        specs = [spec for spec in (_spec_from_dict(item) for item in data) if spec]
        if specs:
            return specs
    return _parse_text_news(raw)


__all__ = [
    "CommunityService",
    "TasteStore",
    "parse_news_list",
    "topic_frequency",
    "clamp_score",
    "INTENSITY_LABELS",
]
