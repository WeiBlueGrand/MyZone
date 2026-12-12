# -*- coding: utf-8 -*-
"""社区 · 新闻终端界面：刷新三条、点开看千字正文、点赞 / 不喜欢调话题频率。"""

import manuscriptSystem

from myzone.community import CommunityService
from myzone.errors import MyZoneError
from myzone.prompts import INTENSITY_LABELS

LEVEL_KEYS = ["normal", "hot", "weird", "mad"]
LEVEL_MENU = {"1": "normal", "2": "hot", "3": "weird", "4": "mad"}


def _reaction_mark(item) -> str:
    if item.reaction == "like":
        return "  👍"
    if item.reaction == "dislike":
        return "  👎"
    return ""


def print_board(service: CommunityService) -> bool:
    board = service.get_board()
    if not board:
        print("(还没有刷新过新闻：先用「1. 刷新新闻」)")
        return False
    print(f"\n===== 社区新闻 · 劲爆等级：{INTENSITY_LABELS.get(board.intensity, board.intensity)} =====")
    for i, item in enumerate(board.items, 1):
        cast = "、".join(item.cast) or "（无角色）"
        print(f"{i}. [{item.topic}] {item.title}{_reaction_mark(item)}")
        print(f"   {item.lede}（{cast}）")
    return True


def ask_intensity(service: CommunityService | None = None) -> str:
    print("劲爆调节器：1 平常 / 2 劲爆 / 3 猎奇 / 4 疯狂")
    raw = input("选择等级（回车＝沿用当前）: ").strip().replace("，", ",")
    key = LEVEL_MENU.get(raw)
    if key:
        return key
    if service is not None:
        board = service.get_board()
        if board:
            return board.intensity
    return "normal"


def refresh_flow(service: CommunityService) -> None:
    intensity = ask_intensity(service)
    print("正在刷新……")
    try:
        board = service.refresh(intensity)
    except MyZoneError as e:
        print(f"[刷新失败: {e.message}]")
        return
    print(f"已刷新出 {len(board.items)} 条（{INTENSITY_LABELS.get(board.intensity, board.intensity)}）")
    print_board(service)


def _pick_index(service: CommunityService, prompt: str) -> str | None:
    if not print_board(service):
        return None
    board = service.get_board()
    raw = input(prompt).strip()
    if raw == "0" or not raw.isdigit():
        return None
    idx = int(raw)
    if not (1 <= idx <= len(board.items)):
        print("无效编号。")
        return None
    return board.items[idx - 1].id


def view_detail(service: CommunityService) -> None:
    news_id = _pick_index(service, "看第几条？(0 取消): ")
    if not news_id or news_id == "0":
        return
    print("记者正在写稿……")
    try:
        item = service.open_news(news_id)
    except MyZoneError as e:
        print(f"[打开失败: {e.message}]")
        return
    print(f"\n===== {item.title} =====")
    print(f"{item.lede}\n")
    print(item.body)
    print(
        f"\n[话题 {item.topic}｜角色 {'、'.join(item.cast) or '无'}"
        f"｜{INTENSITY_LABELS.get(item.intensity, item.intensity)}｜{len(item.body)} 字]"
    )


def feedback_flow(service: CommunityService, reaction: str) -> None:
    news_id = _pick_index(service, "对第几条" + ("点赞" if reaction == "like" else "点不喜欢") + "？(0 取消): ")
    if not news_id or news_id == "0":
        return
    try:
        item, taste = service.feedback(news_id, reaction)
    except MyZoneError as e:
        print(f"[记录失败: {e.message}]")
        return
    verb = "点赞" if reaction == "like" else "不喜欢"
    print(f"已记录{verb}：《{item.title}》")
    print_taste_row(item.topic, taste)


def print_taste_row(topic: str, taste: list[dict]) -> None:
    for row in taste:
        if row["topic"] == topic:
            print(
                f"这类话题（{topic}）下次出现频率：{row['frequency']}"
                f"（赞 {row['like']} / 踩 {row['dislike']}，评分 {row['score']}）"
            )
            return


def show_taste(service: CommunityService) -> None:
    rows = service.list_taste()
    print("\n===== 话题偏好 =====")
    if not rows:
        print("(还没有任何点赞 / 不喜欢，话题频率都是「正常」)")
        return
    for row in rows:
        print(
            f"- {row['topic']}：{row['frequency']}（评分 {row['score']}，赞 {row['like']} / 踩 {row['dislike']}）"
        )


def run_menu() -> None:
    service = CommunityService()
    while True:
        print("\n===== 社区 · 新闻 =====")
        print("1. 刷新新闻（选劲爆等级）")
        print("2. 看新闻详情")
        print("3. 点赞")
        print("4. 不喜欢（这类话题会变少）")
        print("5. 话题偏好")
        print("6. 写稿（挑角色写长故事）")
        print("0. 返回")
        choice = input("请输入数字: ").strip()
        if choice == "1":
            refresh_flow(service)
        elif choice == "2":
            view_detail(service)
        elif choice == "3":
            feedback_flow(service, "like")
        elif choice == "4":
            feedback_flow(service, "dislike")
        elif choice == "5":
            show_taste(service)
        elif choice == "6":
            manuscriptSystem.run_menu()
        elif choice == "0":
            break
        else:
            print("无效输入，请重新选择。")
