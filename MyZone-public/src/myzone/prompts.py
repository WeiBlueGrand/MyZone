# -*- coding: utf-8 -*-
"""提示词组装：模板里的占位符替换集中在这里，CLI 与 API 共用。"""

from __future__ import annotations

import functools
import inspect
import json

from .config import Settings, get_settings
from .errors import ConfigError
from .guardian import guard_suffix
from .models import Character, NewsItem, Story, Worldview

SYSTEM_TEMPLATE = "初始提示词.txt"
INVITATION_TEMPLATE = "应邀切入提示词.txt"
STORY_EXTRACTION_TEMPLATE = "故事提炼提示词.txt"
STORY_SYSTEM_TEMPLATE = "故事书提示词.txt"
STORY_OPENING_TEMPLATE = "故事开场提示词.txt"
DIRECTOR_TEMPLATE = "导演提示词.txt"
DIRECTOR_OPENING_TEMPLATE = "导演开场提示词.txt"
DIRECTOR_ACTION_TEMPLATE = "指定行动提示词.txt"
DIRECTOR_FREE_TEMPLATE = "自由演绎提示词.txt"


def _guarded(fn):
    """统一给所有提示词追加内容边界：受限区域加一段禁令，已认证区域原样返回"""
    sig = inspect.signature(fn)

    @functools.wraps(fn)
    def wrapper(*args, **kwargs):
        text = fn(*args, **kwargs)
        try:
            settings = sig.bind_partial(*args, **kwargs).arguments.get("settings")
        except TypeError:
            settings = None
        return text + guard_suffix(settings)

    return wrapper


def load_template(filename: str, settings: Settings | None = None) -> str:
    s = settings or get_settings()
    path = s.prompts_dir / filename
    if not path.is_file():
        raise ConfigError(
            f"提示词模板缺失: {path}（模板属于代码，应放在 {s.prompts_dir}；"
            "要换目录就设 MYZONE_PROMPTS）"
        )
    return path.read_text(encoding="utf-8")


def _bullets(items: list[str], empty: str = "（未提炼，按核心逻辑自然推进）") -> str:
    if not items:
        return empty
    return "\n".join(f"- {item}" for item in items)


@_guarded
def build_system_prompt(character: Character, env: str, settings: Settings | None = None) -> str:
    """把（角色名）（角色信息）（环境条件）替换成实际内容"""
    template = load_template(SYSTEM_TEMPLATE, settings)
    info = json.dumps(character.to_disk(), ensure_ascii=False, indent=2)
    return (
        template.replace("（角色名）", character.name)
        .replace("（角色信息）", info)
        .replace("（环境条件）", env)
    )


@_guarded
def build_invitation_prompt(character: Character, settings: Settings | None = None) -> str:
    """组装"应邀"开场提示：由角色借事件主动切入"""
    template = load_template(INVITATION_TEMPLATE, settings)
    info = json.dumps(character.to_disk(), ensure_ascii=False)
    return (
        template.replace("（角色名）", character.name)
        .replace("（角色信息）", info)
        .replace("（口头禅）", character.catchphrase)
    )


@_guarded
def build_story_extraction_prompt(text: str, settings: Settings | None = None) -> str:
    """故事书第一步：让模型把事件文本提炼成核心逻辑（要求只回 JSON）"""
    template = load_template(STORY_EXTRACTION_TEMPLATE, settings)
    return template.replace("（事件文本）", text.strip())


@_guarded
def build_story_system_prompt(
    story: Story, character: Character, settings: Settings | None = None
) -> str:
    """故事书系统提示词：叙事者 + 角色扮演，核心逻辑约束所有交互"""
    template = load_template(STORY_SYSTEM_TEMPLATE, settings)
    info = json.dumps(character.to_disk(), ensure_ascii=False)
    return (
        template.replace("（故事名）", story.name)
        .replace("（事件原文）", story.source_text or "（无）")
        .replace("（核心逻辑）", story.core.core_logic)
        .replace("（事件规则）", _bullets(story.core.rules))
        .replace("（可能阶段）", _bullets(story.core.stages))
        .replace("（叙事基调）", story.core.tone or "（未设定）")
        .replace("（角色名）", character.name)
        .replace("（角色信息）", info)
        .replace("（口头禅）", character.catchphrase or "无")
    )


@_guarded
def build_story_opening_prompt(
    story: Story, character: Character, settings: Settings | None = None
) -> str:
    """故事书开场：要求先旁白再角色台词，把主角送进事件现场"""
    template = load_template(STORY_OPENING_TEMPLATE, settings)
    return (
        template.replace("（故事名）", story.name)
        .replace("（角色名）", character.name)
        .replace("（核心逻辑）", story.core.core_logic)
    )


# ---------------------------------------------------------------- 多元宇宙 · 导演
def _cast_info(roles: list[Character]) -> str:
    """每个主人公一张卡，一行一个，避免模型把角色搞混"""
    return "\n".join(json.dumps(role.to_disk(), ensure_ascii=False) for role in roles)


def _participation_text(participant: bool) -> str:
    if participant:
        return (
            "玩家亲自参演，扮演「主角」：玩家输入通常以「主角：」开头，写主角的台词和动作；"
            "也可以随时下达导演指令（以「导演：」或「旁白：」开头），比如宣读背景、推进时间、"
            "或指定某个角色做出一个具体动作。"
        )
    return (
        "玩家是本场导演，不参演：玩家输入都以「导演：」开头，是指令而不是台词——"
        "可以宣读背景、设定场面与时间推进，也可以指定某个角色做出一个具体动作。场上没有主角。"
    )


@_guarded
def build_director_system_prompt(
    worldview: Worldview,
    roles: list[Character],
    participant: bool,
    settings: Settings | None = None,
) -> str:
    """导演模式的系统提示词：世界观 + 主人公名单 + 参演规则"""
    template = load_template(DIRECTOR_TEMPLATE, settings)
    return (
        template.replace("（世界观名）", worldview.name)
        .replace("（世界观）", worldview.setting)
        .replace("（叙事基调）", worldview.tone or "（未设定）")
        .replace("（角色名单）", "、".join(role.name for role in roles))
        .replace("（角色信息）", _cast_info(roles))
        .replace("（参演说明）", _participation_text(participant))
    )


@_guarded
def build_director_opening_prompt(
    worldview: Worldview, cast_names: list[str], settings: Settings | None = None
) -> str:
    """第一幕：把大家放进世界观里"""
    template = load_template(DIRECTOR_OPENING_TEMPLATE, settings)
    return (
        template.replace("（世界观名）", worldview.name)
        .replace("（世界观）", worldview.setting)
        .replace("（角色名单）", "、".join(cast_names))
    )


@_guarded
def build_director_action_prompt(character: str, settings: Settings | None = None) -> str:
    """action：只让某一个角色自行行动一次"""
    template = load_template(DIRECTOR_ACTION_TEMPLATE, settings)
    return template.replace("（角色名）", character)


@_guarded
def build_director_free_prompt(
    cast_names: list[str], round_no: int, settings: Settings | None = None
) -> str:
    """free：所有主人公按顺序自行发挥一轮"""
    template = load_template(DIRECTOR_FREE_TEMPLATE, settings)
    return (
        template.replace("（角色名单）", "、".join(cast_names))
        .replace("（轮次）", str(max(1, int(round_no))))
    )


COMMUNITY_NEWS_TEMPLATE = "社区新闻提示词.txt"
COMMUNITY_DETAIL_TEMPLATE = "社区新闻详情提示词.txt"

INTENSITY_LABELS = {"normal": "平常", "hot": "劲爆", "weird": "猎奇", "mad": "疯狂"}

INTENSITY_NOTES = {
    "normal": "社区日常里的小新闻：生活、工作、兴趣、邻里小事，温和接地气，最多一点小惊喜。",
    "hot": "有冲突、有绯闻、有意外：同台翻车、比分逆转、直播事故级别的戏剧性，但要留在现实逻辑里。",
    "weird": "离奇但不恐怖：说不清原因的怪事、超现实设定、怪谈感，人物照样按自己的性格反应。",
    "mad": "逻辑彻底崩坏的荒诞狂欢：夸张到失控的画面与连锁反应，越离谱越好，但仍然只写荒诞，不写恶心恐怖。",
}


@_guarded
def build_community_news_prompt(
    roles: list[Character],
    intensity: str,
    preference_lines: list[str] | None = None,
    settings: Settings | None = None,
) -> str:
    """刷新三条新闻：角色库 + 劲爆等级 + 话题偏好"""
    template = load_template(COMMUNITY_NEWS_TEMPLATE, settings)
    return (
        template.replace("（角色名单）", "、".join(role.name for role in roles))
        .replace("（角色信息）", _cast_info(roles))
        .replace("（劲爆等级）", INTENSITY_LABELS.get(intensity, INTENSITY_LABELS["normal"]))
        .replace("（等级说明）", INTENSITY_NOTES.get(intensity, INTENSITY_NOTES["normal"]))
        .replace(
            "（话题偏好）",
            "\n".join(preference_lines) if preference_lines else "（还没有任何反馈，话题随便挑）",
        )
    )


@_guarded
def build_community_detail_prompt(item: NewsItem, settings: Settings | None = None) -> str:
    """点开一条新闻：按标题 / 导语 / 话题 / 角色写约 1000 字的记者报道"""
    template = load_template(COMMUNITY_DETAIL_TEMPLATE, settings)
    return (
        template.replace("（标题）", item.title)
        .replace("（导语）", item.lede or "（无导语）")
        .replace("（话题）", item.topic or "综合")
        .replace("（角色）", "、".join(item.cast) or "（未指定）")
        .replace("（劲爆等级）", INTENSITY_LABELS.get(item.intensity, INTENSITY_LABELS["normal"]))
        .replace("（等级说明）", INTENSITY_NOTES.get(item.intensity, INTENSITY_NOTES["normal"]))
    )

# ---------------------------------------------------------------- 社区 · 写稿
MANUSCRIPT_OUTLINE_TEMPLATE = "写稿大纲提示词.txt"
MANUSCRIPT_SECTION_TEMPLATE = "写稿正文提示词.txt"
MANUSCRIPT_REWRITE_TEMPLATE = "写稿打回提示词.txt"

SCRIPT_INTENSITY_NOTES = {
    "normal": "现实向的长故事：日常、人情、小小的起伏，细节写实，最多一点小惊喜。",
    "hot": "强冲突强反转：翻车、追逐、意外、情绪爆发，张力拉满，但仍在现实逻辑里。",
    "weird": "超现实怪谈：世界规则出 bug、说不清缘由的怪事，人物照样按自己的性格反应。",
    "mad": "逻辑崩坏的荒诞狂欢：画面与连锁反应夸张到失控，只写荒诞，不写恶心恐怖。",
}

_SCRIPT_OUTLINE_FALLBACK = "（没有参考文本，按角色自己的事件与性格自由发挥）"


@_guarded
def build_manuscript_outline_prompt(
    roles: list[Character],
    intensity: str,
    length: int,
    plan: list[int],
    reference_source: str,
    reference: str,
    settings: Settings | None = None,
) -> str:
    """写稿第一步：标题 + 分段大纲"""
    template = load_template(MANUSCRIPT_OUTLINE_TEMPLATE, settings)
    return (
        template.replace("（角色名单）", "、".join(role.name for role in roles))
        .replace("（角色信息）", _cast_info(roles))
        .replace("（目标字数）", str(int(length)))
        .replace("（段数）", str(len(plan)))
        .replace("（每段字数）", "、".join(str(n) for n in plan))
        .replace("（参考来源）", reference_source or "无")
        .replace("（参考文本）", reference or _SCRIPT_OUTLINE_FALLBACK)
        .replace("（劲爆等级）", INTENSITY_LABELS.get(intensity, INTENSITY_LABELS["normal"]))
        .replace("（等级说明）", SCRIPT_INTENSITY_NOTES.get(intensity, SCRIPT_INTENSITY_NOTES["normal"]))
    )


@_guarded
def build_manuscript_section_prompt(
    title: str,
    outline: list[str],
    index: int,
    total: int,
    target: int,
    roles: tuple[str, str],
    reference: str,
    intensity: str,
    tail: str = "",
    settings: Settings | None = None,
) -> str:
    """写稿：只写第 index+1 段正文"""
    names, info = roles
    template = load_template(MANUSCRIPT_SECTION_TEMPLATE, settings)
    outline_text = "\n".join(f"{i + 1}. {line}" for i, line in enumerate(outline))
    return (
        template.replace("（标题）", title or "（未命名）")
        .replace("（大纲）", outline_text)
        .replace("（本段大纲）", outline[index] if 0 <= index < len(outline) else "自由推进")
        .replace("（段序号）", str(index + 1))
        .replace("（段数）", str(total))
        .replace("（本段字数）", str(int(target)))
        .replace("（角色名单）", names or "（无）")
        .replace("（角色信息）", info)
        .replace("（参考文本）", reference or _SCRIPT_OUTLINE_FALLBACK)
        .replace("（劲爆等级）", INTENSITY_LABELS.get(intensity, INTENSITY_LABELS["normal"]))
        .replace("（等级说明）", SCRIPT_INTENSITY_NOTES.get(intensity, SCRIPT_INTENSITY_NOTES["normal"]))
        .replace("（前文）", tail or "（这是第一段，直接开场）")
    )


MANUSCRIPT_COMPRESS_TEMPLATE = "写稿压字提示词.txt"

COMPRESS_FALLBACK = (
    "把下面这段压到大约 （目标字数） 字，保留关键情节与对话，删掉重复和空话。\n\n（原文）"
)


@_guarded
def build_manuscript_compress_prompt(
    title: str, text: str, target: int, settings: Settings | None = None
) -> str:
    """写稿兜底：模型写超了就让它把这一段压回目标字数"""
    template = load_template(MANUSCRIPT_COMPRESS_TEMPLATE, settings) or COMPRESS_FALLBACK
    return (
        template.replace("（标题）", title)
        .replace("（目标字数）", str(int(target)))
        .replace("（原文）", text)
    )


def _rewrite_position(index: int, total: int) -> str:
    """重写时明确这一段是不是收尾，免得每段都写一遍结局"""
    if index + 1 >= total:
        return "这是最后一段：把结局 / 反转收在这一段里，写完就结束，不要再写第二遍结尾。"
    return (
        f"这不是最后一段（第 {index + 1}/{total} 段）：只写本段该推进的场面和冲突，"
        "不许收尾、不许总结全文、不许提前揭晓结局，把结局留给最后一段。"
    )


@_guarded
def build_manuscript_rewrite_prompt(
    title: str,
    outline: list[str],
    requirement: str,
    index: int,
    total: int,
    target: int,
    source: str,
    prev_tail: str,
    roles: tuple[str, str],
    settings: Settings | None = None,
) -> str:
    """打回：按新需求重写第 index+1 段"""
    names, info = roles
    template = load_template(MANUSCRIPT_REWRITE_TEMPLATE, settings)
    outline_text = "\n".join(f"{i + 1}. {line}" for i, line in enumerate(outline))
    return (
        template.replace("（标题）", title or "（未命名）")
        .replace("（大纲）", outline_text)
        .replace("（修改要求）", requirement)
        .replace("（段位置）", _rewrite_position(index, total))
        .replace("（段序号）", str(index + 1))
        .replace("（段数）", str(total))
        .replace("（本段字数）", str(int(target)))
        .replace("（原文）", source)
        .replace("（前文）", prev_tail or "（这是第一段，直接开场）")
        .replace("（角色名单）", names or "（无）")
        .replace("（角色信息）", info)
    )
