# -*- coding: utf-8 -*-
"""LLM 客户端缓存：同一份激活配置复用同一个客户端，GGUF 权重不会每轮重新加载。"""

from __future__ import annotations

import threading
from typing import Callable

from .configstore import ConfigStore
from .llm import LLMClient

ClientFactory = Callable[[object], LLMClient]


class ClientCache:
    def __init__(self, config_store: ConfigStore, factory: ClientFactory | None = None):
        self.config_store = config_store
        self.factory = factory or LLMClient
        self._lock = threading.RLock()
        self._cache: tuple[str, LLMClient] | None = None

    def get(self) -> LLMClient:
        cfg = self.config_store.get_active()
        fingerprint = cfg.model_dump_json()
        with self._lock:
            if self._cache and self._cache[0] == fingerprint:
                return self._cache[1]
        client = self.factory(cfg)
        with self._lock:
            self._cache = (fingerprint, client)
        return client

    def reset(self) -> None:
        with self._lock:
            self._cache = None