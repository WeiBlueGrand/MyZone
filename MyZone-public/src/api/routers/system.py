# -*- coding: utf-8 -*-
"""系统状态接口：给前端 / 运维一个能一次看懂当前是否可用的端点。"""

from fastapi import APIRouter, Depends

from api.deps import Services, get_services
from myzone import guardian

router = APIRouter(prefix="/api", tags=["system"])


@router.get("/health", summary="健康检查与运行状态")
def health(services: Services = Depends(get_services)):
    available, reason = services.config.active_status()
    sessions = services.chat.list_sessions()
    stories = services.story.list_stories()
    story_sessions = services.story.list_sessions()
    worldviews = services.director.list_worldviews()
    director_sessions = services.director.list_sessions()
    news_board = services.community.get_board()
    drafts = services.manuscript.list_drafts()
    saved_scripts = services.manuscript.list_saved()
    return {
        "status": "ok",
        "active_config": available,
        "active_config_reason": reason if not available else "",
        "data_home": str(services.settings.home),
        "region": services.settings.region,
        "region_adult": guardian.is_adult(services.settings),
        "data_dir": str(services.settings.root),
        "prompts_ready": services.settings.prompts_ready(),
        "prompts_dir": str(services.settings.prompts_dir),
        "character_count": len(services.characters.list_names()),
        "session_count": len(sessions),
        "story_count": len(stories),
        "story_session_count": len(story_sessions),
        "worldview_count": len(worldviews),
        "director_session_count": len(director_sessions),
        "news_count": len(news_board.items) if news_board else 0,
        "news_topic_count": len(services.community.list_taste()),
        "news_intensity": news_board.intensity if news_board else "",
        "draft_count": len(drafts),
        "manuscript_count": len(saved_scripts),
    }