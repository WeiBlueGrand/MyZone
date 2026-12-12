# -*- coding: utf-8 -*-
"""
myzone — 业务核心包
====================
刻意不依赖任何 Web 框架：CLI（mainBack/configMain/playMain）与
HTTP 后端（api 包）都只通过这里的服务层读写数据、调用模型。
"""

from .config import Settings, configure, get_settings
from .errors import MyZoneError, NotFoundError, ConflictError, ConfigError, LLMError
from .models import Character, Event, LLMConfig, ChatMessage, ChatSessionInfo, Worldview

__all__ = [
    "Settings",
    "configure",
    "get_settings",
    "MyZoneError",
    "NotFoundError",
    "ConflictError",
    "ConfigError",
    "LLMError",
    "Character",
    "Event",
    "LLMConfig",
    "ChatMessage",
    "ChatSessionInfo",
    "Worldview",
]
