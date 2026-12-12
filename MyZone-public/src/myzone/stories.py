# -*- coding: utf-8 -*-
"""多元宇宙 · 故事书：把一段事件文本提炼成核心逻辑，再让人物进入事件、把故事不断扩展。"""

from __future__ import annotations

import json
import os
import re
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path

from .characters import CharacterStore, validate_name
from .client import ClientCache
from .config import Settings, get_settings
from .configstore import ConfigStore
from .context import trim_history
from .errors import ConfigError, ConflictError, LLMError, MyZoneError, NotFoundError
from .models import ChatMessage, ChatTurnResponse, Story, StoryCore, StorySessionInfo
from .prompts import (
    build_story_extraction_prompt,
    build_story_opening_prompt,
    build_story_system_prompt,
)

from .textutil import first_json, safe_filename


def clean_story_name(name: str) -> str:
    """书名同时是文件名：洗成合法文件名、上限 64 字"""
    return safe_filename(name, 64)


class StoryStore:
    """故事书仓库：一本故事一个 JSON（stories 目录），字段用中文别名落盘。"""

    def __init__(self, settings: Settings | None = None):
        self.settings = settings or get_settings()

    @property
    def root(self) -> Path:
        return self.settings.stories_dir

    def path_for(self, name: str) -> Path:
        return self.root / f"{validate_name(name)}.json"

    def list_names(self) -> list[str]:
        if not self.root.is_dir():
            return []
        return sorted(p.stem for p in self.root.glob("*.json"))

    def get(self, name: str) -> Story:
        path = self.path_for(name)
        if not path.is_file():
            raise NotFoundError(f"故事书不存在: {name}")
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as e:
            raise ConfigError(f"故事书不是合法 JSON: {path.name} ({e})") from e
        data.setdefault("名称", name)
        try:
            return Story.model_validate(data)
        except ValueError as e:
            raise ConfigError(f"故事书字段不合法: {path.name} ({e})") from e

    def create(self, story: Story) -> Story:
        story.name = validate_name(clean_story_name(story.name) or "未命名故事")
        path = self.path_for(story.name)
        if path.exists():
            raise ConflictError(f"故事书已存在: {story.name}")
        self.root.mkdir(parents=True, exist_ok=True)
        self._write(path, story)
        return story

    def save(self, story: Story, rename_from: str | None = None) -> Story:
        """整本覆盖；rename_from 与书名不同时搬移文件（书名即文件名）"""
        story.name = validate_name(clean_story_name(story.name) or "未命名故事")
        old = self.path_for(rename_from) if rename_from else None
        if old is not None and not old.is_file():
            raise NotFoundError(f"故事书不存在: {rename_from}")
        new = self.path_for(story.name)
        if old is not None and old != new and new.exists():
            raise ConflictError(f"故事书已存在: {story.name}")
        self.root.mkdir(parents=True, exist_ok=True)
        self._write(new, story)
        if old is not None and old != new:
            os.remove(old)
        return story

    def delete(self, name: str) -> None:
        path = self.path_for(name)
        if not path.is_file():
            raise NotFoundError(f"故事书不存在: {name}")
        os.remove(path)

    @staticmethod
    def _write(path: Path, story: Story) -> None:
        path.write_text(
            json.dumps(story.model_dump(by_alias=True, mode="json"), ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

class StoryService:
    """
    故事书服务：
    - 导入事件文本 -> 模型提炼核心逻辑 -> 落盘成书（可管理：列表 / 查看 / 改名 / 删除）
    - 打开故事书 -> 选人物进入事件 -> 旁白 + 角色台词的多轮扩展（会话存内存）
    """

    def __init__(
        self,
        settings: Settings | None = None,
        client_factory=None,
        clients: ClientCache | None = None,
    ):
        self.settings = settings or get_settings()
        self.store = StoryStore(self.settings)
        self.characters = CharacterStore(self.settings)
        self.config_store = ConfigStore(self.settings)
        # clients 可由上层注入：所有玩法共用一个缓存，gguf 只加载一次
        self.clients = clients or ClientCache(self.config_store, client_factory)
        self._sessions: dict[str, StorySessionInfo] = {}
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
            self._sessions.clear()

    # ---------------- 书架管理 ----------------
    def list_stories(self) -> list[dict]:
        """书架摘要；坏文件跳过，不拖垮整个列表"""
        out = []
        for name in self.store.list_names():
            try:
                out.append(self.store.get(name).summary())
            except MyZoneError:
                continue
        return out

    def get_story(self, name: str) -> Story:
        return self.store.get(name)

    def create_story(self, text: str, name: str | None = None) -> Story:
        """导入事件文本：提炼核心逻辑，得到一本故事书"""
        text = (text or "").strip()
        if not text:
            raise ConfigError("事件文本不能为空")
        prompt = build_story_extraction_prompt(text, self.settings)
        raw = self._client().chat([{"role": "user", "content": prompt}])
        core, title = parse_story_extraction(raw, text)
        final_name = (
            clean_story_name(name or "")
            or clean_story_name(title)
            or clean_story_name(text[:16])
            or "未命名故事"
        )
        story = Story(name=final_name, source_text=text, core=core)
        return self.store.create(story)

    def update_story(self, name: str, story: Story) -> Story:
        story.updated_at = datetime.now(timezone.utc)
        return self.store.save(story, rename_from=name)

    def delete_story(self, name: str) -> None:
        self.store.delete(name)

    # ---------------- 故事书会话 ----------------
    def open_session(self, story_name: str, character: str) -> StorySessionInfo:
        """打开故事书：选定人物进入事件，由模型写出旁白 + 角色开场"""
        story = self.store.get(story_name)
        role = self.characters.get(character)
        messages = [
            ChatMessage(role="system", content=build_story_system_prompt(story, role, self.settings))
        ]
        opener = self._client().chat(
            [m.model_dump() for m in messages]
            + [{"role": "user", "content": build_story_opening_prompt(story, role, self.settings)}]
        )
        messages.append(ChatMessage(role="assistant", content=opener))

        session = StorySessionInfo(
            id=uuid.uuid4().hex[:12],
            story=story.name,
            character=role.name,
            messages=messages,
        )
        with self._lock:
            self._sessions[session.id] = session
        self._remember_cast(story, role.name)
        return session.model_copy(deep=True)

    def _remember_cast(self, story: Story, name: str) -> None:
        """登场人物随开书不断扩展；写盘失败不影响这次开书"""
        if name in story.cast:
            return
        story.cast.append(name)
        story.updated_at = datetime.now(timezone.utc)
        try:
            self.store.save(story)
        except MyZoneError:
            pass

    def list_sessions(self) -> list[StorySessionInfo]:
        with self._lock:
            items = sorted(self._sessions.values(), key=lambda s: s.created_at, reverse=True)
        return [s.model_copy(deep=True) for s in items]

    def get_session(self, session_id: str) -> StorySessionInfo:
        with self._lock:
            session = self._sessions.get(session_id)
        if session is None:
            raise NotFoundError(f"故事会话不存在: {session_id}")
        return session.model_copy(deep=True)

    def delete_session(self, session_id: str) -> None:
        with self._lock:
            if session_id not in self._sessions:
                raise NotFoundError(f"故事会话不存在: {session_id}")
            del self._sessions[session_id]

    def send(self, session_id: str, content: str) -> ChatTurnResponse:
        """主角给出语言和动作，模型以旁白 + 角色台词把故事往前推一段"""
        text = (content or "").strip()
        if not text:
            raise ValueError("消息内容不能为空")
        self.get_session(session_id)  # 先确认会话存在
        with self._lock:
            session = self._sessions[session_id]
            session.messages.append(ChatMessage(role="user", content=text))
        messages = [m.model_dump() for m in session.messages]
        messages[-1]["content"] = f"主角：{text}"
        try:
            reply = self._client().chat(trim_history(messages))
        except LLMError:
            with self._lock:
                session.messages.pop()
            raise
        with self._lock:
            session.messages.append(ChatMessage(role="assistant", content=reply))
            count = len(session.messages)
        return ChatTurnResponse(session_id=session_id, reply=reply, message_count=count)


_TEXT_KEYS = {
    "title": ("书名", "标题", "title"),
    "core_logic": ("核心逻辑", "core_logic"),
    "rules": ("事件规则", "规则", "rules"),
    "stages": ("可能阶段", "阶段", "stages"),
    "tone": ("叙事基调", "基调", "tone"),
}


def _parse_labelled_text(raw: str) -> dict:
    """模型不守 JSON 时兜底：解析"书名：… 核心逻辑：… 规则：…"这种分节文本"""
    data: dict = {}
    current = None
    for line in (raw or "").splitlines():
        text = line.strip()
        if not text:
            continue
        hit = None
        for key, names in _TEXT_KEYS.items():
            for name in names:
                m = re.match(rf"^[-*•\s]*(?:\d+[.、)])?\s*{re.escape(name)}[：:]\s*(.*)$", text)
                if m:
                    hit = (key, m.group(1).strip())
                    break
            if hit:
                break
        if hit:
            key, value = hit
            current = key
            if key in ("rules", "stages"):
                data.setdefault(key, [])
                if value:
                    data[key].extend(_split_items(value))
            else:
                data[key] = value
        elif current in ("rules", "stages"):
            data[current].extend(_split_items(text))
        elif current:
            data[current] = f"{data[current]} {text}".strip()
    return data


def _strip_bullet(text: str) -> str:
    text = re.sub(r"^[-*•]\s*", "", text.strip())
    text = re.sub(r"^\d+[.、)]\s*", "", text)
    return text.strip()

def parse_story_extraction(raw: str, fallback_text: str = "") -> tuple[StoryCore, str]:
    """解析模型返回的 JSON；解析失败时把回答/原文当核心逻辑，保证成书不失败"""
    data = first_json(raw)
    if not isinstance(data, dict):
        data = _parse_labelled_text(raw)
    if not isinstance(data, dict) or not data:
        return StoryCore(core_logic=_clip(raw or fallback_text)), ""
    logic = _first_str(data, "core_logic", "核心逻辑")
    rules = _str_list(data.get("rules") if "rules" in data else data.get("规则"))
    stages = _str_list(data.get("stages") if "stages" in data else data.get("阶段"))
    tone = _first_str(data, "tone", "基调")
    title = _first_str(data, "title", "书名", "名称")
    if not logic:
        logic = _clip(raw or fallback_text)
    return StoryCore(core_logic=logic, rules=rules, stages=stages, tone=tone), title


def _split_items(text: str) -> list[str]:
    """把"1. 甲；2. 乙；3. 丙"这种一行多条拆开"""
    parts = re.split(r"[；;]\s*(?=\d+[.、)])", text)
    return [part for part in (_strip_bullet(p) for p in parts) if part]

def _first_str(data: dict, *keys: str) -> str:
    for key in keys:
        value = data.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()[:800]
    return ""


def _str_list(value, limit: int = 6) -> list[str]:
    if isinstance(value, str):
        value = [value]
    if not isinstance(value, list):
        return []
    out: list[str] = []
    for item in value:
        text = str(item).strip()
        if text:
            out.append(text[:200])
        if len(out) >= limit:
            break
    return out


def _clip(text: str, limit: int = 600) -> str:
    text = (text or "").strip()
    return text[:limit] if text else "未提炼出核心逻辑"