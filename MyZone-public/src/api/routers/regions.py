# -*- coding: utf-8 -*-
"""
区域（世界）与内容门禁的接口。

- 区域：列出 / 新建 / 切换 / 删除 / 导出 / 导入
- 门禁：看当前状态 / 提交授权口令
- 搜索：只在当前区域内搜

切换区域会同时做三件事：写清单、改 Settings.root、清掉所有玩法在内存里的会话与草稿，
否则上一区域的内容会漏到下一区域。
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query, Request, Response

from api.deps import Services, get_services
from myzone import guardian
from myzone.errors import ConfigError
from myzone.regions import RegionStore
from myzone.search import search as run_search

router = APIRouter(prefix="/api", tags=["regions"])


def _region_payload(services: Services, extra: dict | None = None) -> dict:
    store = RegionStore(services.settings)
    data = {
        "home": str(services.settings.home),
        "current": services.settings.region,
        "regions": store.list_regions(),
    }
    if extra:
        data.update(extra)
    return data


@router.get("/regions", summary="区域列表与当前区域")
def list_regions(services: Services = Depends(get_services)):
    return _region_payload(services)


@router.post("/regions", status_code=201, summary="新建区域")
def create_region(payload: dict, services: Services = Depends(get_services)):
    payload = payload or {}
    store = RegionStore(services.settings)
    created = store.create(payload.get("name", ""), inherit_config=bool(payload.get("inherit_config")))
    return _region_payload(services, {"created": created["name"]})


@router.post("/regions/{name}/activate", summary="切换区域（会清空上一区域的内存会话）")
def activate_region(name: str, services: Services = Depends(get_services)):
    store = RegionStore(services.settings)
    index = store.mark_current(name)
    services.settings.switch_to(name)
    services.reset_all()
    guardian.reset_attempts()
    return _region_payload(services, {"activated": index["当前区域"]})


@router.delete("/regions/{name}", summary="删除区域（当前区域不能删；删掉的进回收站）")
def delete_region(name: str, services: Services = Depends(get_services)):
    store = RegionStore(services.settings)
    result = store.delete(name)
    return _region_payload(services, {"deleted": result["deleted"],
                                      "trash_id": result["trash_id"],
                                      "trash": store.list_trash()})


@router.get("/regions/trash", summary="回收站：最近删除的区域")
def list_trash(services: Services = Depends(get_services)):
    return {"trash": RegionStore(services.settings).list_trash()}


@router.post("/regions/trash/{item}/restore", summary="从回收站恢复区域（认证状态重置）")
def restore_trash(item: str, services: Services = Depends(get_services)):
    store = RegionStore(services.settings)
    restored = store.restore(item)
    return _region_payload(services, {"restored": restored["name"], "trash": store.list_trash()})


@router.delete("/regions/trash/{item}", summary="彻底删除回收站里的一项")
def purge_trash(item: str, services: Services = Depends(get_services)):
    RegionStore(services.settings).purge(item)
    return {"trash": RegionStore(services.settings).list_trash()}


@router.get("/regions/{name}/export", summary="导出区域为 zip")
def export_region(name: str, services: Services = Depends(get_services)):
    filename, blob = RegionStore(services.settings).export_zip(name)
    quoted = filename.encode("utf-8")
    # 中文文件名按 RFC 5987 走 filename*，避免浏览器把名字吃掉
    disposition = f"attachment; filename=\"region.zip\"; filename*=UTF-8''{''.join('%{:02X}'.format(b) for b in quoted)}"
    return Response(
        content=blob,
        media_type="application/zip",
        headers={"Content-Disposition": disposition},
    )


@router.post("/regions/import", summary="导入区域（请求体是 zip；认证状态会被重置）")
async def import_region(
    request: Request,
    name: str = Query("", description="留空则用包里的名字，重名自动加后缀"),
    services: Services = Depends(get_services),
):
    blob = await request.body()
    if not blob:
        raise ConfigError("导入包是空的")
    imported = RegionStore(services.settings).import_zip(blob, name)
    return _region_payload(services, {"imported": imported["name"]})


@router.get("/guardian", summary="当前区域的内容模式")
def guardian_status(services: Services = Depends(get_services)):
    return {
        "region": services.settings.region,
        "adult": guardian.is_adult(services.settings),
        "locked_seconds": guardian.locked_for(),
    }


@router.post("/guardian/verify", summary="提交授权口令解锁完整内容模式")
def guardian_verify(payload: dict, services: Services = Depends(get_services)):
    code = str((payload or {}).get("code", ""))
    try:
        ok = guardian.verify(code)
    except PermissionError as e:
        raise ConfigError(str(e)) from e
    if not ok:
        # 不对失败原因做任何提示，也不回显输入
        raise ConfigError("授权口令不正确")
    RegionStore(services.settings).set_adult(services.settings.region, True)
    return {"region": services.settings.region, "adult": True}


@router.get("/search", summary="在当前区域内搜索角色 / 故事 / 世界观 / 稿件")
def search(q: str = Query("", description="关键词"), limit: int = Query(8, ge=1, le=30),
           services: Services = Depends(get_services)):
    return run_search(services.settings, q, limit)
