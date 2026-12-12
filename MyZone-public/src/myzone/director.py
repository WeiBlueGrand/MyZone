# -*- coding: utf-8 -*-
"""多元宇宙 · 导演模式：玩家自建世界观，挑 1-3 个角色当主人公，随时导戏或亲自参演。"""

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
from .models import (
    Character,
    ChatMessage,
    DirectorSessionInfo,
    DirectorTurnResponse,
    Worldview,
)
from .prompts import (
    build_director_action_prompt,
    build_director_free_prompt,
    build_director_opening_prompt,
    build_director_system_prompt,
)

from .textutil import safe_filename

MAX_CAST = 3


def clean_worldview_name(name: str) -> str:
    """世界观名同时是文件名：洗成合法文件名、上限 64 字"""
    return safe_filename(name, 64)


def _now() -> datetime:
    return datetime.now(timezone.utc)


class WorldviewStore:
    """世界观仓库：一个世界观一个 JSON（worldviews 目录），字段用中文别名落盘。"""

    def __init__(self, settings: Settings | None = None):
        self.settings = settings or get_settings()

    @property
    def root(self) -> Path:
        return self.settings.worldviews_dir

    def path_for(self, name: str) -> Path:
        return self.root / f"{validate_name(name)}.json"

    def list_names(self) -> list[str]:
        if not self.root.is_dir():
            return []
        return sorted(p.stem for p in self.root.glob("*.json"))

    def get(self, name: str) -> Worldview:
        path = self.path_for(name)
        if not path.is_file():
            raise NotFoundError(f"世界观不存在: {name}")
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as e:
            raise ConfigError(f"世界观不是合法 JSON: {path.name} ({e})") from e
        data.setdefault("名称", name)
        try:
            return Worldview.model_validate(data)
        except ValueError as e:
            raise ConfigError(f"世界观字段不合法: {path.name} ({e})") from e

    def create(self, worldview: Worldview) -> Worldview:
        worldview.name = validate_name(clean_worldview_name(worldview.name) or "未命名世界观")
        path = self.path_for(worldview.name)
        if path.exists():
            raise ConflictError(f"世界观已存在: {worldview.name}")
        self.root.mkdir(parents=True, exist_ok=True)
        self._write(path, worldview)
        return worldview

    def save(self, worldview: Worldview, rename_from: str | None = None) -> Worldview:
        """整份覆盖；改名时文件跟着搬移"""
        worldview.name = validate_name(clean_worldview_name(worldview.name) or "未命名世界观")
        old = self.path_for(rename_from) if rename_from else None
        if old is not None and not old.is_file():
            raise NotFoundError(f"世界观不存在: {rename_from}")
        new = self.path_for(worldview.name)
        if old is not None and old != new and new.exists():
            raise ConflictError(f"世界观已存在: {worldview.name}")
        self.root.mkdir(parents=True, exist_ok=True)
        self._write(new, worldview)
        if old is not None and old != new:
            os.remove(old)
        return worldview

    def delete(self, name: str) -> None:
        path = self.path_for(name)
        if not path.is_file():
            raise NotFoundError(f"世界观不存在: {name}")
        os.remove(path)

    @staticmethod
    def _write(path: Path, worldview: Worldview) -> None:
        path.write_text(
            json.dumps(worldview.to_disk(), ensure_ascii=False, indent=2),
            encoding="utf-8",
        )


class DirectorService:
    """
    导演模式服务：
    - 世界观：玩家自建，可列表 / 查看 / 改名 / 删除
    - 开场：世界观 + 1-3 个主人公 -> 模型写出第一幕（旁白 + 角色登场）
    - 玩家操作：参演时写主角台词，不参演时是导演指令（宣读背景 / 指定动作）
    - action：只让某一个角色自行行动一次
    - free：所有主人公依次自行发挥，一轮一次，随时可 cut
    """

    def __init__(
        self,
        settings: Settings | None = None,
        client_factory=None,
        clients: ClientCache | None = None,
    ):
        self.settings = settings or get_settings()
        self.store = WorldviewStore(self.settings)
        self.characters = CharacterStore(self.settings)
        self.config_store = ConfigStore(self.settings)
        # clients 可由上层注入：所有玩法共用一个缓存，gguf 只加载一次
        self.clients = clients or ClientCache(self.config_store, client_factory)
        self._sessions: dict[str, DirectorSessionInfo] = {}
        self._lock = threading.RLock()

    # ---------------- 客户端缓存 ----------------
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

    # ---------------- 世界观管理 ----------------
    def list_worldviews(self) -> list[dict]:
        """书架摘要；坏文件跳过，不拖垮整个列表"""
        out = []
        for name in self.store.list_names():
            try:
                out.append(self.store.get(name).summary())
            except MyZoneError:
                continue
        return out

    def get_worldview(self, name: str) -> Worldview:
        return self.store.get(name)

    def create_worldview(self, setting: str, name: str | None = None, tone: str = "") -> Worldview:
        text = (setting or "").strip()
        if not text:
            raise ConfigError("世界观设定不能为空")
        final_name = (
            clean_worldview_name(name or "")
            or clean_worldview_name(text[:16])
            or "未命名世界观"
        )
        worldview = Worldview(name=final_name, setting=text, tone=(tone or "").strip())
        return self.store.create(worldview)

    def update_worldview(self, name: str, worldview: Worldview) -> Worldview:
        worldview.updated_at = _now()
        return self.store.save(worldview, rename_from=name)

    def delete_worldview(self, name: str) -> None:
        self.store.delete(name)

    # ---------------- 演出会话 ----------------
    def _resolve_cast(self, cast) -> list[Character]:
        """1-3 个主人公，顺序即出场顺序，重复的去掉"""
        items = [cast] if isinstance(cast, str) else list(cast or [])
        names: list[str] = []
        for item in items:
            name = (item or "").strip()
            if name and name not in names:
                names.append(name)
        if not names:
            raise ConfigError("至少要选一个角色当主人公")
        if len(names) > MAX_CAST:
            raise ConfigError(f"主人公最多 {MAX_CAST} 个，现在选了 {len(names)} 个")
        roles = [self.characters.get(name) for name in names]
        return roles

    def open_session(
        self, worldview_name: str, cast, participant: bool = False
    ) -> DirectorSessionInfo:
        """开幕：选定世界观与主人公，模型写出第一幕"""
        worldview = self.store.get(worldview_name)
        roles = self._resolve_cast(cast)
        messages = [
            ChatMessage(
                role="system",
                content=build_director_system_prompt(
                    worldview, roles, bool(participant), self.settings
                ),
            )
        ]
        opener = self._client().chat(
            [m.model_dump() for m in messages]
            + [
                {
                    "role": "user",
                    "content": build_director_opening_prompt(
                        worldview, [role.name for role in roles], self.settings
                    ),
                }
            ]
        )
        messages.append(ChatMessage(role="assistant", content=opener))

        session = DirectorSessionInfo(
            id=uuid.uuid4().hex[:12],
            worldview=worldview.name,
            cast=[role.name for role in roles],
            participant=bool(participant),
            messages=messages,
        )
        with self._lock:
            self._sessions[session.id] = session
        return session.model_copy(deep=True)

    def list_sessions(self) -> list[DirectorSessionInfo]:
        with self._lock:
            items = sorted(self._sessions.values(), key=lambda s: s.created_at, reverse=True)
        return [s.model_copy(deep=True) for s in items]

    def get_session(self, session_id: str) -> DirectorSessionInfo:
        with self._lock:
            session = self._sessions.get(session_id)
        if session is None:
            raise NotFoundError(f"导演会话不存在: {session_id}")
        return session.model_copy(deep=True)

    def delete_session(self, session_id: str) -> None:
        with self._lock:
            if session_id not in self._sessions:
                raise NotFoundError(f"导演会话不存在: {session_id}")
            del self._sessions[session_id]

    # ---------------- 内部：一轮模型调用 ----------------
    def _chat(self, session_id: str, display: str, send: str, normalize=None) -> tuple[str, int]:
        """追加一条玩家/导演消息 -> 调模型 -> 追加回复；失败回滚这条用户消息"""
        self.get_session(session_id)
        with self._lock:
            session = self._sessions[session_id]
            session.messages.append(ChatMessage(role="user", content=display))
        payload = [m.model_dump() for m in session.messages]
        payload[-1]["content"] = send
        try:
            reply = self._client().chat(trim_history(payload))
        except LLMError:
            with self._lock:
                current = self._sessions.get(session_id)
                if current is not None and current.messages[-1].content == display:
                    current.messages.pop()
            raise
        if normalize is not None:
            reply = normalize(reply)
        with self._lock:
            current = self._sessions.get(session_id)
            if current is None:
                raise NotFoundError(f"导演会话不存在: {session_id}")
            current.messages.append(ChatMessage(role="assistant", content=reply))
            count = len(current.messages)
        return reply, count

    def _update(self, session_id: str, **fields) -> None:
        with self._lock:
            session = self._sessions.get(session_id)
            if session is None:
                raise NotFoundError(f"导演会话不存在: {session_id}")
            for key, value in fields.items():
                setattr(session, key, value)

    def _turn(self, session_id: str, reply: str, count: int) -> DirectorTurnResponse:
        session = self.get_session(session_id)
        return DirectorTurnResponse(
            session_id=session_id,
            reply=reply,
            mode=session.mode,
            free_round=session.free_round,
            message_count=count,
        )

    # ---------------- 玩家操作 / 角色行动 / 自由演绎 ----------------
    def player(self, session_id: str, content: str) -> DirectorTurnResponse:
        """
        玩家操作：参演时写「主角」的台词与动作；不参演时是导演指令。
        自己带「导演：/旁白：」前缀的输入一律按导演指令处理。
        """
        text = (content or "").strip()
        if not text:
            raise ValueError("内容不能为空")
        session = self.get_session(session_id)
        if session.mode == "free":
            self._update(session_id, mode="idle")

        label, send, display = _label_player_input(text, session.participant)
        reply, count = self._chat(session_id, display, send)
        return self._turn(session_id, reply, count)

    def action(self, session_id: str, character: str) -> DirectorTurnResponse:
        """action：让某一个在场的主人公自行行动一次"""
        name = (character or "").strip()
        if not name:
            raise ValueError("先选一个角色")
        session = self.get_session(session_id)
        if name not in session.cast:
            raise ConfigError(f"「{name}」不在本场主人公里")
        if session.mode == "free":
            self._update(session_id, mode="idle")
        prompt = build_director_action_prompt(name, self.settings)
        reply, count = self._chat(
            session_id,
            f"（导演指令）让「{name}」自行行动一次",
            prompt,
            normalize=lambda text: _ensure_character_line(text, name),
        )
        return self._turn(session_id, reply, count)

    def free_step(self, session_id: str) -> DirectorTurnResponse:
        """free：所有主人公按顺序自行发挥一轮；调用方按需循环，随时 cut"""
        session = self.get_session(session_id)
        round_no = session.free_round + 1
        prompt = build_director_free_prompt(session.cast, round_no, self.settings)
        reply, count = self._chat(
            session_id, f"（导演指令）自由演绎 第{round_no}轮", prompt
        )
        self._update(session_id, mode="free", free_round=round_no)
        return self._turn(session_id, reply, count)

    def cut(self, session_id: str) -> DirectorSessionInfo:
        """cut：跳出自由演绎，收回到导演/演员操作"""
        self.get_session(session_id)
        self._update(session_id, mode="idle")
        return self.get_session(session_id)


_DIRECTOR_PREFIXES = ("导演：", "导演:", "旁白：", "旁白:")


def _label_player_input(text: str, participant: bool) -> tuple[str, str, str]:
    """返回（台前标签, 送给模型的文本, 存进会话的文本）"""
    for prefix in _DIRECTOR_PREFIXES:
        if text.startswith(prefix):
            return "导演", text, text
    if participant:
        return "主角", f"主角：{text}", f"主角：{text}"
    return "导演", f"导演：{text}", f"导演：{text}"


def _ensure_character_line(reply: str, name: str) -> str:
    """模型漏了「角色名：」前缀时补上，保证 action 输出能对上人"""
    text = (reply or "").strip()
    if not text:
        return f"{name}：（沉默了一下）"
    for line in text.splitlines():
        stripped = line.strip()
        if stripped.startswith(f"{name}：") or stripped.startswith(f"{name}:"):
            return text
    return f"{name}：{text}"
