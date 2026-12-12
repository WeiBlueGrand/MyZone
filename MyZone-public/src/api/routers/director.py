# -*- coding: utf-8 -*-
"""多元宇宙 · 导演接口：世界观管理 + 群像演出会话（玩家操作 / action / free / cut）。"""

from fastapi import APIRouter, Depends, Query

from api.deps import Services, get_services
from myzone.errors import ConfigError
from myzone.models import (
    ChatTurnRequest,
    DirectorActionRequest,
    DirectorSessionCreateRequest,
    DirectorSessionInfo,
    DirectorTurnResponse,
    Worldview,
    WorldviewCreateRequest,
)

router = APIRouter(prefix="/api", tags=["director"])


# ---------------------------------------------------------------- 世界观
@router.get("/worldviews", summary="世界观书架：所有世界观摘要")
def list_worldviews(services: Services = Depends(get_services)):
    return {"worldviews": services.director.list_worldviews()}


@router.post("/worldviews", status_code=201, summary="新建世界观（玩家自己写设定）")
def create_worldview(
    payload: WorldviewCreateRequest, services: Services = Depends(get_services)
):
    worldview = services.director.create_worldview(payload.setting, payload.name, payload.tone)
    return worldview.model_dump(mode="json")


@router.get("/worldviews/{name}", summary="读一个世界观的完整设定")
def get_worldview(name: str, services: Services = Depends(get_services)):
    return services.director.get_worldview(name).model_dump(mode="json")


@router.put("/worldviews/{name}", summary="整份覆盖（可改名，文件名随之搬移）")
def update_worldview(name: str, worldview: Worldview, services: Services = Depends(get_services)):
    saved = services.director.update_worldview(name, worldview)
    return saved.model_dump(mode="json")


@router.delete("/worldviews/{name}", summary="删除一个世界观")
def delete_worldview(name: str, services: Services = Depends(get_services)):
    services.director.delete_worldview(name)
    return {"deleted": name}


# ---------------------------------------------------------------- 演出会话
@router.post("/director/sessions", status_code=201, summary="开幕：世界观 + 1-3 个主人公")
def open_director_session(
    payload: DirectorSessionCreateRequest,
    test: bool = Query(True, description="开幕前先确认当前 LLM 配置可用"),
    services: Services = Depends(get_services),
):
    available, reason = services.config.active_status()
    if test and not available:
        raise ConfigError(f"导演模式需要可用的 LLM 配置：{reason}")
    session = services.director.open_session(
        payload.worldview, payload.cast, payload.participant
    )
    return session.model_dump(mode="json")


@router.get("/director/sessions", summary="进行中的导演会话")
def list_director_sessions(services: Services = Depends(get_services)):
    return {
        "sessions": [
            {
                "id": s.id,
                "worldview": s.worldview,
                "cast": list(s.cast),
                "participant": s.participant,
                "mode": s.mode,
                "free_round": s.free_round,
                "created_at": s.created_at.isoformat(),
                "message_count": len(s.messages),
            }
            for s in services.director.list_sessions()
        ]
    }


@router.get("/director/sessions/{session_id}", summary="读取完整导演会话")
def get_director_session(session_id: str, services: Services = Depends(get_services)):
    return services.director.get_session(session_id).model_dump(mode="json")


@router.post(
    "/director/sessions/{session_id}/player",
    response_model=DirectorTurnResponse,
    summary="玩家操作：导演指令，或参演时的主角台词",
)
def director_player(
    session_id: str, payload: ChatTurnRequest, services: Services = Depends(get_services)
):
    return services.director.player(session_id, payload.content)


@router.post(
    "/director/sessions/{session_id}/action",
    response_model=DirectorTurnResponse,
    summary="action：指定一个主人公自行行动一次",
)
def director_action(
    session_id: str, payload: DirectorActionRequest, services: Services = Depends(get_services)
):
    return services.director.action(session_id, payload.character)


@router.post(
    "/director/sessions/{session_id}/free-step",
    response_model=DirectorTurnResponse,
    summary="free：所有主人公自行发挥一轮（前端循环调用，随时可 cut）",
)
def director_free_step(session_id: str, services: Services = Depends(get_services)):
    return services.director.free_step(session_id)


@router.post(
    "/director/sessions/{session_id}/cut",
    response_model=DirectorSessionInfo,
    summary="cut：跳出自由演绎，收回操作权",
)
def director_cut(session_id: str, services: Services = Depends(get_services)):
    return services.director.cut(session_id)


@router.delete("/director/sessions/{session_id}", summary="落幕（结束会话）")
def delete_director_session(session_id: str, services: Services = Depends(get_services)):
    services.director.delete_session(session_id)
    return {"deleted": session_id}
