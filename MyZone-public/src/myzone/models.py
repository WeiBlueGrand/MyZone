# -*- coding: utf-8 -*-
"""Pydantic 模型：对外接口的数据契约，也是配置文件 / 角色文件的校验层。"""

from __future__ import annotations

import os
from datetime import datetime, timezone
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from .config import DEFAULT_N_CTX, DEFAULT_OLLAMA_URL

LLMType = Literal["api", "ollama", "gguf"]
ChatRole = Literal["system", "user", "assistant"]
ChatMode = Literal["visit", "invite"]


class LLMConfig(BaseModel):
    """
    一份 LLM 连接配置。字段随 type 变化，必填规则集中由 _validate_by_type 校验，
    这样"配置是否可用"的判断在 CLI 和 HTTP 两处只有一套实现。
    """

    type: LLMType
    model: str | None = None
    api_url: str | None = None
    api_key: str | None = None
    base_url: str | None = None
    gguf_path: str | None = None
    n_ctx: int = Field(default=DEFAULT_N_CTX, ge=128, le=131072)

    @model_validator(mode="after")
    def _validate_by_type(self) -> "LLMConfig":
        if self.type == "api":
            if not self.api_url:
                raise ValueError("api 类型必须提供 api_url")
            if not self.model:
                raise ValueError("api 类型必须提供 model")
        elif self.type == "ollama":
            if not self.model:
                raise ValueError("ollama 类型必须提供 model")
            if not self.base_url:
                self.base_url = DEFAULT_OLLAMA_URL
        elif self.type == "gguf":
            if not self.gguf_path:
                raise ValueError("gguf 类型必须提供 gguf_path")
            if not os.path.isfile(self.gguf_path):
                raise ValueError(f"GGUF 文件不存在: {self.gguf_path}")
        return self

    def public_dict(self) -> dict:
        """对外展示用：api_key 只保留首尾，避免接口泄露完整密钥"""
        data = self.model_dump()
        key = data.get("api_key")
        if key:
            data["api_key"] = (key[:6] + "..." + key[-4:]) if len(key) > 12 else "***"
        return data


class Event(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    name: str = Field(alias="名称", min_length=1)
    description: str = Field(default="", alias="描述")


class Character(BaseModel):
    """角色卡：磁盘上的 JSON 用中文字段名，Python 内部用英文字段名"""

    model_config = ConfigDict(populate_by_name=True)

    name: str = Field(min_length=1, max_length=64)
    catchphrase: str = Field(default="", alias="口头禅")
    style: str = Field(default="", alias="语言风格")
    events: list[Event] = Field(default_factory=list, alias="事件")
    # 内置角色（例如世界管理员）：不能删，也不能通过覆盖把标记去掉
    builtin: bool = Field(default=False, alias="内置")

    def to_disk(self) -> dict:
        data = self.model_dump(by_alias=True)
        if not data.get("内置"):
            data.pop("内置", None)   # 普通角色卡不写这个字段，保持文件干净
        return data


class ChatMessage(BaseModel):
    role: ChatRole
    content: str


class ChatCreateRequest(BaseModel):
    character: str = Field(min_length=1)
    mode: ChatMode = "visit"


class ChatSessionInfo(BaseModel):
    id: str
    character: str
    mode: ChatMode
    messages: list[ChatMessage] = Field(default_factory=list)
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class ChatTurnRequest(BaseModel):
    content: str = Field(min_length=1)


class ChatTurnResponse(BaseModel):
    session_id: str
    reply: str
    message_count: int


class CompletionRequest(BaseModel):
    messages: list[ChatMessage] = Field(min_length=1)


# ---------------------------------------------------------------- 多元宇宙 · 故事书
class StoryCore(BaseModel):
    """事件被提炼后的核心逻辑：故事的骨架，后续所有交互都围绕它展开。"""

    model_config = ConfigDict(populate_by_name=True)

    core_logic: str = Field(alias="核心逻辑", min_length=1)
    rules: list[str] = Field(default_factory=list, alias="规则")
    stages: list[str] = Field(default_factory=list, alias="阶段")
    tone: str = Field(default="", alias="基调")

    def to_disk(self) -> dict:
        return self.model_dump(by_alias=True)


def _now() -> datetime:
    return datetime.now(timezone.utc)


class Story(BaseModel):
    """一本故事书 = 事件原文 + 提炼出的核心逻辑 + 已登场人物，可随对话不断扩展。"""

    model_config = ConfigDict(populate_by_name=True)

    name: str = Field(min_length=1, max_length=64, alias="名称")
    source_text: str = Field(default="", alias="原文")
    core: StoryCore = Field(alias="核心")
    cast: list[str] = Field(default_factory=list, alias="登场人物")
    created_at: datetime = Field(default_factory=_now, alias="创建时间")
    updated_at: datetime = Field(default_factory=_now, alias="更新时间")

    def to_disk(self) -> dict:
        return self.model_dump(by_alias=True)

    def summary(self) -> dict:
        return {
            "name": self.name,
            "core_logic": self.core.core_logic,
            "rules_count": len(self.core.rules),
            "stages_count": len(self.core.stages),
            "tone": self.core.tone,
            "cast": list(self.cast),
            "source_length": len(self.source_text),
            "updated_at": self.updated_at.isoformat(),
        }


class StoryCreateRequest(BaseModel):
    name: str | None = Field(default=None, max_length=64)
    text: str = Field(min_length=1, max_length=20000)


class StorySessionCreateRequest(BaseModel):
    story: str = Field(min_length=1)
    character: str = Field(min_length=1)


class StorySessionInfo(BaseModel):
    id: str
    story: str
    character: str
    messages: list[ChatMessage] = Field(default_factory=list)
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))

# ---------------------------------------------------------------- 多元宇宙 · 导演
DirectorMode = Literal["idle", "free"]


class Worldview(BaseModel):
    """世界观：玩家自己写的一段世界设定，是导演模式的舞台底本，可随时改。"""

    model_config = ConfigDict(populate_by_name=True)

    name: str = Field(min_length=1, max_length=64, alias="名称")
    setting: str = Field(min_length=1, max_length=20000, alias="设定")
    tone: str = Field(default="", alias="基调")
    created_at: datetime = Field(default_factory=_now, alias="创建时间")
    updated_at: datetime = Field(default_factory=_now, alias="更新时间")

    def to_disk(self) -> dict:
        return self.model_dump(by_alias=True, mode="json")

    def summary(self) -> dict:
        return {
            "name": self.name,
            "setting": self.setting[:160],
            "setting_length": len(self.setting),
            "tone": self.tone,
            "updated_at": self.updated_at.isoformat(),
        }


class WorldviewCreateRequest(BaseModel):
    name: str | None = Field(default=None, max_length=64)
    setting: str = Field(min_length=1, max_length=20000)
    tone: str = Field(default="", max_length=32)


class DirectorSessionCreateRequest(BaseModel):
    """开场：一个世界观 + 1-3 个主人公 + 玩家是否亲自参演"""

    worldview: str = Field(min_length=1)
    cast: list[str] = Field(min_length=1, max_length=3)
    participant: bool = False


class DirectorActionRequest(BaseModel):
    character: str = Field(min_length=1)


class DirectorSessionInfo(BaseModel):
    id: str
    worldview: str
    cast: list[str] = Field(default_factory=list)
    participant: bool = False
    mode: DirectorMode = "idle"
    free_round: int = 0
    messages: list[ChatMessage] = Field(default_factory=list)
    created_at: datetime = Field(default_factory=_now)


class DirectorTurnResponse(BaseModel):
    session_id: str
    reply: str
    mode: DirectorMode
    free_round: int
    message_count: int


# ---------------------------------------------------------------- 社区 · 新闻
NewsIntensity = Literal["normal", "hot", "weird", "mad"]
NewsReaction = Literal["like", "dislike"]


class NewsItem(BaseModel):
    """一条社区新闻：刷新时只出标题 + 导语，点开才生成约 1000 字正文（生成后缓存）。"""

    id: str
    title: str
    lede: str = ""
    topic: str = ""
    cast: list[str] = Field(default_factory=list)
    intensity: NewsIntensity = "normal"
    body: str = ""
    reaction: Literal["", "like", "dislike"] = ""
    created_at: datetime = Field(default_factory=_now)

    def summary(self) -> dict:
        return {
            "id": self.id,
            "title": self.title,
            "lede": self.lede,
            "topic": self.topic,
            "cast": list(self.cast),
            "intensity": self.intensity,
            "body_length": len(self.body),
            "reaction": self.reaction,
            "created_at": self.created_at.isoformat(),
        }


class NewsBoard(BaseModel):
    """这一期社区版面的三条新闻；存在进程内存里，重启即散。"""

    intensity: NewsIntensity = "normal"
    items: list[NewsItem] = Field(default_factory=list)
    generated_at: datetime = Field(default_factory=_now)


class NewsRefreshRequest(BaseModel):
    intensity: NewsIntensity = "normal"


class NewsFeedbackRequest(BaseModel):
    reaction: NewsReaction

# ---------------------------------------------------------------- 社区 · 写稿
ScriptLength = Literal[500, 1000, 2000, 5000]
ScriptPhase = Literal["writing", "rewriting", "ready"]
ScriptRefKind = Literal["none", "story", "worldview", "text"]


class ManuscriptDraft(BaseModel):
    """一篇正在写的长故事：分段生成，可打回重写、手动改、保存（不保存随进程消失）。"""

    id: str
    characters: list[str] = Field(default_factory=list)
    intensity: NewsIntensity = "normal"
    length: ScriptLength = 1000
    reference_source: str = ""
    reference: str = ""
    title: str = ""
    outline: list[str] = Field(default_factory=list)
    plan: list[int] = Field(default_factory=list)
    segments: list[str] = Field(default_factory=list)
    pending: list[str] = Field(default_factory=list)
    previous: list[str] = Field(default_factory=list)
    rewrite_plan: list[int] = Field(default_factory=list)
    requirement: str = ""
    phase: ScriptPhase = "writing"
    rounds: int = 0
    saved_name: str = ""
    created_at: datetime = Field(default_factory=_now)
    updated_at: datetime = Field(default_factory=_now)

    @property
    def body(self) -> str:
        return "\n\n".join(part for part in self.segments if part).strip()

    def snapshot(self) -> dict:
        """对外快照：带上进度（第几段 / 共几段）与字数"""
        done = len(self.pending) if self.phase == "rewriting" else len(self.segments)
        return {
            "id": self.id,
            "characters": list(self.characters),
            "intensity": self.intensity,
            "length": int(self.length),
            "reference_source": self.reference_source,
            "reference_length": len(self.reference),
            "title": self.title,
            "outline": list(self.outline),
            "plan": [int(x) for x in self.plan],
            "done": done,
            "total": len(self.previous) if self.phase == "rewriting" else len(self.plan),
            "phase": self.phase,
            "rounds": self.rounds,
            "requirement": self.requirement,
            "saved_name": self.saved_name,
            "body": self.body,
            "body_length": len(self.body),
            "created_at": self.created_at.isoformat(),
            "updated_at": self.updated_at.isoformat(),
        }


class Manuscript(BaseModel):
    """已保存的稿件（落盘 src/manuscripts/<标题>.json，中文键）"""

    model_config = ConfigDict(populate_by_name=True)

    name: str = Field(min_length=1, max_length=64, alias="标题")
    characters: list[str] = Field(default_factory=list, alias="角色")
    intensity: NewsIntensity = Field(default="normal", alias="劲爆等级")
    length: int = Field(default=1000, alias="字数")
    reference_source: str = Field(default="", alias="参考来源")
    body: str = Field(min_length=1, alias="正文")
    rounds: int = Field(default=0, alias="打回次数")
    created_at: datetime = Field(default_factory=_now, alias="创建时间")
    updated_at: datetime = Field(default_factory=_now, alias="更新时间")

    def summary(self) -> dict:
        return {
            "name": self.name,
            "characters": list(self.characters),
            "intensity": self.intensity,
            "length": int(self.length),
            "reference_source": self.reference_source,
            "body_length": len(self.body),
            "rounds": self.rounds,
            "created_at": self.created_at.isoformat(),
            "updated_at": self.updated_at.isoformat(),
        }


class ScriptStartRequest(BaseModel):
    """开一篇新稿：1-3 个角色 + 档位 + 字数 + 参考"""

    characters: list[str] = Field(min_length=1, max_length=3)
    intensity: NewsIntensity = "normal"
    length: ScriptLength = 1000
    reference_kind: ScriptRefKind = "none"
    reference_name: str = ""
    reference_text: str = ""


class ScriptRewriteRequest(BaseModel):
    requirement: str = Field(min_length=1, max_length=2000)
    body: str = ""


class ScriptBodyRequest(BaseModel):
    body: str = Field(min_length=1)


class ScriptSaveRequest(BaseModel):
    name: str = ""
    body: str = ""
