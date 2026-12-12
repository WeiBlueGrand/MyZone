# -*- coding: utf-8 -*-
"""
路径与运行参数。

三层结构：

    data/                          ← 区域库根（MYZONE_HOME 可整体搬走）
    ├─ regions.json                ← 有哪些区域、当前在哪个、各区域是否通过成年认证
    └─ regions/
       ├─ 默认区域/                 ← 一个区域 = 玩家全部的 data
       │  ├─ config/ characters/ stories/ worldviews/ community/ manuscripts/
       └─ 第二个世界/ ...

代码、模板、数据分开放：src/ 是代码，prompts/ 是模板（跟代码一起走），data/ 是玩家数据。
区域切换只换 Settings.root，各服务继续用同一个 Settings 实例，路径属性自动跟着走。
"""

from __future__ import annotations

import json
import os
import shutil
from pathlib import Path

# 项目根目录：myzone/config.py -> myzone -> src -> 项目根
PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
DEFAULT_HOME_DIR = PROJECT_ROOT / "data"
DEFAULT_PROMPTS_DIR = PROJECT_ROOT / "prompts"

DEFAULT_OLLAMA_URL = "http://localhost:11434"
DEFAULT_N_CTX = 4096

REGIONS_DIRNAME = "regions"
REGION_INDEX_NAME = "regions.json"
DEFAULT_REGION = "默认区域"

# 一个区域里有哪些数据目录（也是从老版本迁移时要搬走的目录）
REGION_SUBDIRS = (
    "config",
    "characters",
    "stories",
    "worldviews",
    "community",
    "manuscripts",
)


def region_index_path(home: Path) -> Path:
    return home / REGION_INDEX_NAME


def read_active_region(home: Path) -> str:
    """从 regions.json 读当前区域；文件缺失或坏了都退回默认区域，不让启动失败"""
    path = region_index_path(home)
    if not path.is_file():
        return DEFAULT_REGION
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return DEFAULT_REGION
    name = data.get("当前区域") if isinstance(data, dict) else None
    return name if isinstance(name, str) and name.strip() else DEFAULT_REGION


def migrate_legacy_layout(home: Path) -> bool:
    """
    0.6 之前数据直接摊在 data/ 下（data/characters 等）。
    首次启动时把它们整体挪进 regions/默认区域/，老数据照常能用。
    返回是否真的搬过。
    """
    if (home / REGIONS_DIRNAME).exists():
        return False
    legacy = [home / name for name in REGION_SUBDIRS if (home / name).is_dir()]
    if not legacy:
        return False
    target = home / REGIONS_DIRNAME / DEFAULT_REGION
    target.mkdir(parents=True, exist_ok=True)
    for src in legacy:
        shutil.move(str(src), str(target / src.name))
    return True


class Settings:
    """
    数据目录：home 是区域库根，root 是当前区域的数据目录（可切换）。
    prompts_dir 与两者无关 —— 模板属于代码，不随数据搬家。
    """

    def __init__(
        self,
        root: str | os.PathLike | None = None,
        prompts_dir: str | os.PathLike | None = None,
    ):
        base = root if root is not None else os.environ.get("MYZONE_HOME")
        self.home = Path(base).expanduser().resolve() if base else DEFAULT_HOME_DIR

        prompts = prompts_dir or os.environ.get("MYZONE_PROMPTS") or DEFAULT_PROMPTS_DIR
        self._prompts_dir = Path(prompts).expanduser().resolve()

        migrate_legacy_layout(self.home)
        self.region = read_active_region(self.home)
        self._root = self.home / REGIONS_DIRNAME / self.region

    # ---------------- 路径 ----------------
    @property
    def root(self) -> Path:
        """当前区域的数据目录"""
        return self._root

    @property
    def regions_root(self) -> Path:
        return self.home / REGIONS_DIRNAME

    @property
    def index_path(self) -> Path:
        return region_index_path(self.home)

    @property
    def prompts_dir(self) -> Path:
        return self._prompts_dir

    @property
    def config_dir(self) -> Path:
        return self._root / "config"

    @property
    def characters_dir(self) -> Path:
        return self._root / "characters"

    @property
    def stories_dir(self) -> Path:
        return self._root / "stories"

    @property
    def worldviews_dir(self) -> Path:
        return self._root / "worldviews"

    @property
    def community_dir(self) -> Path:
        return self._root / "community"

    @property
    def manuscript_dir(self) -> Path:
        return self._root / "manuscripts"

    @property
    def active_config_path(self) -> Path:
        return self.config_dir / "active_config.json"

    # ---------------- 区域 ----------------
    def switch_to(self, region: str) -> None:
        """切到另一个区域：只改 root，调用方要自己清内存会话与客户端缓存"""
        self.region = region
        self._root = self.home / REGIONS_DIRNAME / region
        self.ensure_dirs()

    # ---------------- 目录 ----------------
    def ensure_dirs(self) -> None:
        """只建当前区域的数据目录；模板目录是代码的一部分，缺了要报错而不是建个空的"""
        for d in (
            self.config_dir,
            self.characters_dir,
            self.stories_dir,
            self.worldviews_dir,
            self.community_dir,
            self.manuscript_dir,
        ):
            d.mkdir(parents=True, exist_ok=True)

    def prompts_ready(self) -> bool:
        return self.prompts_dir.is_dir() and any(self.prompts_dir.glob("*.txt"))

    def __repr__(self) -> str:  # pragma: no cover - 调试用
        return f"Settings(home={self.home}, region={self.region}, prompts={self.prompts_dir})"


_settings: Settings | None = None


def get_settings() -> Settings:
    """获取全局 Settings（首次调用时初始化并创建当前区域的数据目录）"""
    global _settings
    if _settings is None:
        _settings = Settings()
        _settings.ensure_dirs()
    return _settings


def configure(
    root: str | os.PathLike | None = None,
    prompts_dir: str | os.PathLike | None = None,
) -> Settings:
    """替换全局 Settings（CLI 启动参数、测试隔离、切区域都用它）"""
    global _settings
    _settings = Settings(root, prompts_dir)
    _settings.ensure_dirs()
    return _settings
