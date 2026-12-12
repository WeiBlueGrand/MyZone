# -*- coding: utf-8 -*-
"""
storySystem.py — 多元宇宙 · 故事书终端界面
=========================================
真正的提炼 / 提示词 / 会话都在 myzone.stories.StoryService，
这里只负责“选书、选人、旁白式收发”，与 HTTP 端走同一套实现。
"""

from myzone.errors import MyZoneError
from myzone.stories import StoryService


def open_story(name: str, character: str) -> None:
    service = StoryService()
    try:
        session = service.open_session(name, character)
    except MyZoneError as e:
        print(f"[无法进入故事: {e.message}]")
        return

    print(f"\n===== 《{name}》 · {character} =====")
    print("（输入 STOP 合上故事；你输入的是主角的语言和动作）\n")
    for msg in session.messages:
        if msg.role == "assistant":
            print(f"{msg.content}\n")

    while True:
        user_input = input("主角: ").strip()
        if user_input == "STOP":
            print("故事书已合上。")
            break
        if not user_input:
            continue
        print(f"主角：{user_input}")
        try:
            reply = service.send(session.id, user_input)
        except MyZoneError as e:
            print(f"[模型调用出错: {e.message}]")
            continue
        print(f"{reply.reply}\n")