# -*- coding: utf-8 -*-
"""会话服务：把"角色卡 + 提示词 + 模型客户端"组装成多轮对话，进程内保存会话。"""

from __future__ import annotations

import threading
import uuid
from typing import Iterable

from .characters import CharacterStore
from .client import ClientCache
from .config import Settings, get_settings
from .configstore import ConfigStore
from .context import trim_history
from .errors import LLMError, NotFoundError
from .models import ChatMessage, ChatSessionInfo, ChatTurnResponse
from .prompts import build_invitation_prompt, build_system_prompt

ENV_TEXT = "场景：一间公寓。主角是公寓的管理者，住在这里的角色会与主角互动。"


class ChatService:
    """
    会话存在进程内存里（重启即清空），适合单机 / 单人使用；
    需要持久化时再给 sessions 加一层存储即可，接口不用变。
    """

    def __init__(
        self,
        settings: Settings | None = None,
        client_factory=None,
        clients: ClientCache | None = None,
    ):
        self.settings = settings or get_settings()
        self.config_store = ConfigStore(self.settings)
        self.characters = CharacterStore(self.settings)
        # clients 可由上层注入：所有玩法共用一个缓存，gguf 只加载一次
        self.clients = clients or ClientCache(self.config_store, client_factory)
        self._sessions: dict[str, ChatSessionInfo] = {}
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
        """同一份激活配置复用同一个客户端（GGUF 权重不会每轮重新加载）"""
        return self.clients.get()

    def reset_client(self) -> None:
        self.clients.reset()

    def reset_memory(self) -> None:
        """切区域时调用：把上一区域的会话 / 草稿 / 版面全部丢掉，避免跨区域串味"""
        with self._lock:
            self._sessions.clear()

    # ---------------- 会话管理 ----------------
    def create_session(self, character: str, mode: str = "visit") -> ChatSessionInfo:
        if mode not in ("visit", "invite"):
            raise ValueError("mode 只能是 visit 或 invite")
        role = self.characters.get(character)
        messages = [ChatMessage(role="system", content=build_system_prompt(role, ENV_TEXT, self.settings))]

        if mode == "invite":
            opener = self._client().chat(
                [m.model_dump() for m in messages]
                + [{"role": "user", "content": build_invitation_prompt(role, self.settings)}]
            )
            messages.append(ChatMessage(role="assistant", content=opener))

        session = ChatSessionInfo(
            id=uuid.uuid4().hex[:12], character=role.name, mode=mode, messages=messages
        )
        with self._lock:
            self._sessions[session.id] = session
        return self.get_session(session.id)

    def list_sessions(self) -> list[ChatSessionInfo]:
        with self._lock:
            items = sorted(self._sessions.values(), key=lambda s: s.created_at, reverse=True)
        return [s.model_copy(deep=True) for s in items]

    def get_session(self, session_id: str) -> ChatSessionInfo:
        with self._lock:
            session = self._sessions.get(session_id)
        if session is None:
            raise NotFoundError(f"会话不存在: {session_id}")
        return session.model_copy(deep=True)

    def delete_session(self, session_id: str) -> None:
        with self._lock:
            if session_id not in self._sessions:
                raise NotFoundError(f"会话不存在: {session_id}")
            del self._sessions[session_id]

    # ---------------- 对话 ----------------
    def send(self, session_id: str, content: str) -> ChatTurnResponse:
        text = (content or "").strip()
        if not text:
            raise ValueError("消息内容不能为空")
        self.get_session(session_id)  # 先确认会话存在
        with self._lock:
            session = self._sessions[session_id]
            session.messages.append(ChatMessage(role="user", content=text))
        try:
            reply = self._client().chat(trim_history(session.messages))
        except LLMError:
            with self._lock:  # 调用失败回滚这条用户消息
                session.messages.pop()
            raise
        with self._lock:
            session.messages.append(ChatMessage(role="assistant", content=reply))
            count = len(session.messages)
        return ChatTurnResponse(session_id=session_id, reply=reply, message_count=count)

    def complete(self, messages: Iterable[ChatMessage]) -> str:
        """无状态补全：直接透传消息列表，不建会话"""
        return self._client().chat(list(messages))