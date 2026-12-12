# -*- coding: utf-8 -*-
"""配置接口：列出 / 测试 / 保存 / 激活 / 删除，密钥统一脱敏输出。"""

from fastapi import APIRouter, Depends, Query

from api.deps import Services, get_services
from myzone.errors import ConfigError, NotFoundError
from myzone.llm import list_ollama_models, test_connection
from myzone.models import LLMConfig

router = APIRouter(prefix="/api/config", tags=["config"])


@router.get("", summary="列出已保存配置（api_key 脱敏）")
def list_configs(services: Services = Depends(get_services)):
    active_name = "active_config.json" if services.config.active_path.is_file() else None
    files = [
        {"file": name, "active": name == active_name, "config": cfg.public_dict()}
        for name, cfg in services.config.list_saved()
    ]
    available, reason = services.config.active_status()
    return {"available": available, "reason": reason, "files": files}


@router.get("/status", summary="当前激活配置是否可用")
def config_status(services: Services = Depends(get_services)):
    available, reason = services.config.active_status()
    return {"available": available, "reason": reason}


@router.get("/active", summary="读取当前激活配置")
def get_active(services: Services = Depends(get_services)):
    try:
        cfg = services.config.get_active()
    except ConfigError as e:
        raise NotFoundError(e.message) from e
    return {"file": "active_config.json", "config": cfg.public_dict()}


@router.post("/test", summary="测试一份配置能否连通，不落盘")
def test_config(cfg: LLMConfig):
    result = test_connection(cfg)
    return {"ok": result.ok, "elapsed": result.elapsed, "detail": result.detail}


@router.post("", status_code=201, summary="保存配置（可选先测试、可选设为激活）")
def save_config(
    cfg: LLMConfig,
    test: bool = Query(True, description="保存前先测试连通性"),
    activate: bool = Query(True, description="保存后立即设为激活配置"),
    services: Services = Depends(get_services),
):
    result = None
    if test:
        result = test_connection(cfg)
        if not result.ok:
            raise ConfigError(f"配置无法连通：{result.detail}")
    filename = services.config.save(cfg)
    if activate:
        services.config.activate(cfg)
        services.reset_clients()
    return {"file": filename, "activated": activate, "test": None if result is None else result.__dict__}


@router.post("/activate/{filename}", summary="先测试再激活一份历史配置")
def activate_config(
    filename: str,
    test: bool = Query(True, description="激活前先测试连通性"),
    services: Services = Depends(get_services),
):
    ok, message = services.config.connect(filename, test=test)
    if not ok:
        raise ConfigError(message)
    services.reset_clients()
    return {"file": filename, "activated": True, "message": message}


@router.get("/ollama/models", summary="列出本地 Ollama 模型")
def ollama_models(base_url: str | None = Query(None, description="默认 http://localhost:11434")):
    return {"models": list_ollama_models(base_url)}


@router.delete("/{filename}", summary="删除一份配置")
def delete_config(filename: str, services: Services = Depends(get_services)):
    services.config.delete(filename)
    if filename == "active_config.json":
        services.reset_clients()
    return {"deleted": filename}
