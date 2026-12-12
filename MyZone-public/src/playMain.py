# -*- coding: utf-8 -*-
"""
playMain.py — CLI 玩法界面
===========================
角色管理走 myzone.characters，对话走 myzone.chat（经由 chatSystem 包装），
多元宇宙 / 故事书走 myzone.stories（经由 storySystem 包装），
与 HTTP 后端共享同一套服务。
"""

import chatSystem
import communitySystem
import directorSystem
import storySystem
from myzone.characters import CharacterStore
from myzone.configstore import ConfigStore
from myzone.errors import MyZoneError
from myzone.models import Character, Event
from myzone.stories import StoryService


def manage_characters() -> None:
    while True:
        print("\n----- 角色管理 -----")
        print("1. 查看角色列表")
        print("2. 新建角色")
        print("0. 返回")
        choice = input("请输入数字: ").strip()
        if choice == "1":
            list_characters()
        elif choice == "2":
            create_character()
        elif choice == "0":
            break


def list_characters() -> None:
    names = CharacterStore().list_names()
    if not names:
        print("(暂无角色)")
        return
    print("\n角色列表:")
    for i, name in enumerate(names, 1):
        print(f"{i}. {name}")


def create_character() -> None:
    name = input("请输入角色名: ").strip()
    if not name:
        print("角色名不能为空。")
        return
    catchphrase = input("请输入口头禅（可留空）: ").strip()
    style = input("请输入语言风格（如：神秘，友好）: ").strip()

    events: list[Event] = []
    print("\n开始录入事件（输入空名称结束）:")
    while True:
        ename = input("  事件名称: ").strip()
        if not ename:
            break
        desc = input("  事件描述: ").strip()
        events.append(Event(name=ename, description=desc))

    try:
        CharacterStore().create(
            Character(name=name, catchphrase=catchphrase, style=style, events=events)
        )
    except MyZoneError as e:
        print(e.message)
        return
    print(f"角色已创建: characters/{name}.json")


def select_character() -> str | None:
    names = CharacterStore().list_names()
    if not names:
        print("角色库为空，请先在角色管理中新建角色。")
        return None
    print("\n选择角色:")
    for i, name in enumerate(names, 1):
        print(f"{i}. {name}")
    idx = input("请输入编号 (0 取消): ").strip()
    if idx == "0":
        return None
    if not idx.isdigit() or not (1 <= int(idx) <= len(names)):
        print("无效选择。")
        return None
    return names[int(idx) - 1]


# ---------------------------------------------------------------- 多元宇宙 · 故事书
def list_story_books(service: StoryService | None = None) -> list[dict]:
    service = service or StoryService()
    stories = service.list_stories()
    if not stories:
        print("(书架为空，先用「2. 新建故事」导入一段事件文本)")
        return []
    print("\n故事书书架:")
    for i, item in enumerate(stories, 1):
        cast = "、".join(item["cast"]) if item["cast"] else "尚无人物登场"
        print(f"{i}. 《{item['name']}》 {item['core_logic']}")
        print(f"     登场: {cast}｜规则 {item['rules_count']} 条｜阶段 {item['stages_count']} 个")
    return stories


def select_story(service: StoryService | None = None) -> str | None:
    stories = list_story_books(service)
    if not stories:
        return None
    idx = input("请输入编号 (0 取消): ").strip()
    if idx == "0":
        return None
    if not idx.isdigit() or not (1 <= int(idx) <= len(stories)):
        print("无效选择。")
        return None
    return stories[int(idx) - 1]["name"]


def create_story_book(service: StoryService | None = None) -> None:
    service = service or StoryService()
    name = input("书名（可留空，由模型起名）: ").strip()
    print("请输入事件描述（逐行输入，空行结束）:")
    lines: list[str] = []
    while True:
        line = input("  ")
        if not line.strip():
            break
        lines.append(line.strip())
    text = "\n".join(lines).strip()
    if not text:
        print("事件描述为空，已取消。")
        return

    print("正在提炼核心逻辑……")
    try:
        story = service.create_story(text, name or None)
    except MyZoneError as e:
        print(f"[提炼失败: {e.message}]")
        return

    print(f"\n《{story.name}》已成书")
    print(f"核心逻辑: {story.core.core_logic}")
    if story.core.rules:
        print("事件规则:")
        for rule in story.core.rules:
            print(f"  - {rule}")
    if story.core.stages:
        print("可能阶段:")
        for stage in story.core.stages:
            print(f"  - {stage}")
    print(f"叙事基调: {story.core.tone or '（未设定）'}")


def open_story_book(service: StoryService | None = None) -> None:
    service = service or StoryService()
    name = select_story(service)
    if not name:
        return
    role = select_character()
    if not role:
        return
    storySystem.open_story(name, role)


def delete_story_book(service: StoryService | None = None) -> None:
    service = service or StoryService()
    name = select_story(service)
    if not name:
        return
    if input(f"确定删除《{name}》？(y/N): ").strip().lower() != "y":
        print("已取消。")
        return
    try:
        service.delete_story(name)
    except MyZoneError as e:
        print(e.message)
        return
    print(f"已删除《{name}》。")


def universe_menu() -> None:
    service = StoryService()
    while True:
        print("\n===== 多元宇宙 =====")
        print("1. 故事书书架")
        print("2. 新建故事（导入事件文本）")
        print("3. 打开故事书")
        print("4. 删除故事书")
        print("5. 导演模式（世界观 + 群像演出）")
        print("0. 返回")
        choice = input("请输入数字: ").strip()
        if choice == "1":
            list_story_books(service)
        elif choice == "2":
            create_story_book(service)
        elif choice == "3":
            open_story_book(service)
        elif choice == "4":
            delete_story_book(service)
        elif choice == "5":
            directorSystem.run_menu()
        elif choice == "0":
            break
        else:
            print("无效输入，请重新选择。")


def run() -> None:
    ok, reason = ConfigStore().active_status()
    if not ok:
        print(f"玩法模式不可用：{reason}")
        return

    while True:
        print("\n===== 玩法模式 =====")
        print("1. 角色管理")
        print("2. 拜访")
        print("3. 应邀")
        print("4. 社区")
        print("5. 回忆")
        print("6. 多元宇宙（故事书 + 导演）")
        print("0. 返回主菜单")
        choice = input("请输入数字: ").strip()
        if choice == "1":
            manage_characters()
        elif choice == "2":
            name = select_character()
            if name:
                chatSystem.chat(name, who_first="user")
        elif choice == "3":
            name = select_character()
            if name:
                chatSystem.chat(name, who_first="role")
        elif choice == "4":
            communitySystem.run_menu()
        elif choice == "5":
            print("[回忆] 尚未实现。")
        elif choice == "6":
            universe_menu()
        elif choice == "0":
            break
        else:
            print("无效输入，请重新选择。")