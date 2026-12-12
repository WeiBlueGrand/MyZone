# -*- coding: utf-8 -*-
"""社区 · 写稿：挑 1-3 个角色，按劲爆档位与参考文本分段写长故事；可打回、手改、保存。"""

from __future__ import annotations

import json
import math
import difflib
import re
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path

from .characters import CharacterStore
from .client import ClientCache
from .config import Settings, get_settings
from .configstore import ConfigStore
from .director import WorldviewStore
from .errors import ConfigError, ConflictError, LLMError, NotFoundError
from .models import Manuscript, ManuscriptDraft, NewsIntensity, ScriptLength
from .prompts import (
    INTENSITY_LABELS,
    build_manuscript_outline_prompt,
    build_manuscript_rewrite_prompt,
    build_manuscript_section_prompt,
    build_manuscript_compress_prompt,
)
from .stories import StoryStore
from .textutil import first_json, safe_filename

LENGTH_CHOICES = (500, 1000, 2000, 5000)   # 面板与 CLI 只给这四档
CHUNK_LIMIT = 700                          # 单次让模型写的上限字数：5000 字也能分 8 段写完
CONTEXT_TAIL = 300                         # 接上一段时只带最后 300 字，省上下文
MAX_REFERENCE = 1600                       # 参考文本截断，免得把整个世界设定塞爆
REFERENCE_KINDS = {"none": "不用参考", "story": "故事书", "worldview": "世界观", "text": "自己粘贴"}


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _new_id() -> str:
    return uuid.uuid4().hex[:10]


def segment_plan(total: int, chunk: int = CHUNK_LIMIT) -> list[int]:
    """把目标字数切成每段不超过 chunk 的分配表：500→[500]，5000→8 段×625"""
    total = int(total)
    if total <= 0:
        return []
    count = max(1, math.ceil(total / max(1, chunk)))
    base, extra = divmod(total, count)
    return [base + (1 if i < extra else 0) for i in range(count)]


def split_for_rewrite(body: str, chunk: int = CHUNK_LIMIT) -> list[str]:
    """打回时按段落边界把原稿切块，块长不超过 chunk"""
    parts = [p.strip() for p in re.split(r"\n\s*\n", body or "") if p.strip()]
    if not parts:
        return []
    out: list[str] = []
    buf = ""
    for part in parts:
        while len(part) > chunk:  # 单段超长时硬切
            out.append(part[:chunk])
            part = part[chunk:]
        if not buf:
            buf = part
        elif len(buf) + 2 + len(part) <= chunk:
            buf = f"{buf}\n\n{part}"
        else:
            out.append(buf)
            buf = part
    if buf:
        out.append(buf)
    return out


def clean_name(name: str) -> str:
    """稿件标题同时是文件名：洗成合法文件名，上限 40 字（其余玩法统一走 textutil）"""
    return safe_filename(name, 40)


def _clean_segment(raw: str) -> str:
    """擦掉模型爱加的前后缀：代码围栏、第 N 段、正文：、Markdown 标题（反复剥到没有为止）"""
    text = (raw or "").strip()
    text = re.sub(r"^```[a-zA-Z]*\n?", "", text)
    text = re.sub(r"\n?```$", "", text).strip()
    patterns = (
        r"^(第\s*\d+\s*段|正文|段落|片段|本段正文|标题|原文|修改要求)\s*[：:]\s*",
        r"^#{1,6}\s*",
        r"^\*\*[^*]*\*\*\s*\n",
        r"^[-—–]{2,}\s*",
    )
    for _ in range(4):  # 前缀可能叠好几层
        before = text
        for pattern in patterns:
            text = re.sub(pattern, "", text).strip()
        if text == before:
            break
    # 模型有时把提示里的标签行整行抄进正文（还会夹着「（改完要能接上）」）：整行丢掉，内容留给去重
    text = re.sub(r"(?m)^[^\n]*(?:上一段的结尾|上一段结尾|前文结尾)[^\n]*$", "", text)
    text = re.sub(r"(?m)^\s*(?:原文|修改要求|全篇大纲|大纲|参考文本|角色卡|角色名单)[（(][^\n]*$", "", text)
    text = re.sub(r"(?m)^\s*(?:原文|修改要求)\s*[：:][^\n]*$", "", text)
    text = re.sub(r"(?m)^-{3,}\s*$", "", text)   # 单独一行的 --- 当成空行
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def _drop_reference_echo(text: str, reference: str) -> str:
    """模型偶尔把参考原文整句抄进正文（还会加个「原文：」），这里整段丢掉"""
    ref = (reference or "").replace("\n", " ").strip()
    if not text or len(ref) < 12:
        return text
    probe = ref[:24]
    paragraphs = [p for p in re.split(r"\n\s*\n", text) if probe not in p]
    text = "\n\n".join(paragraphs)
    text = re.sub(r"（[^（）]*" + re.escape(probe[:8]) + r"[^（）]*）", "", text)
    return text.strip()


def _near_duplicate(part: str, seen: list[str], threshold: float = 0.95) -> bool:
    """模型抄回来的整段 / 整句往往差一两个字，用相似度判重"""
    for old in seen:
        if abs(len(old) - len(part)) > max(12, len(old) // 3):
            continue
        if difflib.SequenceMatcher(None, old, part).ratio() >= threshold:
            return True
    return False


def dedupe_segments(segments: list[str]) -> list[str]:
    """跨段重复的段落只留第一次，段边界保留"""
    seen: list[str] = []
    seen_sentences: list[str] = []
    out: list[str] = []
    for seg in segments:
        keep: list[str] = []
        for para in re.split(r"\n\s*\n", seg or ""):
            part = para.strip()
            if not part:
                continue
            if part in seen:
                continue
            # 段落里嵌着的重复句子：长句单独判重（短句重复是正常文风，不动）
            pieces: list[str] = []
            for sentence in re.split(r"(?<=[。！？…])", part):
                body = sentence.strip()
                if not body:
                    continue
                if len(body) >= 15 and _near_duplicate(body, seen_sentences, 0.88):
                    continue
                pieces.append(sentence)
                if len(body) >= 15:
                    seen_sentences.append(body)
            text = "".join(pieces).strip()
            if not text:
                continue
            seen.append(text)
            keep.append(text)
        if keep:
            out.append("\n\n".join(keep))
    return out


def dedupe_paragraphs(text: str) -> str:
    """段与段重复（打回时模型每段都写一遍结局）只留第一次"""
    seen: list[str] = []
    for para in re.split(r"\n\s*\n", text or ""):
        part = para.strip()
        if not part:
            continue
        if part in seen:
            continue
        seen.append(part)
    return "\n\n".join(seen)


def parse_outline(raw: str, sections: int) -> tuple[str, list[str]]:
    """把大纲回答解析成（标题, N 行大纲）；JSON 不守就按行兜底，行数不齐自动补齐 / 截断"""
    sections = max(1, int(sections))
    title = ""
    lines: list[str] = []

    data = first_json(raw)
    if isinstance(data, dict):
        for key in ("标题", "title", "name"):
            value = data.get(key)
            if isinstance(value, str) and value.strip():
                title = value.strip()
                break
        for key in ("大纲", "outline", "sections", "分段", "段落"):
            value = data.get(key)
            if isinstance(value, list):
                lines = [str(v).strip() for v in value if str(v).strip()]
                break
            if isinstance(value, str):
                lines = [s.strip() for s in value.splitlines() if s.strip()]
                break

    if not lines:
        for line in (raw or "").splitlines():
            text = line.strip()
            if not text or text.startswith("```"):
                continue
            if re.match(r"^(标题|title)\s*[：:]", text, re.I):
                if not title:
                    title = re.sub(r"^(标题|title)\s*[：:]\s*", "", text, flags=re.I).strip()
                continue
            text = re.sub(r"^[\-*•\d]+[.、)]?\s*", "", text).strip()
            if text:
                lines.append(text)

    title = title.strip().strip("《》")[:40]
    lines = lines[:sections]
    while len(lines) < sections:
        lines.append(f"承接第 {len(lines) + 1} 段，把情节再往前推一步，留一个钩子")
    return title, lines


class ManuscriptStore:
    """已保存的稿件：一篇一个 JSON（中文键），和故事书 / 世界观一个风格"""

    def __init__(self, settings: Settings | None = None):
        self.settings = settings or get_settings()

    @property
    def dir(self) -> Path:
        return self.settings.manuscript_dir

    def path(self, name: str) -> Path:
        return self.dir / f"{name}.json"

    def list_names(self) -> list[str]:
        if not self.dir.is_dir():
            return []
        return sorted(p.stem for p in self.dir.glob("*.json"))

    def get(self, name: str) -> Manuscript:
        path = self.path(name)
        if not path.is_file():
            raise NotFoundError(f"稿件不存在: {name}")
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as e:
            raise ConfigError(f"稿件文件不是合法 JSON: {path.name}（{e}）") from e
        return Manuscript.model_validate(data)

    def save(self, manuscript: Manuscript, rename_from: str | None = None) -> Manuscript:
        self.dir.mkdir(parents=True, exist_ok=True)
        target = self.path(manuscript.name)
        if rename_from and rename_from != manuscript.name and self.path(rename_from).is_file():
            self.path(rename_from).unlink()
        if target.is_file() and rename_from != manuscript.name:
            raise ConflictError(f"同名稿件已存在: {manuscript.name}")
        manuscript.updated_at = _now()
        target.write_text(
            json.dumps(manuscript.model_dump(by_alias=True, mode="json"), ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        return manuscript

    def delete(self, name: str) -> None:
        path = self.path(name)
        if not path.is_file():
            raise NotFoundError(f"稿件不存在: {name}")
        path.unlink()


class ManuscriptService:
    """
    社区写稿服务：
    - start：定角色 / 档位 / 字数 / 参考，先出标题与分段大纲
    - next_unit：一次写一段（前端循环调用，能看到"第 3/8 段"的进度）
    - rewrite：打回，按新需求逐段重写（原文保留在里面当底稿）
    - set_body：手动修改正文；save：落盘；discard：不保存就丢
    """

    def __init__(
        self,
        settings: Settings | None = None,
        client_factory=None,
        clients: ClientCache | None = None,
    ):
        self.settings = settings or get_settings()
        self.characters = CharacterStore(self.settings)
        self.stories = StoryStore(self.settings)
        self.worldviews = WorldviewStore(self.settings)
        self.store = ManuscriptStore(self.settings)
        self.config_store = ConfigStore(self.settings)
        # clients 可由上层注入：所有玩法共用一个缓存，gguf 只加载一次
        self.clients = clients or ClientCache(self.config_store, client_factory)
        self._drafts: dict[str, ManuscriptDraft] = {}
        self._inflight: set[str] = set()   # 正在调模型推进的稿子，挡住同一篇的并发点击
        self._lock = threading.RLock()

    @property
    def client_factory(self):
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
            self._drafts.clear()

    # ---------------- 草稿箱 ----------------
    def list_drafts(self) -> list[dict]:
        with self._lock:
            drafts = list(self._drafts.values())
        drafts.sort(key=lambda d: d.created_at, reverse=True)
        return [d.snapshot() for d in drafts]

    def get(self, draft_id: str) -> ManuscriptDraft:
        with self._lock:
            draft = self._drafts.get(draft_id)
        if draft is None:
            raise NotFoundError(f"草稿不存在（没保存的稿子会随进程消失）: {draft_id}")
        return draft.model_copy(deep=True)

    def _find(self, draft_id: str) -> ManuscriptDraft:
        with self._lock:
            draft = self._drafts.get(draft_id)
            if draft is None:
                raise NotFoundError(f"草稿不存在（没保存的稿子会随进程消失）: {draft_id}")
            return draft

    def discard(self, draft_id: str) -> None:
        with self._lock:
            if draft_id not in self._drafts:
                raise NotFoundError(f"草稿不存在: {draft_id}")
            self._drafts.pop(draft_id)

    # ---------------- 参考文本 ----------------
    def references(self) -> dict:
        stories = []
        for name in self.stories.list_names():
            try:
                story = self.stories.get(name)
            except Exception:  # 坏文件跳过，不拖垮列表
                continue
            stories.append({"name": name, "hint": story.core.core_logic[:80]})
        worldviews = []
        for name in self.worldviews.list_names():
            try:
                worldview = self.worldviews.get(name)
            except Exception:
                continue
            worldviews.append({"name": name, "hint": worldview.setting[:80]})
        return {
            "kinds": [{"key": k, "label": v} for k, v in REFERENCE_KINDS.items()],
            "stories": stories,
            "worldviews": worldviews,
        }

    def _resolve_reference(self, kind: str, name: str, text: str) -> tuple[str, str]:
        """把「参考来源」翻成（来源说明, 正文摘录）"""
        kind = (kind or "none").strip()
        if kind not in REFERENCE_KINDS:
            raise ConfigError("参考来源只能是 none / story / worldview / text")
        if kind == "none":
            return "", ""
        if kind == "text":
            body = (text or "").strip()
            if not body:
                raise ConfigError("选了「自己粘贴」，但参考文本是空的")
            return "自己粘贴的文本", body[:MAX_REFERENCE]
        if not (name or "").strip():
            raise ConfigError("选了参考来源，但没指定是哪一本")
        if kind == "story":
            try:
                story = self.stories.get(name.strip())
            except NotFoundError:
                raise NotFoundError(f"故事书不存在: {name}")
            parts = [f"《{story.name}》"]
            if story.core.core_logic:
                parts.append(f"核心逻辑：{story.core.core_logic}")
            if story.core.rules:
                parts.append("事件规则：" + "；".join(story.core.rules))
            if story.core.stages:
                parts.append("可能阶段：" + "；".join(story.core.stages))
            if story.core.tone:
                parts.append(f"叙事基调：{story.core.tone}")
            if story.source_text:
                parts.append(f"事件原文：{story.source_text}")
            return f"故事书《{story.name}》", "\n".join(parts)[:MAX_REFERENCE]
        try:
            worldview = self.worldviews.get(name.strip())
        except NotFoundError:
            raise NotFoundError(f"世界观不存在: {name}")
        parts = [f"世界观《{worldview.name}》", f"设定：{worldview.setting}"]
        if worldview.tone:
            parts.append(f"基调：{worldview.tone}")
        return f"世界观《{worldview.name}》", "\n".join(parts)[:MAX_REFERENCE]

    # ---------------- 初稿 ----------------
    def start(
        self,
        characters: list[str],
        intensity: NewsIntensity = "normal",
        length: ScriptLength = 1000,
        reference_kind: str = "none",
        reference_name: str = "",
        reference_text: str = "",
    ) -> ManuscriptDraft:
        names = [n.strip() for n in (characters or []) if n.strip()]
        if not names:
            raise ConfigError("至少选 1 个写稿对象")
        if len(names) > 3:
            raise ConfigError("最多选 3 个写稿对象")
        deduped: list[str] = []
        for name in names:
            if name not in deduped:
                deduped.append(name)
        available = set(self.characters.list_names())
        if not available:
            raise ConfigError("角色库是空的：先建角色，才有人能当主角")
        missing = [n for n in deduped if n not in available]
        if missing:
            raise NotFoundError(f"角色不存在: {'、'.join(missing)}")
        if int(length) not in LENGTH_CHOICES:
            raise ConfigError("字数只支持 500 / 1000 / 2000 / 5000")

        source, reference = self._resolve_reference(reference_kind, reference_name, reference_text)
        roles = [self.characters.get(n) for n in deduped]
        plan = segment_plan(int(length))
        prompt = build_manuscript_outline_prompt(
            roles, intensity, int(length), plan, source, reference, self.settings
        )
        raw = self._client().chat([{"role": "user", "content": prompt}])
        title, outline = parse_outline(raw, len(plan))

        draft = ManuscriptDraft(
            id=_new_id(),
            characters=deduped,
            intensity=intensity,
            length=int(length),
            reference_source=source,
            reference=reference,
            title=title or (outline[0][:20] if outline else "未命名稿件"),
            outline=outline,
            plan=plan,
            segments=[],
            phase="writing",
        )
        with self._lock:
            self._drafts[draft.id] = draft
        return draft.model_copy(deep=True)

    def next_unit(self, draft_id: str) -> ManuscriptDraft:
        """
        写下一段 / 重写下一段；全部完成时 phase 变 ready。

        模型调用放在锁外：写 5000 字要几分钟，锁一占整篇稿子的其它操作（列表 / 读 / 保存）全卡住。
        用 _inflight 挡住同一篇稿子的并发推进（双击、【下一段】连点）。
        """
        with self._lock:
            draft = self._find(draft_id)
            if draft.phase == "ready":
                return draft.model_copy(deep=True)
            if draft.id in self._inflight:
                raise ConfigError("这一段还在写，等它写完再点下一段。")

            if draft.phase == "writing":
                index = len(draft.segments)
                if index >= len(draft.plan) or index >= len(draft.outline):
                    draft.phase = "ready"
                    draft.updated_at = _now()
                    return draft.model_copy(deep=True)
                target = draft.plan[index]
                prompt = build_manuscript_section_prompt(
                    draft.title, draft.outline, index, len(draft.plan), target,
                    self._roles_text(draft), draft.reference, draft.intensity,
                    tail=self._tail(draft.segments), settings=self.settings,
                )
                source = ""
            else:  # rewriting
                index = len(draft.pending)
                if index >= len(draft.previous) or index >= len(draft.rewrite_plan):
                    draft.segments = list(draft.pending) or draft.segments
                    draft.previous = []
                    draft.rewrite_plan = []
                    draft.pending = []
                    draft.phase = "ready"
                    draft.updated_at = _now()
                    return draft.model_copy(deep=True)
                target = draft.rewrite_plan[index]
                source = draft.previous[index]
                prev_tail = self._tail(draft.pending) or (
                    self._tail(draft.previous[:index]) if index else ""
                )
                prompt = build_manuscript_rewrite_prompt(
                    draft.title, draft.outline, draft.requirement, index, len(draft.previous),
                    target, source, prev_tail, self._roles_text(draft), self.settings,
                )
            self._inflight.add(draft.id)

        # ---- 以下不持锁：模型调用可能几十秒到几分钟 ----
        try:
            text = _clean_segment(self._client().chat([{"role": "user", "content": prompt}]))
            text = _drop_reference_echo(text, draft.reference)
            if not source and len(text) > int(target * 1.35):
                # 弱模型不太听字数，超太多就补一次压字，压不动就留原样
                squeezed = _clean_segment(self._client().chat([{
                    "role": "user",
                    "content": build_manuscript_compress_prompt(draft.title, text, target, self.settings),
                }]))
                if int(target * 0.55) <= len(squeezed) < len(text) * 0.95:
                    text = squeezed
        except LLMError:
            with self._lock:
                self._inflight.discard(draft_id)
            raise

        with self._lock:
            self._inflight.discard(draft_id)
            draft = self._find(draft_id)
            if draft.phase == "writing":
                draft.segments.append(text or f"（第 {index + 1} 段这次没写出来，可以直接打回重写）")
                if len(draft.segments) >= len(draft.plan):
                    draft.segments = dedupe_segments(draft.segments)
                    draft.plan = [len(seg) for seg in draft.segments]
                    draft.phase = "ready"
            else:
                draft.pending.append(text or source)
                if len(draft.pending) >= len(draft.previous):
                    # 重写全段落完成：一次性换成新正文，原文不再留着
                    draft.segments = dedupe_segments(draft.pending) or list(draft.pending)
                    draft.plan = [len(seg) for seg in draft.segments] or draft.plan
                    draft.previous = []
                    draft.rewrite_plan = []
                    draft.pending = []
                    draft.phase = "ready"
            if self._done(draft):
                draft.phase = "ready"
            draft.updated_at = _now()
            return draft.model_copy(deep=True)

    def _done(self, draft: ManuscriptDraft) -> bool:
        if draft.phase == "writing":
            return len(draft.segments) >= min(len(draft.plan), len(draft.outline))
        return len(draft.pending) >= len(draft.previous)

    def _roles_text(self, draft: ManuscriptDraft) -> tuple[str, str]:
        """（角色名单, 角色卡信息）"""
        infos = []
        for name in draft.characters:
            try:
                character = self.characters.get(name)
            except NotFoundError:
                continue
            infos.append(
                f"- {character.name}｜口头禅：{character.catchphrase or '（无）'}｜语言风格：{character.style or '（无）'}"
                + ("｜事件：" + "；".join(f"{e.name}（{e.description}）" for e in character.events) if character.events else "")
            )
        return "、".join(draft.characters), "\n".join(infos) or "（无角色卡）"

    @staticmethod
    def _tail(parts: list[str], limit: int = CONTEXT_TAIL) -> str:
        for part in reversed(parts or []):
            text = (part or "").strip().replace("\n", " ")
            if text:
                return text[-limit:]
        return ""

    # ---------------- 打回 / 手改 ----------------
    def rewrite(self, draft_id: str, requirement: str, body: str = "") -> ManuscriptDraft:
        need = (requirement or "").strip()
        if not need:
            raise ConfigError("打回要写清楚改哪儿：比如「节奏再快一点」「加一段两人吵架」")
        with self._lock:
            draft = self._find(draft_id)
            if body.strip():
                draft.segments = [p.strip() for p in re.split(r"\n\s*\n", body) if p.strip()]
            text = body.strip() or draft.body
            if not text:
                raise ConfigError("这篇还没有正文，没法打回")
            parts = split_for_rewrite(text)
            draft.previous = parts
            draft.rewrite_plan = [len(p) for p in parts]
            draft.pending = []
            draft.requirement = need
            draft.rounds += 1
            draft.phase = "rewriting"
            draft.updated_at = _now()
            return draft.model_copy(deep=True)

    def set_body(self, draft_id: str, body: str) -> ManuscriptDraft:
        text = (body or "").strip()
        if not text:
            raise ConfigError("正文不能为空")
        with self._lock:
            draft = self._find(draft_id)
            draft.segments = [p.strip() for p in re.split(r"\n\s*\n", text) if p.strip()]
            draft.phase = "ready"
            draft.updated_at = _now()
            return draft.model_copy(deep=True)

    # ---------------- 保存 / 已保存 ----------------
    def save(self, draft_id: str, name: str = "", body: str = "") -> tuple[Manuscript, ManuscriptDraft]:
        with self._lock:
            draft = self._find(draft_id)
            if body.strip():
                draft.segments = [p.strip() for p in re.split(r"\n\s*\n", body) if p.strip()]
                draft.phase = "ready"
            text = draft.body
            if not text:
                raise ConfigError("正文是空的，没什么可保存")
            title = clean_name(name or draft.title or "未命名稿件")
            if not title:
                raise ConfigError("标题不能为空")
            created = _now()
            try:  # 覆盖同名稿时保留原来的创建时间
                created = self.store.get(title).created_at
            except (NotFoundError, ConfigError):
                pass
            manuscript = Manuscript(
                name=title,
                characters=list(draft.characters),
                intensity=draft.intensity,
                length=int(draft.length),
                reference_source=draft.reference_source,
                body=text,
                rounds=int(draft.rounds),
                created_at=created,
            )
            self.store.save(manuscript, rename_from=draft.saved_name or None)
            draft.saved_name = title
            draft.updated_at = _now()
            return manuscript.model_copy(deep=True), draft.model_copy(deep=True)

    def list_saved(self) -> list[dict]:
        out = []
        for name in self.store.list_names():
            try:
                out.append(self.store.get(name).summary())
            except Exception:
                continue
        out.sort(key=lambda row: row["updated_at"], reverse=True)
        return out

    def get_saved(self, name: str) -> Manuscript:
        return self.store.get(name)

    def delete_saved(self, name: str) -> None:
        self.store.delete(name)


__all__ = [
    "ManuscriptService",
    "ManuscriptStore",
    "segment_plan",
    "split_for_rewrite",
    "parse_outline",
    "clean_name",
    "LENGTH_CHOICES",
    "REFERENCE_KINDS",
    "INTENSITY_LABELS",
]
