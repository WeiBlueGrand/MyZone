# -*- coding: utf-8 -*-
"""角色库：一个角色一个 JSON（characters 目录），文件名即角色名。"""

from __future__ import annotations

import json
import os
from pathlib import Path

from .config import Settings, get_settings
from .errors import ConflictError, ConfigError, NotFoundError
from .models import Character

_BAD_CHARS = set('/\\:*?"<>|')


def validate_name(name: str) -> str:
    """角色名同时是文件名，必须挡住路径穿越和非法字符"""
    name = (name or "").strip()
    if not name:
        raise ConfigError("角色名不能为空")
    if name in (".", "..") or any(ch in _BAD_CHARS for ch in name) or any(ch in "\r\n\t" for ch in name):
        raise ConfigError(f"角色名包含非法字符: {name!r}")
    if len(name) > 64:
        raise ConfigError("角色名过长（最多 64 字符）")
    return name


class CharacterStore:
    def __init__(self, settings: Settings | None = None):
        self.settings = settings or get_settings()

    @property
    def root(self) -> Path:
        return self.settings.characters_dir

    def path_for(self, name: str) -> Path:
        return self.root / f"{validate_name(name)}.json"

    def list_names(self) -> list[str]:
        if not self.root.is_dir():
            return []
        return sorted(p.stem for p in self.root.glob("*.json"))

    def get(self, name: str) -> Character:
        path = self.path_for(name)
        if not path.is_file():
            raise NotFoundError(f"角色不存在: {name}")
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as e:
            raise ConfigError(f"角色文件不是合法 JSON: {path.name} ({e})") from e
        data.setdefault("name", name)
        return Character.model_validate(data)

    def create(self, role: Character) -> Character:
        role.name = validate_name(role.name)
        path = self.path_for(role.name)
        if path.exists():
            raise ConflictError(f"角色已存在: {role.name}")
        self.root.mkdir(parents=True, exist_ok=True)
        self._write(path, role)
        return role

    def save(self, role: Character) -> Character:
        """整卡覆盖（PUT /characters/{name}）；内置角色只允许改内容，不许把保护标记去掉"""
        role.name = validate_name(role.name)
        try:
            existing = self.get(role.name)
        except (NotFoundError, ConfigError):
            existing = None
        if existing is not None and existing.builtin:
            role.builtin = True
        self.root.mkdir(parents=True, exist_ok=True)
        self._write(self.path_for(role.name), role)
        return role

    def delete(self, name: str) -> None:
        path = self.path_for(name)
        if not path.is_file():
            raise NotFoundError(f"角色不存在: {name}")
        try:
            if self.get(name).builtin:
                raise ConflictError(f"「{name}」是内置角色，不能删除")
        except ConfigError:
            pass   # 文件坏了就允许删，否则用户没法自救
        os.remove(path)

    def list_builtin(self) -> list[str]:
        """内置角色名（面板据此隐藏删除按钮）"""
        out: list[str] = []
        for name in self.list_names():
            try:
                if self.get(name).builtin:
                    out.append(name)
            except ConfigError:
                continue
        return out

    @staticmethod
    def _write(path: Path, role: Character) -> None:
        path.write_text(
            json.dumps(role.to_disk(), ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
