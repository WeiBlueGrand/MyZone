# -*- coding: utf-8 -*-
"""社区 · 写稿终端界面：挑角色定档位 → 分段写长故事 → 打回 / 手改 → 保存（不保存就丢）。"""

from myzone.characters import CharacterStore
from myzone.errors import MyZoneError
from myzone.manuscript import LENGTH_CHOICES, ManuscriptService
from myzone.prompts import INTENSITY_LABELS

LEVEL_KEYS = ["normal", "hot", "weird", "mad"]
LEVEL_MENU = {"1": "normal", "2": "hot", "3": "weird", "4": "mad"}


def ask_intensity(default: str = "normal") -> str:
    print("劲爆调节器：1 平常 / 2 劲爆 / 3 猎奇 / 4 疯狂")
    raw = input(f"选择等级（回车＝{INTENSITY_LABELS.get(default, default)}）: ").strip()
    return LEVEL_MENU.get(raw, default)


def ask_characters(service: ManuscriptService) -> list[str]:
    names = CharacterStore(service.settings).list_names()
    if not names:
        print("角色库是空的：先建角色，才有人能当主角。")
        return []
    print("\n角色库:")
    for i, name in enumerate(names, 1):
        print(f"{i}. {name}")
    raw = input("写稿对象（1-3 个，用逗号分隔，如 1,3）: ").strip().replace("，", ",")
    picks = [p.strip() for p in raw.split(",") if p.strip()]
    if not picks or len(picks) > 3:
        print("要选 1-3 个。")
        return []
    out = []
    for pick in picks:
        if not pick.isdigit() or not (1 <= int(pick) <= len(names)):
            print(f"无效编号: {pick}")
            return []
        name = names[int(pick) - 1]
        if name not in out:
            out.append(name)
    return out


def ask_reference(service: ManuscriptService) -> tuple[str, str, str]:
    print("\n参考来源：0 不用 / 1 故事书 / 2 世界观 / 3 自己粘贴文本")
    kind_map = {"0": "none", "1": "story", "2": "worldview", "3": "text"}
    kind = kind_map.get(input("选哪个（回车＝不用）: ").strip() or "0", "none")
    if kind == "none":
        return "none", "", ""
    if kind == "text":
        print("粘贴参考文本（逐行输入，空行结束）:")
        lines = []
        while True:
            line = input("  ")
            if not line.strip():
                break
            lines.append(line)
        return "text", "", "\n".join(lines)
    refs = service.references()
    rows = refs["stories"] if kind == "story" else refs["worldviews"]
    label = "故事书" if kind == "story" else "世界观"
    if not rows:
        print(f"(没有{label}可选，先用别的入口建一个，或改成 0 不用参考)")
        return "none", "", ""
    print(f"\n{label}:")
    for i, row in enumerate(rows, 1):
        print(f"{i}. {row['name']}｜{row['hint']}")
    idx = input("选编号 (0 取消): ").strip()
    if not idx.isdigit() or idx == "0" or int(idx) > len(rows):
        return "none", "", ""
    return kind, rows[int(idx) - 1]["name"], ""


def ask_length() -> int:
    print("\n字数：1 五百 / 2 一千 / 3 两千 / 4 五千")
    raw = input("选哪个（回车＝一千）: ").strip()
    return {"1": 500, "2": 1000, "3": 2000, "4": 5000}.get(raw, 1000)


def show_draft(draft, body: bool = True) -> None:
    print(f"\n《{draft.title}》  {len(draft.characters)} 个主角：{'、'.join(draft.characters)}")
    print(
        f"档位 {INTENSITY_LABELS.get(draft.intensity, draft.intensity)}｜目标 {draft.length} 字"
        f"｜已写 {len(draft.segments)}/{len(draft.plan)} 段｜正文 {len(draft.body)} 字"
        f"｜打回 {draft.rounds} 次"
        + (f"｜已保存为《{draft.saved_name}》" if draft.saved_name else "｜还没保存")
    )
    if draft.outline:
        print("大纲：")
        for i, line in enumerate(draft.outline, 1):
            print(f"  {i}. {line}")
    if body and draft.body:
        print("\n----- 正文 -----")
        print(draft.body)


def write_loop(service: ManuscriptService, draft):
    """一段一段推进，直到 ready；中途 Ctrl+C 或输入 q 就停下，留着草稿下次接着写"""
    total = len(draft.plan) if draft.phase == "writing" else len(draft.previous)
    while draft.phase != "ready":
        done = len(draft.segments) if draft.phase == "writing" else len(draft.pending)
        action = "重写" if draft.phase == "rewriting" else "写"
        print(f"正在{action}第 {done + 1}/{total} 段……")
        try:
            draft = service.next_unit(draft.id)
        except MyZoneError as e:
            print(f"[{action}失败: {e.message}]  草稿还在，可以再点一次继续")
            return draft
        done = len(draft.pending) if draft.phase == "rewriting" else len(draft.segments)
        print(f"  第 {done}/{total} 段完成，累计 {len(draft.body)} 字")
    print("写完了。")
    return draft


def start_flow(service: ManuscriptService, current):
    if current is not None:
        print("(上一次的稿子还没保存：继续写它就选 2，丢弃它选 8)")
        return current
    names = ask_characters(service)
    if not names:
        return None
    intensity = ask_intensity("normal")
    kind, ref_name, ref_text = ask_reference(service)
    length = ask_length()
    print("\n先出标题和大纲……")
    try:
        draft = service.start(names, intensity, length, kind, ref_name, ref_text)
    except MyZoneError as e:
        print(f"[开稿失败: {e.message}]")
        return None
    print(f"《{draft.title}》 大纲 {len(draft.outline)} 段")
    draft = write_loop(service, draft)
    show_draft(draft)
    return draft


def rewrite_flow(service: ManuscriptService, current):
    if current is None or not current.body:
        print("(还没有写好的稿子，先开稿)")
        return current
    show_draft(current, body=False)
    need = input("打回要求（如：节奏再快一点，加一段两人吵架）: ").strip()
    if not need:
        print("已取消。")
        return current
    try:
        draft = service.rewrite(current.id, need)
    except MyZoneError as e:
        print(f"[打回失败: {e.message}]")
        return current
    print(f"按新要求重写（第 {draft.rounds} 次打回）……")
    draft = write_loop(service, draft)
    show_draft(draft)
    return draft


def manual_flow(service: ManuscriptService, current):
    if current is None:
        print("(还没有稿子)")
        return current
    path = service.settings.manuscript_dir / f"_draft_{current.id}.txt"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(current.body or "", encoding="utf-8")
    print(f"正文已导出：{path}")
    print("用编辑器改这个文件，改完回来按回车（直接回车＝读回改动；输入 c 取消）")
    if input("> ").strip().lower() == "c":
        return current
    try:
        text = path.read_text(encoding="utf-8")
        draft = service.set_body(current.id, text)
    except (OSError, MyZoneError) as e:
        print(f"[读回失败: {e}]")
        return current
    print(f"已读回，正文 {len(draft.body)} 字")
    return draft


def save_flow(service: ManuscriptService, current):
    if current is None or not current.body:
        print("(没有可保存的正文)")
        return current, []
    print(f"默认标题：《{current.title}》")
    name = input("保存为（回车＝用原标题）: ").strip()
    try:
        manuscript, draft = service.save(current.id, name)
    except MyZoneError as e:
        print(f"[保存失败: {e.message}]")
        return current, service.list_saved()
    print(f"已保存：《{manuscript.name}》 {len(manuscript.body)} 字")
    print("（保存后草稿还在，可以继续改；丢掉草稿选 8）")
    return draft, service.list_saved()


def saved_flow(service: ManuscriptService) -> None:
    rows = service.list_saved()
    if not rows:
        print("(还没有保存过的稿件)")
        return
    print("\n===== 已保存稿件 =====")
    for i, row in enumerate(rows, 1):
        print(
            f"{i}. 《{row['name']}》 {row['body_length']} 字"
            f"｜{'、'.join(row['characters'])}｜{INTENSITY_LABELS.get(row['intensity'], row['intensity'])}"
            f"｜打回 {row['rounds']} 次"
        )
    print("1 看正文 / 2 删除 / 0 返回")
    raw = input("选操作（回车＝返回）: ").strip()
    if raw == "0" or not raw:
        return
    idx = input("第几篇？: ").strip()
    if not idx.isdigit() or not (1 <= int(idx) <= len(rows)):
        print("无效编号。")
        return
    name = rows[int(idx) - 1]["name"]
    if raw == "1":
        try:
            manuscript = service.get_saved(name)
        except MyZoneError as e:
            print(f"[读取失败: {e.message}]")
            return
        print(f"\n===== 《{manuscript.name}》 =====")
        print(manuscript.body)
    elif raw == "2":
        if input(f"确定删除《{name}》？(y/N): ").strip().lower() != "y":
            print("已取消。")
            return
        try:
            service.delete_saved(name)
        except MyZoneError as e:
            print(f"[删除失败: {e.message}]")
            return
        print(f"已删除《{name}》。")


def run_menu() -> None:
    service = ManuscriptService()
    current = None
    while True:
        print("\n===== 写稿 · 长故事 =====")
        print("1. 开新稿（选角色 / 档位 / 参考 / 字数）")
        print("2. 接着写当前稿")
        print("3. 打回（按新要求重写）")
        print("4. 手动修改（导出 txt 改完读回）")
        print("5. 保存")
        print("6. 看当前稿")
        print("7. 已保存稿件")
        print("8. 丢弃当前稿")
        print("0. 返回")
        if current is not None:
            print(f"(当前稿：《{current.title}》 {len(current.body)} 字，{len(current.segments)}/{len(current.plan)} 段)")
        choice = input("请输入数字: ").strip()
        try:
            if choice == "1":
                current = start_flow(service, current)
            elif choice == "2":
                if current is None:
                    print("(还没有开稿)")
                elif current.phase == "ready":
                    print("(这篇已经写完了：要改选 3 打回 / 4 手改)")
                else:
                    current = write_loop(service, current)
                    show_draft(current)
            elif choice == "3":
                current = rewrite_flow(service, current)
            elif choice == "4":
                current = manual_flow(service, current)
            elif choice == "5":
                current, _ = save_flow(service, current)
            elif choice == "6":
                if current is None:
                    print("(还没有稿子)")
                else:
                    show_draft(current)
            elif choice == "7":
                saved_flow(service)
            elif choice == "8":
                if current is None:
                    print("(没有可丢的稿子)")
                else:
                    service.discard(current.id)
                    print(f"已丢弃《{current.title}》。")
                    current = None
            elif choice == "0":
                break
            else:
                print("无效输入，请重新选择。")
        except KeyboardInterrupt:
            print("\n(已中断，草稿还在)")
