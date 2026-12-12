# -*- coding: utf-8 -*-
"""应用装配：注册路由、统一异常处理、CORS 与前端静态页面。"""

from __future__ import annotations

from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

from myzone.config import Settings
from myzone.errors import MyZoneError

from .deps import Services
from .routers import characters, chat, community, config, director, manuscript, regions, stories, system

# 项目根目录下的 web/ 存放验证用前端页面
WEB_DIR = Path(__file__).resolve().parent.parent.parent / "web"


def create_app(settings: Settings | None = None) -> FastAPI:
    app = FastAPI(
        title="MyZone API",
        version="0.7.0",
        description="LLM 角色对话终端（公寓模拟 + 多元宇宙故事书 / 导演模式 + 社区新闻 / 写稿）的统一后端接口",
    )
    app.state.services = Services(settings)

    # 仅本地验证用：允许前端从别的源（如 file:// 打开）直接调用
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.exception_handler(MyZoneError)
    async def _handle_business_error(request: Request, exc: MyZoneError):
        return JSONResponse(status_code=exc.status_code, content={"detail": exc.message})

    @app.exception_handler(ValueError)
    async def _handle_value_error(request: Request, exc: ValueError):
        return JSONResponse(status_code=400, content={"detail": str(exc)})

    app.include_router(system.router)
    app.include_router(config.router)
    app.include_router(characters.router)
    app.include_router(chat.router)
    app.include_router(stories.router)
    app.include_router(director.router)
    app.include_router(community.router)
    app.include_router(manuscript.router)
    app.include_router(regions.router)

    ui_mounted = WEB_DIR.is_dir()
    if ui_mounted:
        app.mount("/ui", StaticFiles(directory=WEB_DIR, html=True), name="ui")

    @app.get("/", tags=["system"])
    def root():
        return {
            "service": "MyZone API",
            "version": app.version,
            "docs": "/docs",
            "ui": "/ui/" if ui_mounted else None,
            "endpoints": [
                "/api/health",
                "/api/regions",
                "/api/guardian",
                "/api/search",
                "/api/config",
                "/api/characters",
                "/api/chat",
                "/api/stories",
                "/api/story/sessions",
                "/api/worldviews",
                "/api/director/sessions",
                "/api/community/news",
                "/api/community/manuscripts",
            ],
        }

    return app


app = create_app()