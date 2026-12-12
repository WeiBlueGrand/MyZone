# -*- coding: utf-8 -*-
"""
chatSystem.py — CLI 对话界面
=============================
这里只剩终端交互：建会话、打印开场白、循环收发。
真正的提示词组装 / 模型调用 / 会话状态都在 myzone.chat.ChatService，
所以同样的对话也能通过 POST /api/chat/sessions 走一遍。
"""

from myzone.chat import ChatService
from myzone.errors import MyZoneError


def chat(role_name: str, who_first: str = "user") -> None:
    """
    role_name — 角色名（对应 characters 目录下的 json 文件名）
    who_first — "user" 拜访（用户先开口）/ "role" 应邀（角色先开口）
    """
    service = ChatService()
    mode = "invite" if who_first == "role" else "visit"
    try:
        session = service.create_session(role_name, mode)
    except MyZoneError as e:
        print(f"[无法开始对话: {e.message}]")
        return

    print(f"\n===== 与 {role_name} 的对话 =====")
    print("（输入 STOP 退出对话）\n")
    for msg in session.messages:
        if msg.role == "assistant":
            print(f"{role_name}: {msg.content}\n")

    while True:
        user_input = input("你: ").strip()
        if user_input == "STOP":
            print("对话结束。")
            break
        if not user_input:
            continue
        try:
            reply = service.send(session.id, user_input)
        except MyZoneError as e:
            print(f"[模型调用出错: {e.message}]")
            continue
        print(f"{role_name}: {reply.reply}\n")
