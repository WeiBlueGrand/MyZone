# -*- coding: utf-8 -*-
"""
directorSystem.py — 多元宇宙 · 导演模式终端界面
================================================
世界观 CRUD、开幕、玩家操作 / action / free / cut 全部走 myzone.director.DirectorService，
与 HTTP 端共用同一套实现；这里只负责菜单与命令行交互。
"""

from myzone.director import DirectorService
from myzone.errors import MyZoneError

HELP = "命令：/action 角色名 让 TA 自己行动一次；/free 自由演绎；/cut 跳出自由演绎；/bye 落幕"


def list_worldviews(service: DirectorService | None = None) -> list[dict]:
    service = service or DirectorService()
    items = service.list_worldviews()
    if not items:
        print("(世界观书架是空的，先用「2. 新建世界观」写一个)")
        return []
    print("\n世界观书架:")
    for i, item in enumerate(items, 1):
        print(f"{i}. 《{item['name']}》{item['setting']}")
    return items


def create_worldview(service: DirectorService | None = None) -> None:
    service = service or DirectorService()
    name = input("世界观名字（可留空，自动取设定开头）: ").strip()
    print("世界设定（逐行输入，空行结束）:")
    lines: list[str] = []
    while True:
        line = input("  ")
        if not line.strip():
            break
        lines.append(line.strip())
    text = "\n".join(lines).strip()
    if not text:
        print("设定为空，已取消。")
        return
    tone = input("叙事基调（可留空）: ").strip()
    try:
        worldview = service.create_worldview(text, name or None, tone)
    except MyZoneError as e:
        print(e.message)
        return
    print(f"已保存世界观《{worldview.name}》")


def select_worldview(service: DirectorService | None = None) -> str | None:
    items = list_worldviews(service)
    if not items:
        return None
    idx = input("请输入编号 (0 取消): ").strip()
    if idx == "0":
        return None
    if not idx.isdigit() or not (1 <= int(idx) <= len(items)):
        print("无效选择。")
        return None
    return items[int(idx) - 1]["name"]


def delete_worldview(service: DirectorService | None = None) -> None:
    service = service or DirectorService()
    name = select_worldview(service)
    if not name:
        return
    if input(f"确定删除《{name}》？(y/N): ").strip().lower() != "y":
        print("已取消。")
        return
    try:
        service.delete_worldview(name)
    except MyZoneError as e:
        print(e.message)
        return
    print(f"已删除《{name}》。")


def pick_cast(service: DirectorService | None = None) -> list[str]:
    """挑 1-3 个主人公，逗号分隔编号"""
    service = service or DirectorService()
    names = service.characters.list_names()
    if not names:
        print("角色库是空的，先到「角色管理」建几个角色。")
        return []
    print("\n可选主人公（最多 3 个）:")
    for i, name in enumerate(names, 1):
        print(f"{i}. {name}")
    raw = input("请输入编号（如 1,3）: ").strip().replace("，", ",")
    picks: list[str] = []
    for part in raw.split(","):
        part = part.strip()
        if not part.isdigit():
            continue
        idx = int(part)
        if 1 <= idx <= len(names) and names[idx - 1] not in picks:
            picks.append(names[idx - 1])
    if not picks:
        print("没有选到有效编号。")
        return []
    if len(picks) > 3:
        print("最多 3 个，只取前 3 个。")
        picks = picks[:3]
    return picks


def start_show(service: DirectorService | None = None) -> None:
    service = service or DirectorService()
    name = select_worldview(service)
    if not name:
        return
    cast = pick_cast(service)
    if not cast:
        return
    participant = input("你自己参演吗（扮演主角）？(y/N): ").strip().lower() == "y"

    print("正在开幕……")
    try:
        session = service.open_session(name, cast, participant)
    except MyZoneError as e:
        print(f"[无法开幕: {e.message}]")
        return

    print(f"\n===== 《{session.worldview}》 · {'、'.join(session.cast)} =====")
    print("你是导演" + ("，也亲自扮演主角" if participant else "，不参演") + "。")
    print(HELP + "\n")
    for msg in session.messages:
        if msg.role == "assistant":
            print(f"{msg.content}\n")

    while True:
        try:
            raw = input("玩家> ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            break
        if not raw:
            continue
        if raw in ("/bye", "STOP", "/end"):
            service.delete_session(session.id)
            print("已落幕。")
            break
        if raw == "/free":
            print("自由演绎开始：回车继续下一轮，输入 cut 停止。")
            try:
                while True:
                    turn = service.free_step(session.id)
                    print(f"[第{turn.free_round}轮]\n{turn.reply}\n")
                    nxt = input("（回车继续 / cut 停止）: ").strip().lower()
                    if nxt in ("cut", "/cut", "c"):
                        service.cut(session.id)
                        print("已 cut，回到导演操作。\n")
                        break
            except MyZoneError as e:
                print(f"[模型调用出错: {e.message}]")
            continue
        if raw in ("/cut", "cut"):
            service.cut(session.id)
            print("已 cut，回到导演操作。\n")
            continue
        if raw.startswith("/action ") or raw.startswith("action "):
            target = raw.split(" ", 1)[1].strip()
            try:
                turn = service.action(session.id, target)
            except MyZoneError as e:
                print(e.message)
                continue
            print(f"{turn.reply}\n")
            continue
        try:
            turn = service.player(session.id, raw)
        except MyZoneError as e:
            print(f"[模型调用出错: {e.message}]")
            continue
        print(f"{turn.reply}\n")


def run_menu() -> None:
    service = DirectorService()
    while True:
        print("\n===== 导演模式 =====")
        print("1. 世界观书架")
        print("2. 新建世界观")
        print("3. 开始演出")
        print("4. 删除世界观")
        print("0. 返回")
        choice = input("请输入数字: ").strip()
        if choice == "1":
            list_worldviews(service)
        elif choice == "2":
            create_worldview(service)
        elif choice == "3":
            start_show(service)
        elif choice == "4":
            delete_worldview(service)
        elif choice == "0":
            break
        else:
            print("无效输入，请重新选择。")
