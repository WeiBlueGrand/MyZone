# -*- coding: utf-8 -*-
"""配置文件仓库：保存 / 列出 / 激活 / 删除 LLM 配置，统一"配置是否可用"的判断。"""

from __future__ import annotations

import json
import re
import time
from pathlib import Path

from pydantic import ValidationError

from .config import Settings, get_settings
from .errors import ConfigError, NotFoundError
from .llm import test_connection
from .models import LLMConfig

_SAFE_NAME = re.compile(r"^[A-Za-z0-9_.\-]+\.json$")


def _safe_filename(filename: str) -> str:
    if not _SAFE_NAME.match(filename or ""):
        raise ConfigError(f"非法的配置文件名: {filename!r}")
    return filename


class ConfigStore:
    def __init__(self, settings: Settings | None = None):
        self.settings = settings or get_settings()

    @property
    def dir(self) -> Path:
        return self.settings.config_dir

    @property
    def active_path(self) -> Path:
        return self.settings.active_config_path

    # ---------------- 读取 ----------------
    def load_file(self, filename: str) -> LLMConfig:
        filename = _safe_filename(filename)
        path = self.dir / filename
        if not path.is_file():
            raise NotFoundError(f"配置不存在: {filename}")
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as e:
            raise ConfigError(f"配置不是合法 JSON: {filename} ({e})") from e
        try:
            return LLMConfig.model_validate(data)
        except ValidationError as e:
            raise ConfigError(f"配置字段不合法: {e.errors()[0].get('msg', e)}") from e

    def list_saved(self) -> list[tuple[str, LLMConfig]]:
        """所有能读出来的配置；坏文件跳过，避免一条坏数据拖垮整个列表"""
        out: list[tuple[str, LLMConfig]] = []
        if not self.dir.is_dir():
            return out
        for path in sorted(self.dir.glob("*.json")):
            try:
                out.append((path.name, self.load_file(path.name)))
            except ConfigError:
                continue
        return out

    def active_status(self) -> tuple[bool, str]:
        """配置是否可用（CLI 菜单与 API /health 共用这一套口径）"""
        if not self.active_path.is_file():
            return False, "尚未激活任何 LLM 配置，请先连接或导入一份配置。"
        try:
            self.get_active()
        except ConfigError as e:
            return False, e.message
        return True, ""

    def get_active(self) -> LLMConfig:
        if not self.active_path.is_file():
            raise ConfigError("没有激活的 LLM 配置，请先在 LLM 配置中连接一份配置。")
        return self.load_file(self.active_path.name)

    # ---------------- 写入 ----------------
    def save(self, cfg: LLMConfig, filename: str | None = None) -> str:
        filename = filename or f"config_{time.strftime('%Y%m%d_%H%M%S')}.json"
        filename = _safe_filename(filename)
        self.dir.mkdir(parents=True, exist_ok=True)
        (self.dir / filename).write_text(
            json.dumps(cfg.model_dump(), ensure_ascii=False, indent=2), encoding="utf-8"
        )
        return filename

    def activate(self, cfg: LLMConfig) -> str:
        return self.save(cfg, "active_config.json")

    def delete(self, filename: str) -> None:
        filename = _safe_filename(filename)
        path = self.dir / filename
        if not path.is_file():
            raise NotFoundError(f"配置不存在: {filename}")
        path.unlink()

    def connect(self, filename: str, test: bool = True) -> tuple[bool, str]:
        """连接历史配置：先测试可行性，成功才设为激活；失败保留原文件"""
        cfg = self.load_file(filename)
        if test:
            result = test_connection(cfg)
            if not result.ok:
                return False, f"该配置当前无法连接（{result.detail}），已保留原文件。"
        self.activate(cfg)
        return True, "已激活该配置。"
