# -*- coding: utf-8 -*-
"""社区 · 写稿接口：开稿 → 一段一段写 → 打回 / 手改 → 保存（不保存就丢）。"""

from fastapi import APIRouter, Depends, Query

from api.deps import Services, get_services
from myzone.community import INTENSITY_LABELS
from myzone.errors import ConfigError
from myzone.manuscript import LENGTH_CHOICES
from myzone.models import (
    ScriptBodyRequest,
    ScriptRewriteRequest,
    ScriptSaveRequest,
    ScriptStartRequest,
)

router = APIRouter(prefix="/api", tags=["community"])

LEVELS = [{"key": key, "label": label} for key, label in INTENSITY_LABELS.items()]


def _snapshot(draft) -> dict:
    return draft.snapshot()


@router.get("/community/manuscripts", summary="写稿面板：草稿箱 + 已保存 + 参考来源 + 可选档位字数")
def list_manuscripts(services: Services = Depends(get_services)):
    return {
        "drafts": services.manuscript.list_drafts(),
        "saved": services.manuscript.list_saved(),
        "lengths": list(LENGTH_CHOICES),
        "levels": LEVELS,
        "references": services.manuscript.references(),
    }


@router.get("/community/manuscripts/saved", summary="已保存稿件列表")
def list_saved(services: Services = Depends(get_services)):
    return {"saved": services.manuscript.list_saved()}


@router.get("/community/manuscripts/saved/{name}", summary="读一篇已保存的稿件")
def get_saved(name: str, services: Services = Depends(get_services)):
    return services.manuscript.get_saved(name).model_dump(mode="json", by_alias=True)


@router.delete("/community/manuscripts/saved/{name}", summary="删除一篇已保存的稿件")
def delete_saved(name: str, services: Services = Depends(get_services)):
    services.manuscript.delete_saved(name)
    return {"deleted": name}


@router.post("/community/manuscripts/start", summary="开稿：出标题与分段大纲（正文用 next 一段段写）")
def start_script(
    payload: ScriptStartRequest,
    test: bool = Query(True, description="开稿前先确认当前 LLM 配置可用"),
    services: Services = Depends(get_services),
):
    available, reason = services.config.active_status()
    if test and not available:
        raise ConfigError(f"写稿需要可用的 LLM 配置：{reason}")
    draft = services.manuscript.start(
        payload.characters,
        payload.intensity,
        payload.length,
        payload.reference_kind,
        payload.reference_name,
        payload.reference_text,
    )
    return {"draft": _snapshot(draft)}


@router.get("/community/manuscripts/{draft_id}", summary="读一篇草稿（含进度与正文）")
def get_draft(draft_id: str, services: Services = Depends(get_services)):
    return {"draft": _snapshot(services.manuscript.get(draft_id))}


@router.post("/community/manuscripts/{draft_id}/next", summary="写下一段（写完 / 重写完时 phase=ready）")
def next_unit(draft_id: str, services: Services = Depends(get_services)):
    return {"draft": _snapshot(services.manuscript.next_unit(draft_id))}


@router.post("/community/manuscripts/{draft_id}/rewrite", summary="打回：按新需求逐段重写")
def rewrite_script(
    draft_id: str, payload: ScriptRewriteRequest, services: Services = Depends(get_services)
):
    draft = services.manuscript.rewrite(draft_id, payload.requirement, payload.body)
    return {"draft": _snapshot(draft)}


@router.put("/community/manuscripts/{draft_id}/body", summary="手动修改正文")
def set_body(
    draft_id: str, payload: ScriptBodyRequest, services: Services = Depends(get_services)
):
    return {"draft": _snapshot(services.manuscript.set_body(draft_id, payload.body))}


@router.post("/community/manuscripts/{draft_id}/save", summary="保存：落盘到 src/manuscripts/<标题>.json")
def save_script(
    draft_id: str, payload: ScriptSaveRequest, services: Services = Depends(get_services)
):
    manuscript, draft = services.manuscript.save(draft_id, payload.name, payload.body)
    return {
        "manuscript": manuscript.model_dump(mode="json", by_alias=True),
        "draft": _snapshot(draft),
        "saved": services.manuscript.list_saved(),
    }


@router.delete("/community/manuscripts/{draft_id}", summary="丢弃草稿（不保存就等于删掉）")
def discard_draft(draft_id: str, services: Services = Depends(get_services)):
    services.manuscript.discard(draft_id)
    return {"discarded": draft_id}
