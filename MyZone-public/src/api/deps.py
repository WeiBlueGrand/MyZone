# -*- coding: utf-8 -*-
"""
服务容器：一个 app 实例持有自己的 store，便于测试时换数据目录。

客户端缓存只造一份：五个玩法共用，gguf 后端不会每个玩法各加载一遍权重，
切换激活配置时一次 reset 就能让所有玩法都换到新配置。
"""

from __future__ import annotations

from fastapi import Request

from myzone.characters import CharacterStore
from myzone.chat import ChatService
from myzone.client import ClientCache
from myzone.community import CommunityService
from myzone.config import Settings, get_settings
from myzone.configstore import ConfigStore
from myzone.director import DirectorService
from myzone.manuscript import ManuscriptService
from myzone.stories import StoryService


class Services:
    def __init__(self, settings: Settings | None = None):
        self.settings = settings or get_settings()
        self.config = ConfigStore(self.settings)
        self.characters = CharacterStore(self.settings)
        self.clients = ClientCache(self.config)          # 共享缓存
        self.chat = ChatService(self.settings, clients=self.clients)
        self.story = StoryService(self.settings, clients=self.clients)
        self.director = DirectorService(self.settings, clients=self.clients)
        self.community = CommunityService(self.settings, clients=self.clients)
        self.manuscript = ManuscriptService(self.settings, clients=self.clients)

    def reset_clients(self) -> None:
        """换配置后调用：所有玩法一起换客户端（以前只重置了 chat）"""
        self.clients.reset()

    def reset_all(self) -> None:
        """切区域时调用：客户端缓存 + 五个玩法在内存里的会话 / 草稿 / 版面全部清掉"""
        self.clients.reset()
        for service in (self.chat, self.story, self.director, self.community, self.manuscript):
            service.reset_memory()


def get_services(request: Request) -> Services:
    return request.app.state.services
