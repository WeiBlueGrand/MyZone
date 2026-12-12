# -*- coding: utf-8 -*-
"""社区 · 新闻接口：刷新三条新闻、点开看正文、点赞 / 不喜欢调话题频率。"""

from fastapi import APIRouter, Depends, Query

from api.deps import Services, get_services
from myzone.community import INTENSITY_LABELS
from myzone.errors import ConfigError
from myzone.models import NewsFeedbackRequest, NewsRefreshRequest

router = APIRouter(prefix="/api", tags=["community"])

LEVELS = [{"key": key, "label": label} for key, label in INTENSITY_LABELS.items()]


def _taste(services: Services) -> list[dict]:
    return services.community.list_taste()


@router.get("/community/news", summary="当前新闻板（三条新闻 + 劲爆等级 + 话题偏好）")
def get_news_board(services: Services = Depends(get_services)):
    board = services.community.get_board()
    return {
        "board": board.model_dump(mode="json") if board else None,
        "levels": LEVELS,
        "taste": _taste(services),
    }


@router.post("/community/news/refresh", summary="刷新三条新闻（按劲爆等级与话题偏好）")
def refresh_news(
    payload: NewsRefreshRequest,
    test: bool = Query(True, description="刷新前先确认当前 LLM 配置可用"),
    services: Services = Depends(get_services),
):
    available, reason = services.config.active_status()
    if test and not available:
        raise ConfigError(f"社区新闻需要可用的 LLM 配置：{reason}")
    board = services.community.refresh(payload.intensity)
    return {"board": board.model_dump(mode="json"), "taste": _taste(services)}


@router.get("/community/news/{news_id}", summary="点开一条新闻（首次点开时生成约 1000 字正文）")
def open_news(news_id: str, services: Services = Depends(get_services)):
    return services.community.open_news(news_id).model_dump(mode="json")


@router.post("/community/news/{news_id}/feedback", summary="点赞 / 不喜欢：这类话题下次出现得更少")
def news_feedback(
    news_id: str, payload: NewsFeedbackRequest, services: Services = Depends(get_services)
):
    item, taste = services.community.feedback(news_id, payload.reaction)
    return {"item": item.model_dump(mode="json"), "taste": taste}
