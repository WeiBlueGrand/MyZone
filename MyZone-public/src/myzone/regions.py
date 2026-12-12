# -*- coding: utf-8 -*-
"""
区域（世界）：一个区域 = 玩家全部的数据（config / characters / stories / worldviews / community / manuscripts）。

为什么要这东西：所有玩法都只在自己的区域里读写，切区域后内存里的会话也要清掉，
否则会出现"A 世界的角色出现在 B 世界的对话里"这种越界。

区域库结构：
    data/regions.json                区域清单 + 当前区域 + 各区域是否通过成年认证
    data/regions.json.bak            上一次清单的备份（清单写坏时的救命稻草）
    data/regions/<区域名>/            该区域的数据目录
    data/regions/.trash/<时间>__<名>/  删除的区域放这儿，可以恢复

三条规矩：
1. 导出不带模型配置（里面有 API Key，分享区域不能顺带把密钥送出去）。
2. 删除 = 移进 .trash，不是 rmtree；恢复时认证状态重置（删了再恢复不能绕过解锁）。
3. 清单坏了要能自己爬起来：先试 .bak，再按目录重建，绝不因为一个坏 JSON 让所有区域消失。
"""

from __future__ import annotations

import io
import json
import os
import re
import shutil
import time
import uuid
import zipfile
from datetime import datetime, timezone
from pathlib import Path

from .config import (
    DEFAULT_REGION,
    REGION_SUBDIRS,
    Settings,
    get_settings,
    region_index_path,
)
from .errors import ConfigError, ConflictError, NotFoundError
from .textutil import safe_filename

INDEX_VERSION = 1
MAX_IMPORT_BYTES = 200 * 1024 * 1024   # 导入包上限 200MB，防止一个 zip 撑爆磁盘
_REGION_META = "region.json"
_TRASH_DIR = ".trash"
_TRASH_SEP = "__"                      # safe_filename 会把连续下划线压成一个，所以 __ 不会出现在区域名里
_TRASH_ID = re.compile(r"^\d{8}-\d{6}" + _TRASH_SEP + r"[^\\/]+$")


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _stamp() -> str:
    return datetime.now().strftime("%Y%m%d-%H%M%S")


_RENAME_RETRY = 3          # 杀毒 / 索引服务常常只锁住几十毫秒，重试一下基本能过


def _busy(action: str, path: Path) -> ConflictError:
    """把 Windows 的占用 / 权限错误翻成人话：前端该看到 409 + 可执行建议，而不是 500 和一堆栈"""
    return ConflictError(
        f"{action}失败：「{path.name}」正被别的程序占用。"
        "关掉可能占用它的程序（预览窗口、云同步、杀毒或索引服务、另一个 MyZone 窗口）后再试。"
    )


def _rename_dir(source: Path, target: Path) -> None:
    """同盘改名：原子、可回滚。

    **不要**改成 shutil.move / copytree+rmtree：改名失败时它会退化成「先复制、再删源」，
    复制不完整照样删源，玩家的角色卡就真没了（0.7.4 之前的删除就是这么把数据弄丢的）。
    """
    last: OSError | None = None
    for i in range(_RENAME_RETRY):
        try:
            os.rename(source, target)
            return
        except OSError as e:
            last = e
            time.sleep(0.2 * (i + 1))
    raise _busy("移动区域目录", source) from last


def _scan_ok(path: Path) -> bool:
    """目录能不能读：Windows 上被挂成"删除挂起"或被人独占时会 Access Denied"""
    try:
        with os.scandir(path) as it:
            next(it, None)
        return True
    except OSError:
        return False


def _validate_region_name(name: str) -> str:
    """区域名就是目录名：洗一遍，再挡掉几个保留字"""
    text = safe_filename(name, 40)
    if not text:
        raise ConfigError("区域名不能为空")
    if text in (".", "..") or text.lower() in ("regions", "regions.json", _REGION_META):
        raise ConfigError(f"这个区域名不能用: {text}")
    if text.startswith("."):
        raise ConfigError("区域名不能以点开头")
    return text


class RegionStore:
    """区域清单与区域目录的读写（不负责切内存状态，那是服务层的事）"""

    def __init__(self, settings: Settings | None = None):
        self.settings = settings or get_settings()

    # ---------------- 索引 ----------------
    @property
    def index_path(self) -> Path:
        return region_index_path(self.settings.home)

    @property
    def backup_path(self) -> Path:
        return Path(str(self.index_path) + ".bak")

    @property
    def trash_root(self) -> Path:
        return self.settings.regions_root / _TRASH_DIR

    def _blank_index(self) -> dict:
        return {"版本": INDEX_VERSION, "当前区域": DEFAULT_REGION, "区域": {}}

    @staticmethod
    def _normalize(data) -> dict:
        if not isinstance(data, dict):
            raise ConfigError("区域清单格式不对，应该是 JSON 对象")
        data.setdefault("版本", INDEX_VERSION)
        data.setdefault("当前区域", DEFAULT_REGION)
        data.setdefault("区域", {})
        if not isinstance(data["区域"], dict):
            data["区域"] = {}
        return data

    def read_index(self) -> dict:
        """严格读：文件不在就给空清单，文件坏了就抛错（自愈逻辑在 ensure 里）"""
        path = self.index_path
        if not path.is_file():
            return self._blank_index()
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as e:
            raise ConfigError(f"区域清单读不出来（{path.name}）：{e}") from e
        return self._normalize(data)

    def write_index(self, index: dict) -> None:
        """原子写 + 留一份 .bak：写一半断电也不会把清单写成半截"""
        self.settings.home.mkdir(parents=True, exist_ok=True)
        index = self._normalize(index)
        if self.index_path.is_file() and self._json_ok(self.index_path):
            try:
                shutil.copy2(self.index_path, self.backup_path)
            except OSError:
                pass
        tmp = self.settings.home / ".regions.json.tmp"
        tmp.write_text(json.dumps(index, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(tmp, self.index_path)

    @staticmethod
    def _json_ok(path: Path) -> bool:
        try:
            json.loads(path.read_text(encoding="utf-8"))
            return True
        except (OSError, json.JSONDecodeError):
            return False

    def _from_backup(self) -> dict | None:
        if not self.backup_path.is_file():
            return None
        try:
            return self._normalize(json.loads(self.backup_path.read_text(encoding="utf-8")))
        except (OSError, json.JSONDecodeError, ConfigError):
            return None

    def _rebuild_from_dirs(self) -> dict:
        """清单彻底没了/坏了：把坏文件留档，按磁盘上的目录重建清单"""
        if self.index_path.is_file():
            bad = self.index_path.with_name(f"{self.index_path.name}.bad-{_stamp()}")
            try:
                os.replace(self.index_path, bad)
            except OSError:
                pass
        index = self._blank_index()
        if self.settings.regions_root.is_dir():
            for path in sorted(self.settings.regions_root.iterdir()):
                if path.is_dir() and not path.name.startswith("."):
                    index["区域"][path.name] = self._new_meta()
        index["区域"].setdefault(DEFAULT_REGION, self._new_meta())
        self.write_index(index)
        return index

    def _load_or_recover(self) -> dict:
        try:
            return self.read_index()
        except ConfigError:
            return self._from_backup() or self._rebuild_from_dirs()

    def ensure(self) -> dict:
        """第一次访问时补齐：清单落盘、默认区域目录存在并被登记、磁盘上多出来的目录补登"""
        index = self._load_or_recover()
        changed = not self.index_path.is_file()

        default_dir = self.settings.regions_root / DEFAULT_REGION
        default_dir.mkdir(parents=True, exist_ok=True)
        if DEFAULT_REGION not in index["区域"]:
            index["区域"][DEFAULT_REGION] = self._new_meta()
            changed = True

        # 磁盘上有目录但没登记的（手动拷进来的）补登；.trash / .import-* 这类点开头的跳过
        if self.settings.regions_root.is_dir():
            for path in sorted(self.settings.regions_root.iterdir()):
                if not path.is_dir() or path.name.startswith("."):
                    continue
                if path.name not in index["区域"]:
                    index["区域"][path.name] = self._new_meta()
                    changed = True

        # 当前区域指向一个已经不存在的目录：退到默认区域
        if index["当前区域"] not in index["区域"]:
            index["当前区域"] = DEFAULT_REGION
            changed = True

        if changed:
            self.write_index(index)
        return index

    @staticmethod
    def _new_meta(adult: bool = False) -> dict:
        stamp = _now()
        return {"创建时间": stamp, "更新时间": stamp, "成年认证": adult}

    # ---------------- 查询 ----------------
    def path_of(self, name: str) -> Path:
        return self.settings.regions_root / _validate_region_name(name)

    def counts(self, name: str) -> dict:
        base = self.path_of(name)

        def n(sub: str, suffix: str) -> int:
            d = base / sub
            if not d.is_dir():
                return 0
            try:
                return len(list(d.glob(f"*{suffix}")))
            except OSError:
                return 0            # 目录被占用 / 删除挂起：当 0 处理，别让整个列表 500

        return {
            "characters": n("characters", ".json"),
            "stories": n("stories", ".json"),
            "worldviews": n("worldviews", ".json"),
            "manuscripts": n("manuscripts", ".json"),
            "has_config": (base / "config" / "active_config.json").is_file(),
            "readable": self._readable(base),
        }

    def _readable(self, base: Path) -> bool:
        """数据子目录是否都能读。false 表示目录被占用或处于删除挂起，
        面板会提示"目录不可读"，而不是让人以为数据被清空了。"""
        if not base.is_dir():
            return False
        subs = [base / sub for sub in REGION_SUBDIRS if (base / sub).is_dir()]
        return all(_scan_ok(sub) for sub in subs) if subs else _scan_ok(base)

    def list_regions(self) -> list[dict]:
        index = self.ensure()
        current = index["当前区域"]
        out = []
        for name, meta in index["区域"].items():
            if not self.path_of(name).is_dir():
                continue
            out.append(
                {
                    "name": name,
                    "current": name == current,
                    "adult": bool(meta.get("成年认证")),
                    "created_at": meta.get("创建时间", ""),
                    "updated_at": meta.get("更新时间", ""),
                    "counts": self.counts(name),
                }
            )
        out.sort(key=lambda item: (not item["current"], item["created_at"]))
        return out

    def adult_of(self, name: str) -> bool:
        try:
            index = self.ensure()
        except ConfigError:
            return False
        meta = index["区域"].get(name) or {}
        return bool(meta.get("成年认证"))

    # ---------------- 增删改 ----------------
    def create(self, name: str, inherit_config: bool = False) -> dict:
        """新建区域；inherit_config=True 时把当前区域的模型配置复制过去（省得重配）"""
        clean = _validate_region_name(name)
        index = self.ensure()
        if clean in index["区域"] or self.path_of(clean).exists():
            raise ConflictError(f"区域已存在: {clean}")
        path = self.path_of(clean)
        for sub in REGION_SUBDIRS:
            (path / sub).mkdir(parents=True, exist_ok=True)

        if inherit_config:
            src = self.settings.config_dir
            if src.is_dir():
                for item in src.glob("*.json"):
                    try:
                        shutil.copy2(item, path / "config" / item.name)
                    except OSError:
                        pass

        index["区域"][clean] = self._new_meta()
        self.write_index(index)
        return {"name": clean, "current": False, "adult": False, "counts": self.counts(clean)}

    def set_adult(self, name: str, adult: bool) -> None:
        index = self.ensure()
        if name not in index["区域"]:
            raise NotFoundError(f"区域不存在: {name}")
        index["区域"][name]["成年认证"] = bool(adult)
        index["区域"][name]["更新时间"] = _now()
        self.write_index(index)

    def touch(self, name: str) -> None:
        index = self.ensure()
        if name in index["区域"]:
            index["区域"][name]["更新时间"] = _now()
            self.write_index(index)

    def mark_current(self, name: str) -> dict:
        index = self.ensure()
        if name not in index["区域"]:
            raise NotFoundError(f"区域不存在: {name}")
        index["当前区域"] = name
        self.write_index(index)
        return index

    def delete(self, name: str) -> dict:
        """删除 = 把目录整体改名进 .trash。只改名，不复制、不删内容。

        改不动（目录被别的程序占着）就抛 409，区域原样留在磁盘上——
        宁可删不掉，也不能出现"接口报错但文件已经少了"的情况。
        """
        clean = _validate_region_name(name)
        index = self.ensure()
        if index["当前区域"] == clean:
            raise ConfigError("不能删除正在使用的区域；先切到别的区域再删。")
        if clean not in index["区域"] and not self.path_of(clean).is_dir():
            raise NotFoundError(f"区域不存在: {clean}")

        item = f"{_stamp()}{_TRASH_SEP}{clean}"
        source = self.path_of(clean)
        if source.is_dir():
            self.trash_root.mkdir(parents=True, exist_ok=True)
            target = self.trash_root / item
            suffix = 2
            while target.exists():
                target = self.trash_root / f"{item}-{suffix}"
                suffix += 1
            _rename_dir(source, target)
            item = target.name

        index["区域"].pop(clean, None)
        self.write_index(index)
        return {"deleted": clean, "trash_id": item}

    # ---------------- 回收站 ----------------
    def _trash_path(self, item: str) -> Path:
        if not _TRASH_ID.match(item or ""):
            raise ConfigError("回收站条目不合法")
        path = self.trash_root / item
        try:
            path.resolve().relative_to(self.trash_root.resolve())
        except ValueError as e:
            raise ConfigError("回收站条目不合法") from e
        if not path.is_dir():
            raise NotFoundError(f"回收站里没有这一项: {item}")
        return path

    def _original_name(self, item: str) -> str:
        _, _, name = item.partition(_TRASH_SEP)
        return name or item

    def list_trash(self) -> list[dict]:
        root = self.trash_root
        if not root.is_dir():
            return []
        out = []
        for path in sorted(root.iterdir(), reverse=True):
            if not path.is_dir() or not _TRASH_ID.match(path.name):
                continue
            stamp = path.name[:15]
            out.append(
                {
                    "id": path.name,
                    "name": self._original_name(path.name),
                    "deleted_at": stamp,
                    "counts": {
                        "characters": len(list((path / "characters").glob("*.json"))),
                        "stories": len(list((path / "stories").glob("*.json"))),
                        "manuscripts": len(list((path / "manuscripts").glob("*.json"))),
                    },
                }
            )
        return out

    def restore(self, item: str) -> dict:
        dest_name = _validate_region_name(self._original_name(item))
        source = self._trash_path(item)
        index = self.ensure()
        clean = self._unique_name(dest_name, set(index["区域"]))
        target = self.path_of(clean)
        _rename_dir(source, target)          # 恢复同样只改名，绝不复制+删源
        index = self.ensure()
        index["区域"][clean] = self._new_meta(adult=False)   # 恢复不带着解锁状态回来
        self.write_index(index)
        return {"name": clean, "current": False, "adult": False, "counts": self.counts(clean)}

    def purge(self, item: str) -> dict:
        path = self._trash_path(item)
        last: OSError | None = None
        for i in range(_RENAME_RETRY):
            try:
                shutil.rmtree(path)
                return {"purged": item}
            except OSError as e:
                last = e
                time.sleep(0.2 * (i + 1))
        raise _busy("彻底删除", path) from last

    # ---------------- 导出 / 导入 ----------------
    def export_zip(self, name: str) -> tuple[str, bytes]:
        clean = _validate_region_name(name)
        base = self.path_of(clean)
        if not base.is_dir():
            raise NotFoundError(f"区域不存在: {clean}")
        meta = {
            "版本": INDEX_VERSION,
            "名称": clean,
            "导出时间": _now(),
            "说明": "模型配置（含 API Key）不随包导出；导入后请重新配置模型。导入会重置成年认证状态。",
        }
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
            zf.writestr(_REGION_META, json.dumps(meta, ensure_ascii=False, indent=2))
            for file in sorted(base.rglob("*")):
                if not file.is_file():
                    continue
                rel = file.relative_to(base)
                if rel.parts and rel.parts[0] == "config":
                    continue          # 密钥不外带
                zf.write(file, rel.as_posix())
        return f"{clean}.zip", buf.getvalue()

    def _unique_name(self, name: str, taken: set[str]) -> str:
        base = name or "导入区域"
        if base not in taken and not self.path_of(base).exists():
            return base
        for i in range(2, 100):
            candidate = f"{base}-{i}"
            if candidate not in taken and not self.path_of(candidate).exists():
                return candidate
        return f"{base}-{uuid.uuid4().hex[:4]}"

    def import_zip(self, data: bytes, name: str = "") -> dict:
        if not data:
            raise ConfigError("导入包是空的")
        if len(data) > MAX_IMPORT_BYTES:
            raise ConfigError("导入包太大（上限 200MB）")
        try:
            zf = zipfile.ZipFile(io.BytesIO(data))
        except zipfile.BadZipFile as e:
            raise ConfigError("这不是一个合法的 zip 文件") from e

        with zf:
            infos = zf.infolist()
            if not infos:
                raise ConfigError("导入包里什么都没有")
            for info in infos:
                normalized = info.filename.replace("\\", "/")
                if normalized.startswith("/") or ":" in normalized.split("/")[0]:
                    raise ConfigError(f"导入包里有绝对路径，拒绝导入: {info.filename}")
                if ".." in normalized.split("/"):
                    raise ConfigError(f"导入包里有越界路径，拒绝导入: {info.filename}")

            original = ""
            if _REGION_META in zf.namelist():
                try:
                    meta = json.loads(zf.read(_REGION_META).decode("utf-8"))
                    original = str(meta.get("名称") or "")
                except (json.JSONDecodeError, UnicodeDecodeError):
                    original = ""

            index = self.ensure()
            clean = self._unique_name(_validate_region_name(name or original), set(index["区域"]))
            target = self.path_of(clean)

            staging = self.settings.regions_root / f".import-{uuid.uuid4().hex[:8]}"
            staging.mkdir(parents=True, exist_ok=True)
            try:
                for info in infos:
                    rel = info.filename.replace("\\", "/")
                    if rel.rstrip("/") == _REGION_META:
                        continue
                    # 旧版本的导出包里可能带着密钥：一律不收
                    if rel.startswith("config/") and rel.lower().endswith(".json"):
                        continue
                    zf.extract(info, staging)
                for sub in REGION_SUBDIRS:
                    (staging / sub).mkdir(parents=True, exist_ok=True)
                staging.rename(target)
            except Exception as e:
                shutil.rmtree(staging, ignore_errors=True)
                raise ConfigError(f"导入失败: {e}") from e

            index = self.ensure()
            # 认证状态一律重置：别人给的包不能自带解锁
            index["区域"][clean] = self._new_meta(adult=False)
            self.write_index(index)
            return {"name": clean, "current": False, "adult": False, "counts": self.counts(clean)}

    def duplicate(self, name: str, new_name: str = "") -> dict:
        """以现有区域为底子新建一个（可选功能，测试与面板都用得上）"""
        src = self.path_of(name)
        if not src.is_dir():
            raise NotFoundError(f"区域不存在: {name}")
        index = self.ensure()
        clean = self._unique_name(_validate_region_name(new_name or f"{name}-副本"), set(index["区域"]))
        shutil.copytree(src, self.path_of(clean))
        index["区域"][clean] = self._new_meta(adult=False)
        self.write_index(index)
        return {"name": clean, "current": False, "adult": False, "counts": self.counts(clean)}
