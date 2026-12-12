# -*- coding: utf-8 -*-
"""LLM 调用层：api / ollama / gguf 三种后端，只用标准库，失败统一抛 LLMError。"""

from __future__ import annotations

import json
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from typing import Any, Iterable

from .config import DEFAULT_OLLAMA_URL
from .errors import LLMError
from .models import LLMConfig


@dataclass
class ConnectionResult:
    ok: bool
    elapsed: float | None
    detail: str = ""


class LLMClient:
    """
    一个配置对应一个客户端。gguf 在初始化时加载模型并常驻内存，
    上层（ChatService）会缓存客户端实例，避免每轮对话重新加载权重。
    """

    def __init__(self, cfg: LLMConfig):
        self.cfg = cfg
        self._gguf: Any = None
        if cfg.type == "gguf":
            self._load_gguf()

    def chat(self, messages: Iterable[dict | Any]) -> str:
        msgs = _normalize_messages(messages)
        if self.cfg.type == "api":
            return self._chat_api(msgs)
        if self.cfg.type == "ollama":
            return self._chat_ollama(msgs)
        if self.cfg.type == "gguf":
            return self._chat_gguf(msgs)
        raise LLMError(f"未知的配置类型: {self.cfg.type}")

    # ---------------- api ----------------
    def _chat_api(self, messages: list[dict]) -> str:
        url = f"{(self.cfg.api_url or '').rstrip('/')}/chat/completions"
        payload = json.dumps(
            {"model": self.cfg.model, "messages": messages, "stream": False}
        ).encode("utf-8")
        headers = {"Content-Type": "application/json"}
        if self.cfg.api_key:
            headers["Authorization"] = f"Bearer {self.cfg.api_key}"
        data = _post_json(url, payload, headers, timeout=120)
        try:
            return data["choices"][0]["message"]["content"]
        except (KeyError, IndexError, TypeError) as e:
            raise LLMError(f"API 返回格式异常: {str(data)[:200]}") from e

    # ---------------- ollama ----------------
    def _chat_ollama(self, messages: list[dict]) -> str:
        url = f"{(self.cfg.base_url or DEFAULT_OLLAMA_URL).rstrip('/')}/api/chat"
        payload = json.dumps(
            {
                "model": self.cfg.model,
                "messages": messages,
                "stream": False,
                "options": {"num_ctx": self.cfg.n_ctx},
                "keep_alive": "30m",
            }
        ).encode("utf-8")
        data = _post_json(url, payload, {"Content-Type": "application/json"}, timeout=300)
        try:
            return data["message"]["content"]
        except (KeyError, TypeError) as e:
            raise LLMError(f"Ollama 返回格式异常: {str(data)[:200]}") from e

    # ---------------- gguf ----------------
    def _load_gguf(self) -> None:
        try:
            from llama_cpp import Llama  # 延迟导入，未安装不影响 api/ollama
        except ImportError as e:
            raise LLMError("未安装 llama-cpp-python，请先执行: pip install llama-cpp-python") from e
        try:
            self._gguf = Llama(
                model_path=self.cfg.gguf_path, n_ctx=self.cfg.n_ctx, verbose=False
            )
        except Exception as e:
            raise LLMError(f"GGUF 模型加载失败: {e}") from e

    def _chat_gguf(self, messages: list[dict]) -> str:
        if self._gguf is None:
            raise LLMError("GGUF 模型尚未加载，请检查配置中的 gguf_path 是否有效。")
        out = self._gguf.create_chat_completion(messages=messages)
        try:
            return out["choices"][0]["message"]["content"]
        except (KeyError, IndexError, TypeError) as e:
            raise LLMError(f"GGUF 返回格式异常: {str(out)[:200]}") from e


def _normalize_messages(messages: Iterable[dict | Any]) -> list[dict]:
    out = []
    for m in messages:
        if isinstance(m, dict):
            out.append({"role": m["role"], "content": m["content"]})
        else:
            out.append({"role": m.role, "content": m.content})
    return out


def _get_json(url: str, headers: dict | None = None, timeout: float = 10) -> Any:
    req = urllib.request.Request(url, headers=headers or {})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            body = resp.read()
        return json.loads(body.decode("utf-8"))
    except urllib.error.HTTPError as e:
        detail = e.read().decode("utf-8", errors="ignore")
        raise LLMError(f"HTTP {e.code}: {detail[:200]}") from e
    except LLMError:
        raise
    except Exception as e:
        raise LLMError(f"请求失败: {e}") from e


def _post_json(url: str, payload: bytes, headers: dict, timeout: float = 120) -> Any:
    req = urllib.request.Request(url, data=payload, headers=headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            body = resp.read()
    except urllib.error.HTTPError as e:
        detail = e.read().decode("utf-8", errors="ignore")
        raise LLMError(f"HTTP {e.code}: {detail[:300]}") from e
    except Exception as e:
        raise LLMError(f"请求失败: {e}") from e
    try:
        return json.loads(body.decode("utf-8"))
    except json.JSONDecodeError as e:
        raise LLMError(f"返回内容不是合法 JSON: {body[:200]!r}") from e


def list_ollama_models(base_url: str | None = None) -> list[str]:
    """列出本地 Ollama 已安装模型"""
    url = f"{(base_url or DEFAULT_OLLAMA_URL).rstrip('/')}/api/tags"
    data = _get_json(url, timeout=5)
    return [m["name"] for m in data.get("models", [])]


def test_connection(cfg: LLMConfig) -> ConnectionResult:
    """对一份配置做可用性测试：api/ollama 走 HTTP，gguf 走一次冷加载"""
    start = time.time()
    try:
        if cfg.type == "api":
            _get_json(f"{(cfg.api_url or '').rstrip('/')}/models",
                      {"Authorization": f"Bearer {cfg.api_key}"} if cfg.api_key else None,
                      timeout=10)
        elif cfg.type == "ollama":
            _get_json(f"{(cfg.base_url or DEFAULT_OLLAMA_URL).rstrip('/')}/api/tags", timeout=5)
        elif cfg.type == "gguf":
            LLMClient(cfg)  # 加载成功即视为可用，随后由 GC 释放
        else:
            raise LLMError(f"未知的配置类型: {cfg.type}")
    except LLMError as e:
        return ConnectionResult(ok=False, elapsed=None, detail=e.message)
    return ConnectionResult(ok=True, elapsed=round(time.time() - start, 2), detail="连接成功")
