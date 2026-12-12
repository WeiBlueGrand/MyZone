# -*- coding: utf-8 -*-
"""
mainBack.py — CLI 入口
=======================
只负责菜单与输入输出，所有业务逻辑都在 myzone 服务层里，
和 FastAPI 后端共用同一套实现。
"""

import os
import sys

# 将当前脚本所在目录加入 sys.path，保证 myzone / api 包可被导入
sys.path.append(os.path.dirname(os.path.abspath(__file__)))

import configMain
import playMain
from myzone.configstore import ConfigStore


def has_config() -> bool:
    """玩法模式是否可用：与 API /health 使用同一套判断（ConfigStore.active_status）"""
    return ConfigStore().active_status()[0]


def show_menu() -> None:
    print("\n" + "=" * 40)
    print("      你好，world")
    print("=" * 40)
    print("1. LLM 配置")
    if has_config():
        print("2. 玩法模式")
    print("0. 退出")
    print("=" * 40)


def main() -> None:
    while True:
        show_menu()
        choice = input("请输入数字: ").strip()
        if choice == "1":
            configMain.run()
        elif choice == "2" and has_config():
            playMain.run()
        elif choice == "0":
            print("再见！")
            break
        else:
            print("无效输入，请重新选择。")


if __name__ == "__main__":
    main()
