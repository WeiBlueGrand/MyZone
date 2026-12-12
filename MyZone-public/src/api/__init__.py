# -*- coding: utf-8 -*-
"""FastAPI 后端：api 包只做协议转换，业务全部委托给 myzone 服务层。"""

from .app import app, create_app

__all__ = ["app", "create_app"]
