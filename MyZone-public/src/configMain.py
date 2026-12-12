# -*- coding: utf-8 -*-
"""
configMain.py — CLI 配置界面
=============================
底层全部换成 myzone.configstore / myzone.llm：
配置的校验、保存、激活、"能否连接"的判断都只有一份实现，
FastAPI 的 /api/config 系列接口调用的是同一批函数。
"""

import json

from myzone.config import DEFAULT_N_CTX
from myzone.configstore import ConfigStore
from myzone.errors import MyZoneError
from myzone.llm import list_ollama_models, test_connection
from myzone.models import LLMConfig


# ==================== 已保存配置 ====================
def show_saved_configs() -> None:
    files = ConfigStore().list_saved()
    if not files:
        print("\n(暂无已保存配置)")
        return
    for name, cfg in files:
        print(f"\n[{name}]")
        print(json.dumps(cfg.public_dict(), ensure_ascii=False, indent=2))


def delete_saved_config() -> None:
    store = ConfigStore()
    names = [name for name, _ in store.list_saved() if name != "active_config.json"]
    if not names:
        print("没有可删除的配置。")
        return
    print("\n可删除的配置:")
    for i, name in enumerate(names, 1):
        print(f"{i}. {name}")
    idx = input("请输入要删除的编号 (0 取消): ").strip()
    if idx == "0":
        return
    if not idx.isdigit() or not (1 <= int(idx) <= len(names)):
        print("无效选择。")
        return
    store.delete(names[int(idx) - 1])
    print(f"已删除: {names[int(idx) - 1]}")


def connect_saved_config() -> None:
    store = ConfigStore()
    names = [name for name, _ in store.list_saved() if name != "active_config.json"]
    if not names:
        print("没有已保存的配置。")
        return
    print("\n已保存配置:")
    for i, name in enumerate(names, 1):
        print(f"{i}. {name}")
    idx = input("请选择要连接的编号: ").strip()
    if not idx.isdigit() or not (1 <= int(idx) <= len(names)):
        print("无效选择。")
        return
    print("正在测试连接...")
    ok, message = store.connect(names[int(idx) - 1])
    print(message)
    if not ok:
        print("该配置当前无法连接，已保留，请检查服务是否开启或网络状况。")


# ==================== 导入 ====================
def import_from_local() -> None:
    print("\n----- 本地导入 -----")
    print("1. Ollama（选择本地已安装的模型）")
    print("2. GGUF 文件直连")
    print("0. 返回")
    choice = input("请输入数字: ").strip()
    if choice == "1":
        import_ollama()
    elif choice == "2":
        import_gguf()


def import_ollama() -> None:
    try:
        models = list_ollama_models()
    except MyZoneError as e:
        print(f"无法连接 Ollama（{e.message}），请先执行 ollama serve。")
        return
    if not models:
        print("Ollama 下没有已安装的模型，请先 ollama pull。")
        return
    print("\n可用模型:")
    for i, name in enumerate(models, 1):
        print(f"{i}. {name}")
    idx = input("请选择模型编号: ").strip()
    if not idx.isdigit() or not (1 <= int(idx) <= len(models)):
        print("无效选择。")
        return
    cfg = LLMConfig(type="ollama", model=models[int(idx) - 1])
    print(f"配置已保存: config/{ConfigStore().save(cfg)}")


def import_gguf() -> None:
    path = input("请输入 GGUF 文件路径: ").strip().strip('"')
    try:
        cfg = LLMConfig(type="gguf", gguf_path=path, n_ctx=DEFAULT_N_CTX)
    except ValueError as e:
        print(f"配置未保存: {e}")
        return
    print("正在加载 GGUF 模型（大模型可能需要较长时间）...")
    result = test_connection(cfg)
    if not result.ok:
        print(f"加载失败（{result.detail}），配置未保存。")
        return
    print(f"模型加载成功！耗时 {result.elapsed} 秒")
    print(f"配置已保存: config/{ConfigStore().save(cfg)}")


def import_from_api() -> None:
    api_url = input("请输入 API 地址 (如 https://api.openai.com/v1): ").strip()
    api_key = input("请输入 API Key: ").strip()
    model_name = input("请输入模型名 (如 deepseek-chat / glm-4-flash): ").strip()
    try:
        cfg = LLMConfig(type="api", api_url=api_url, api_key=api_key, model=model_name)
    except ValueError as e:
        print(f"配置未保存: {e}")
        return
    print("正在测试连接...")
    result = test_connection(cfg)
    if not result.ok:
        print(f"连接失败：{result.detail}，配置未保存。")
        return
    print(f"连接成功！耗时 {result.elapsed} 秒")
    print(f"配置已保存: config/{ConfigStore().save(cfg)}")


# ==================== 模块入口 ====================
def run() -> None:
    show_saved_configs()
    while True:
        print("\n----- LLM 配置 -----")
        print("1. 已保存配置（连接 / 删除）")
        print("2. 本地导入（Ollama / GGUF）")
        print("3. API 导入")
        print("0. 返回主菜单")
        choice = input("请输入数字: ").strip()
        if choice == "1":
            print("\n1. 连接配置\n2. 删除配置\n0. 返回")
            sub = input("请输入数字: ").strip()
            if sub == "1":
                connect_saved_config()
            elif sub == "2":
                delete_saved_config()
        elif choice == "2":
            import_from_local()
        elif choice == "3":
            import_from_api()
        elif choice == "0":
            break
        else:
            print("无效输入，请重新选择。")
