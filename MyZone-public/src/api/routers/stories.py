# -*- coding: utf-8 -*-
"""多元宇宙 · 故事书接口：书架管理 + 开书会话（旁白与角色台词的扩展式叙事）。"""

from fastapi import APIRouter, Depends, Query

from api.deps import Services, get_services
from myzone.errors import ConfigError
from myzone.models import (
    ChatTurnRequest,
    ChatTurnResponse,
    Story,
    StoryCreateRequest,
    StorySessionCreateRequest,
)

router = APIRouter(prefix="/api", tags=["stories"])

# ---------------------------------------------------------------- 书架
@router.get("/stories", summary="书架：所有故事书摘要")
def list_stories(services: Services = Depends(get_services)):
    return {"stories": services.story.list_stories()}


@router.post("/stories", status_code=201, summary="导入事件文本，提炼核心逻辑成书")
def create_story(
    payload: StoryCreateRequest,
    test: bool = Query(True, description="提炼前先确认当前 LLM 配置可用"),
    services: Services = Depends(get_services),
):
    available, reason = services.config.active_status()
    if test and not available:
        from myzone.errors import ConfigError

        raise ConfigError(f"故事书需要可用的 LLM 配置：{reason}")
    story = services.story.create_story(payload.text, payload.name)
    return story.model_dump(mode="json")


@router.get("/stories/{name}", summary="读一本书（含原文与核心逻辑）")
def get_story(name: str, services: Services = Depends(get_services)):
    return services.story.get_story(name).model_dump(mode="json")


@router.put("/stories/{name}", summary="整本覆盖（可改名，文件名随之搬移）")
def update_story(name: str, story: Story, services: Services = Depends(get_services)):
    saved = services.story.update_story(name, story)
    return saved.model_dump(mode="json")


@router.delete("/stories/{name}", summary="删除一本故事书")
def delete_story(name: str, services: Services = Depends(get_services)):
    services.story.delete_story(name)
    return {"deleted": name}


# ---------------------------------------------------------------- 开书会话
@router.post("/story/sessions", status_code=201, summary="打开故事书：选定人物进入事件")
def open_story_session(
    payload: StorySessionCreateRequest, services: Services = Depends(get_services)
):
    session = services.story.open_session(payload.story, payload.character)
    return session.model_dump(mode="json")


@router.get("/story/sessions", summary="进行中的故事会话")
def list_story_sessions(services: Services = Depends(get_services)):
    return {
        "sessions": [
            {
                "id": s.id,
                "story": s.story,
                "character": s.character,
                "created_at": s.created_at.isoformat(),
                "message_count": len(s.messages),
            }
            for s in services.story.list_sessions()
        ]
    }


@router.get("/story/sessions/{session_id}", summary="读取完整故事会话")
def get_story_session(session_id: str, services: Services = Depends(get_services)):
    return services.story.get_session(session_id).model_dump(mode="json")


@router.post(
    "/story/sessions/{session_id}/messages",
    response_model=ChatTurnResponse,
    summary="主角给出语言和动作，故事往前推一段",
)
def send_story_message(
    session_id: str,
    payload: ChatTurnRequest,
    services: Services = Depends(get_services),
):
    return services.story.send(session_id, payload.content)


@router.delete("/story/sessions/{session_id}", summary="合上故事书（结束会话）")
def delete_story_session(session_id: str, services: Services = Depends(get_services)):
    services.story.delete_session(session_id)
    return {"deleted": session_id}