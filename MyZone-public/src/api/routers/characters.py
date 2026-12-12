# -*- coding: utf-8 -*-
"""角色接口。对外用英文字段（name/catchphrase/style/events），
磁盘文件仍是中文字段，两种写法都接受（populate_by_name）。"""

from fastapi import APIRouter, Depends

from api.deps import Services, get_services
from myzone.models import Character

router = APIRouter(prefix="/api/characters", tags=["characters"])


@router.get("", summary="列出所有角色名（附带内置角色名单）")
def list_characters(services: Services = Depends(get_services)):
    return {
        "characters": services.characters.list_names(),
        "builtin": services.characters.list_builtin(),
    }


@router.post("", status_code=201, summary="新建角色")
def create_character(
    role: Character,
    services: Services = Depends(get_services),
):
    created = services.characters.create(role)
    return created.model_dump(by_alias=False)


@router.get("/{name}", summary="读取角色卡")
def get_character(name: str, services: Services = Depends(get_services)):
    return services.characters.get(name).model_dump(by_alias=False)


@router.put("/{name}", summary="整卡覆盖保存")
def update_character(
    name: str,
    role: Character,
    services: Services = Depends(get_services),
):
    role.name = name
    saved = services.characters.save(role)
    return saved.model_dump(by_alias=False)


@router.delete("/{name}", summary="删除角色")
def delete_character(name: str, services: Services = Depends(get_services)):
    services.characters.delete(name)
    return {"deleted": name}
