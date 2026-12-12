# -*- coding: utf-8 -*-
"""对话接口：会话式（sessions）+ 无状态补全（completions）。"""

from fastapi import APIRouter, Depends

from api.deps import Services, get_services
from myzone.models import (
    ChatCreateRequest,
    ChatSessionInfo,
    ChatTurnRequest,
    ChatTurnResponse,
    CompletionRequest,
)

router = APIRouter(prefix="/api/chat", tags=["chat"])


@router.post("/sessions", status_code=201, summary="新建会话（可含角色开场白）")
def create_session(payload: ChatCreateRequest, services: Services = Depends(get_services)):
    session = services.chat.create_session(payload.character, payload.mode)
    return session.model_dump(by_alias=False, mode="json")


@router.get("/sessions", summary="列出会话摘要")
def list_sessions(services: Services = Depends(get_services)):
    sessions = services.chat.list_sessions()
    return {
        "sessions": [
            {
                "id": s.id,
                "character": s.character,
                "mode": s.mode,
                "created_at": s.created_at.isoformat(),
                "message_count": len(s.messages),
            }
            for s in sessions
        ]
    }


@router.get("/sessions/{session_id}", summary="读取完整会话")
def get_session(session_id: str, services: Services = Depends(get_services)):
    session = services.chat.get_session(session_id)
    return session.model_dump(by_alias=False, mode="json")


@router.post(
    "/sessions/{session_id}/messages",
    response_model=ChatTurnResponse,
    summary="发送一轮对话，返回角色回复",
)
def send_message(
    session_id: str,
    payload: ChatTurnRequest,
    services: Services = Depends(get_services),
):
    return services.chat.send(session_id, payload.content)


@router.delete("/sessions/{session_id}", summary="删除会话")
def delete_session(session_id: str, services: Services = Depends(get_services)):
    services.chat.delete_session(session_id)
    return {"deleted": session_id}


@router.post("/completions", summary="无状态补全（直接透传 messages）")
def completions(payload: CompletionRequest, services: Services = Depends(get_services)):
    reply = services.chat.complete(payload.messages)
    return {"reply": reply}
