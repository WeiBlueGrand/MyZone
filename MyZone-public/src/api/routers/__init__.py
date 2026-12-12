# -*- coding: utf-8 -*-
"""路由集合"""

from .characters import router as characters_router
from .chat import router as chat_router
from .community import router as community_router
from .config import router as config_router
from .director import router as director_router
from .manuscript import router as manuscript_router
from .regions import router as regions_router
from .system import router as system_router

__all__ = [
    "system_router",
    "config_router",
    "characters_router",
    "chat_router",
    "director_router",
    "community_router",
    "manuscript_router",
    "regions_router",
]
