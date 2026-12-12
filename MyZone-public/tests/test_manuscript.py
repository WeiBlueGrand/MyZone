# -*- coding: utf-8 -*-
"""社区 · 写稿测试（离线）：分段计划、大纲解析、开稿 / 分段写 / 打回 / 手改 / 保存 / HTTP。"""

import json
import os
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.path.join(ROOT, "src")
sys.path.insert(0, SRC)

from fastapi.testclient import TestClient

from api.app import create_app
from myzone.characters import CharacterStore
from myzone.config import configure
from myzone.configstore import ConfigStore
from myzone.director import WorldviewStore
from myzone.errors import ConfigError, ConflictError, NotFoundError
from myzone.manuscript import (
    ManuscriptService,
    ManuscriptStore,
    clean_name,
    parse_outline,
    segment_plan,
    split_for_rewrite,
)
from myzone.models import Character, Event, LLMConfig, Story, StoryCore, Worldview
from myzone.stories import StoryStore

OUTLINE_JSON = json.dumps(
    {"标题": "卡通世界的第一夜", "大纲": ["两人醒在卡通世界，阿岩看见兔子", "抓住兔子，讨论能不能吃"]},
    ensure_ascii=False,
)


class FakeScriptClient:
    """按提示词判断该给大纲、正文还是重写稿"""

    def __init__(self, outline=OUTLINE_JSON, section="（正文段）" * 60, rewrite="（重写段）" * 50):
        self.outline = outline
        self.section = section
        self.rewrite = rewrite
        self.section_list: list[str] = []
        self.compress = "（压缩段）" * 60
        self.compress_calls = 0
        self.written = 0
        self.calls: list[str] = []

    def chat(self, messages):
        prompt = messages[-1]["content"]
        self.calls.append(prompt)
        if isinstance(prompt, Exception):
            raise prompt
        if "只写一份提纲" in prompt:
            return self.outline
        if "压到大约" in prompt:
            self.compress_calls += 1
            return self.compress
        if "修改要求" in prompt:
            return self.rewrite
        if self.section_list:
            text = self.section_list[self.written % len(self.section_list)]
            self.written += 1
            return text
        return self.section


class ScriptCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = self._tmp.name
        self.settings = configure(self.tmp)
        store = CharacterStore(self.settings)
        for name in ("阿岩", "小帅", "小美"):
            store.create(
                Character(
                    name=name,
                    catchphrase="啊",
                    style="神秘",
                    events=[Event(name="日常", description="在家")],
                )
            )
        ConfigStore(self.settings).activate(LLMConfig(type="ollama", model="fake:latest"))
        StoryStore(self.settings).create(
            Story(
                name="冬泳",
                source_text="冬泳是冬天去水里游泳。",
                core=StoryCore(core_logic="怕冷的人也能被拖下水", rules=["不许上岸"], stages=["热身", "下水"]),
            )
        )
        WorldviewStore(self.settings).create(Worldview(name="卡通世界", setting="这是一个由卡通构成的世界。"))

    def tearDown(self):
        configure(None)
        self._tmp.cleanup()


class PlanTest(unittest.TestCase):
    def test_four_lengths(self):
        self.assertEqual(segment_plan(500), [500])
        self.assertEqual(segment_plan(1000), [500, 500])
        plan2000 = segment_plan(2000)
        self.assertEqual(sum(plan2000), 2000)
        self.assertEqual(len(plan2000), 3)
        self.assertLessEqual(max(plan2000), 700)
        plan = segment_plan(5000)
        self.assertEqual(sum(plan), 5000)
        self.assertEqual(len(plan), 8)
        self.assertLessEqual(max(plan) - min(plan), 1)
        self.assertLessEqual(max(plan), 700)

    def test_zero(self):
        self.assertEqual(segment_plan(0), [])

    def test_split_for_rewrite_by_paragraph(self):
        parts = split_for_rewrite("第一段。\n\n第二段。\n\n第三段。")
        self.assertEqual(len(parts), 1)  # 很短就合成一块
        long_text = "\n\n".join(f"第{i}段" + "字" * 300 for i in range(5))
        parts = split_for_rewrite(long_text)
        self.assertTrue(all(len(p) <= 700 for p in parts))
        self.assertGreaterEqual(len(parts), 2)

    def test_split_hard_cut_long_paragraph(self):
        parts = split_for_rewrite("字" * 1500)
        self.assertEqual([len(p) for p in parts], [700, 700, 100])

    def test_clean_name(self):
        self.assertEqual(clean_name("  a/b:c*?  "), "a_b_c")
        self.assertEqual(clean_name(""), "")
        self.assertLessEqual(len(clean_name("长" * 100)), 40)


class OutlineParseTest(unittest.TestCase):
    def test_json_chinese_keys(self):
        title, lines = parse_outline(OUTLINE_JSON, 2)
        self.assertEqual(title, "卡通世界的第一夜")
        self.assertEqual(len(lines), 2)

    def test_json_english_keys(self):
        raw = json.dumps({"title": "The Night", "outline": ["a", "b", "c"]})
        title, lines = parse_outline(raw, 3)
        self.assertEqual(title, "The Night")
        self.assertEqual(lines, ["a", "b", "c"])

    def test_fenced_json(self):
        _, lines = parse_outline("```json\n" + OUTLINE_JSON + "\n```", 2)
        self.assertEqual(len(lines), 2)

    def test_plain_text_lines(self):
        raw = "标题：兔子的味道\n1. 阿岩抓住兔子\n2. 主角阻止他"
        title, lines = parse_outline(raw, 2)
        self.assertEqual(title, "兔子的味道")
        self.assertEqual(len(lines), 2)
        self.assertIn("抓住兔子", lines[0])

    def test_pad_to_sections(self):
        _, lines = parse_outline("只给了一行", 3)
        self.assertEqual(len(lines), 3)
        self.assertIn("承接", lines[-1])

    def test_truncate_to_sections(self):
        raw = "\n".join(f"第 {i} 件事" for i in range(1, 9))
        _, lines = parse_outline(raw, 2)
        self.assertEqual(len(lines), 2)

    def test_empty_raw(self):
        title, lines = parse_outline("", 2)
        self.assertEqual(title, "")
        self.assertEqual(len(lines), 2)


class StartTest(ScriptCase):
    def make(self):
        service = ManuscriptService(self.settings)
        fake = FakeScriptClient()
        service.client_factory = lambda cfg: fake
        return service, fake

    def test_start_builds_outline_and_plan(self):
        service, fake = self.make()
        draft = service.start(["阿岩", "小帅"], "normal", 2000)
        self.assertEqual(draft.title, "卡通世界的第一夜")
        self.assertEqual(sum(draft.plan), 2000)
        self.assertEqual(len(draft.plan), 3)
        self.assertEqual(draft.phase, "writing")
        self.assertEqual(draft.segments, [])
        self.assertEqual(len(fake.calls), 1)
        prompt = fake.calls[0]
        self.assertIn("阿岩", prompt)
        self.assertIn("2000", prompt)
        self.assertIn("3", prompt)
        self.assertIn("平常", prompt)

    def test_start_rejects_empty_and_too_many(self):
        service, _ = self.make()
        with self.assertRaises(ConfigError):
            service.start([], "normal", 500)
        with self.assertRaises(ConfigError):
            service.start(["阿岩", "小帅", "小美", "第四人"], "normal", 500)

    def test_start_rejects_unknown_character(self):
        service, _ = self.make()
        with self.assertRaises(NotFoundError) as ctx:
            service.start(["查无此人"], "normal", 500)
        self.assertIn("查无此人", ctx.exception.message)

    def test_start_rejects_bad_length(self):
        service, _ = self.make()
        with self.assertRaises(ConfigError):
            service.start(["阿岩"], "normal", 1234)

    def test_start_empty_library(self):
        bare = configure(os.path.join(self.tmp, "bare"))
        ConfigStore(bare).activate(LLMConfig(type="ollama", model="fake:latest"))
        service = ManuscriptService(bare)
        service.client_factory = lambda cfg: FakeScriptClient()
        with self.assertRaises(ConfigError) as ctx:
            service.start(["阿岩"], "normal", 500)
        self.assertIn("角色库是空的", ctx.exception.message)
        configure(self.tmp)

    def test_reference_story(self):
        service, fake = self.make()
        draft = service.start(["阿岩"], "weird", 500, "story", "冬泳", "")
        self.assertIn("冬泳", draft.reference_source)
        self.assertIn("怕冷的人也能被拖下水", draft.reference)
        self.assertIn("冬泳", fake.calls[0])

    def test_reference_worldview(self):
        service, _ = self.make()
        draft = service.start(["阿岩"], "normal", 500, "worldview", "卡通世界", "")
        self.assertIn("卡通世界", draft.reference_source)
        self.assertIn("卡通构成", draft.reference)

    def test_reference_pasted_text_and_empty(self):
        service, _ = self.make()
        draft = service.start(["阿岩"], "normal", 500, "text", "", "主角昨晚失眠了。")
        self.assertEqual(draft.reference, "主角昨晚失眠了。")
        with self.assertRaises(ConfigError):
            service.start(["阿岩"], "normal", 500, "text", "", "   ")

    def test_reference_unknown_name(self):
        service, _ = self.make()
        with self.assertRaises(NotFoundError):
            service.start(["阿岩"], "normal", 500, "story", "没这本书", "")

    def test_reference_long_text_is_clipped(self):
        service, _ = self.make()
        draft = service.start(["阿岩"], "normal", 500, "text", "", "字" * 5000)
        self.assertLessEqual(len(draft.reference), 1600)


class WriteTest(ScriptCase):
    def make(self):
        service = ManuscriptService(self.settings)
        fake = FakeScriptClient()
        service.client_factory = lambda cfg: fake
        return service, fake

    def test_next_writes_segments_in_order(self):
        service, fake = self.make()
        fake.section_list = ["第一段正文。", "第二段正文。"]
        draft = service.start(["阿岩"], "hot", 1000)
        self.assertEqual(len(draft.plan), 2)
        first = service.next_unit(draft.id)
        self.assertEqual(len(first.segments), 1)
        self.assertEqual(first.phase, "writing")
        second = service.next_unit(draft.id)
        self.assertEqual(second.phase, "ready")
        self.assertEqual(len(second.segments), 2)
        self.assertTrue(second.body)

    def test_section_prompt_carries_index_and_tail(self):
        service, fake = self.make()
        draft = service.start(["阿岩"], "hot", 1000)
        service.next_unit(draft.id)
        service.next_unit(draft.id)
        prompt = fake.calls[-1]
        self.assertIn("第 2/2 段", prompt)
        self.assertIn("前文", prompt)
        self.assertIn("（正文段）", prompt)  # 上一段结尾被带进去了

    def test_ready_draft_does_not_call_model(self):
        service, fake = self.make()
        draft = service.start(["阿岩"], "normal", 500)
        ready = service.next_unit(draft.id)
        self.assertEqual(ready.phase, "ready")
        calls = len(fake.calls)
        same = service.next_unit(draft.id)
        self.assertEqual(same.phase, "ready")
        self.assertEqual(len(fake.calls), calls)

    def test_body_joins_segments(self):
        service, _ = self.make()
        draft = service.start(["阿岩"], "normal", 1000)
        draft = service.next_unit(draft.id)
        draft = service.next_unit(draft.id)
        self.assertEqual(draft.body, "\n\n".join(draft.segments))

    def test_context_label_line_is_stripped(self):
        service, fake = self.make()
        fake.section = "他在门口停下。\n上一段的结尾（改完要能接上）：两人刚打完游戏。\n然后推门进去。"
        draft = service.start(["阿岩"], "normal", 500)
        draft = service.next_unit(draft.id)
        body = draft.segments[0]
        self.assertNotIn("上一段的结尾", body)
        self.assertIn("然后推门进去", body)

    def test_near_duplicate_paragraph_is_dropped(self):
        service, fake = self.make()
        a = "这家便利店有一个神秘的小姑娘常在深夜进入，她背着笔记本，脸上带着神秘微笑。"
        b = "家便利店有一个神秘的小姑娘常在深夜进入，她背着笔记本，脸上带着神秘微笑。"
        fake.section_list = ["甲段开头。\n\n" + a, "乙段开头。\n\n" + b]
        draft = service.start(["阿岩"], "normal", 1000)
        while draft.phase != "ready":
            draft = service.next_unit(draft.id)
        self.assertEqual(draft.body.count("神秘的小姑娘"), 1)

    def test_repeated_sentence_inside_paragraph_is_dropped(self):
        service, fake = self.make()
        dup = "这些新晋富豪们似乎对岛上的奇异景象毫不在意，他们呼吸平稳，举止自信。"
        fake.section_list = ["甲段开头。" + dup, "乙段开头。" + dup]
        draft = service.start(["阿岩"], "normal", 1000)
        while draft.phase != "ready":
            draft = service.next_unit(draft.id)
        self.assertEqual(draft.body.count("新晋富豪"), 1)
        self.assertIn("甲段开头", draft.body)
        self.assertIn("乙段开头", draft.body)

    def test_cross_segment_repeat_is_dropped(self):
        service, fake = self.make()
        fake.section_list = ["第一段内容。\n\n重复句。", "第二段内容。\n\n重复句。"]
        draft = service.start(["阿岩"], "normal", 1000)
        while draft.phase != "ready":
            draft = service.next_unit(draft.id)
        self.assertEqual(len(draft.segments), 2)
        self.assertEqual(draft.body.count("重复句。"), 1)

    def test_rewrite_keeps_segment_boundaries(self):
        service, fake = self.make()
        parts = ["\n\n".join(["甲字"] * 30), "\n\n".join(["乙字"] * 30)]
        fake.section = None
        fake.section_list = parts
        draft = service.start(["阿岩"], "normal", 1000)
        while draft.phase != "ready":
            draft = service.next_unit(draft.id)
        self.assertEqual(len(draft.segments), 2)
        fake.rewrite = "\n\n".join(["丙字"] * 5)
        draft = service.rewrite(draft.id, "改")
        while draft.phase != "ready":
            draft = service.next_unit(draft.id)
        self.assertEqual(len(draft.segments), len(draft.plan))
        self.assertLessEqual(len(draft.segments), 3)

    def test_long_segment_is_compressed(self):
        service, fake = self.make()
        fake.section = "字" * 900
        fake.compress = "压" * 500
        draft = service.start(["阿岩"], "normal", 500)
        draft = service.next_unit(draft.id)
        self.assertEqual(fake.compress_calls, 1)
        self.assertEqual(len(draft.segments[0]), 500)

    def test_short_segment_is_not_compressed(self):
        service, fake = self.make()
        fake.section = "字" * 500
        draft = service.start(["阿岩"], "normal", 500)
        draft = service.next_unit(draft.id)
        self.assertEqual(fake.compress_calls, 0)
        self.assertEqual(len(draft.segments[0]), 500)

    def test_reference_echo_is_dropped(self):
        service, fake = self.make()
        fake.section = "阿岩走进便利店。\n\n（原文：社区里最近多了一个只在夜里开门的便利店，店主不收钱，只收故事。）"
        draft = service.start(["阿岩"], "normal", 500, "text", "", "社区里最近多了一个只在夜里开门的便利店，店主不收钱，只收故事。")
        draft = service.next_unit(draft.id)
        self.assertEqual(draft.segments[0], "阿岩走进便利店。")

    def test_rewrite_dedupes_repeated_paragraph(self):
        service, fake = self.make()
        fake.section_list = ["开头。\n\n结局：猫认识他。", "开头。\n\n中段推进。"]
        draft = service.start(["阿岩"], "normal", 1000)
        while draft.phase != "ready":
            draft = service.next_unit(draft.id)
        fake.rewrite = "开头。\n\n结局：猫认识他。"
        draft = service.rewrite(draft.id, "加一个反转")
        while draft.phase != "ready":
            draft = service.next_unit(draft.id)
        self.assertEqual(draft.body.count("开头。"), 1)

    def test_rewrite_prompt_marks_position(self):
        service, fake = self.make()
        fake.section_list = ["甲" * 600, "乙" * 600, "丙" * 600]
        draft = service.start(["阿岩"], "normal", 2000)
        while draft.phase != "ready":
            draft = service.next_unit(draft.id)
        service.rewrite(draft.id, "加一个反转")
        draft = service.next_unit(draft.id)  # 第一段重写
        self.assertIn("不是最后一段", fake.calls[-1])
        while draft.phase != "ready":
            draft = service.next_unit(draft.id)
        self.assertIn("这是最后一段", fake.calls[-1])

    def test_echoed_context_is_cut(self):
        service, fake = self.make()
        fake.section = "阿岩推开门。\n\n上一段的结尾：他昨天还在打游戏。\n\n他叹了口气。"
        draft = service.start(["阿岩"], "normal", 500)
        draft = service.next_unit(draft.id)
        # 标签行丢掉，真正的续写留着
        self.assertNotIn("上一段的结尾", draft.segments[0])
        self.assertIn("阿岩推开门。", draft.segments[0])
        self.assertIn("他叹了口气。", draft.segments[0])

    def test_segment_prefixes_are_stripped(self):
        service, fake = self.make()
        fake.section = "第 1 段：\n正文：阿岩推开门。\n```"
        draft = service.start(["阿岩"], "normal", 500)
        draft = service.next_unit(draft.id)
        self.assertEqual(draft.segments[0], "阿岩推开门。")

    def test_unknown_draft_is_404(self):
        service, _ = self.make()
        with self.assertRaises(NotFoundError):
            service.next_unit("nope")


class RewriteTest(ScriptCase):
    def make(self):
        service = ManuscriptService(self.settings)
        fake = FakeScriptClient()
        service.client_factory = lambda cfg: fake
        return service, fake

    def finish(self, service, length=1000):
        draft = service.start(["阿岩", "小帅"], "normal", length)
        while draft.phase != "ready":
            draft = service.next_unit(draft.id)
        return draft

    def test_rewrite_requires_requirement(self):
        service, _ = self.make()
        draft = self.finish(service)
        with self.assertRaises(ConfigError):
            service.rewrite(draft.id, "   ")

    def test_rewrite_needs_body(self):
        service, _ = self.make()
        draft = service.start(["阿岩"], "normal", 500)
        with self.assertRaises(ConfigError):
            service.rewrite(draft.id, "改快一点")

    def test_rewrite_runs_segment_by_segment(self):
        service, fake = self.make()
        draft = self.finish(service)
        draft = service.rewrite(draft.id, "把结尾改得更好笑")
        self.assertEqual(draft.phase, "rewriting")
        self.assertEqual(draft.rounds, 1)
        snap = service.get(draft.id).snapshot()
        total = snap["total"]
        self.assertGreaterEqual(total, 1)
        self.assertEqual(snap["done"], 0)
        steps = 0
        while draft.phase != "ready":
            draft = service.next_unit(draft.id)
            steps += 1
            self.assertLessEqual(steps, 12)
        self.assertEqual(steps, total)
        self.assertEqual(draft.rounds, 1)
        self.assertTrue(all("重写段" in part for part in draft.segments))
        self.assertIn("把结尾改得更好笑", fake.calls[-1])

    def test_rewrite_keeps_old_body_until_done(self):
        service, _ = self.make()
        draft = self.finish(service)
        old = draft.body
        mid = service.rewrite(draft.id, "再离奇一点")
        self.assertEqual(mid.body, old)  # 重写没完成前还能看原文
        self.assertEqual(mid.phase, "rewriting")

    def test_manual_body_overrides(self):
        service, _ = self.make()
        draft = self.finish(service)
        draft = service.set_body(draft.id, "第一段手改。\n\n第二段手改。")
        self.assertEqual(len(draft.segments), 2)
        self.assertEqual(draft.phase, "ready")
        self.assertIn("手改", draft.body)

    def test_empty_manual_body(self):
        service, _ = self.make()
        draft = self.finish(service)
        with self.assertRaises(ConfigError):
            service.set_body(draft.id, "")


class SaveTest(ScriptCase):
    def make(self):
        service = ManuscriptService(self.settings)
        fake = FakeScriptClient()
        service.client_factory = lambda cfg: fake
        return service, fake

    def finish(self, service):
        draft = service.start(["阿岩", "小美"], "weird", 1000)
        while draft.phase != "ready":
            draft = service.next_unit(draft.id)
        return draft

    def test_save_writes_chinese_keys(self):
        service, _ = self.make()
        draft = self.finish(service)
        manuscript, saved = service.save(draft.id)
        path = ManuscriptStore(self.settings).path(manuscript.name)
        self.assertTrue(path.is_file())
        raw = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(raw["标题"], "卡通世界的第一夜")
        self.assertEqual(raw["角色"], ["阿岩", "小美"])
        self.assertEqual(raw["劲爆等级"], "weird")
        self.assertEqual(raw["字数"], 1000)
        self.assertIn("正文", raw)
        self.assertEqual(saved.saved_name, manuscript.name)

    def test_save_custom_name(self):
        service, _ = self.make()
        draft = self.finish(service)
        manuscript, _ = service.save(draft.id, "我的第一稿")
        self.assertEqual(manuscript.name, "我的第一稿")

    def test_save_overwrite_same_name(self):
        service, _ = self.make()
        draft = self.finish(service)
        manuscript, _ = service.save(draft.id)
        manuscript2, _ = service.save(draft.id, manuscript.name)
        self.assertEqual(manuscript2.created_at, manuscript.created_at)

    def test_save_empty_body(self):
        service, _ = self.make()
        draft = service.start(["阿岩"], "normal", 500)
        with self.assertRaises(ConfigError):
            service.save(draft.id)

    def test_list_get_delete_saved(self):
        service, _ = self.make()
        draft = self.finish(service)
        service.save(draft.id, "第一篇")
        rows = service.list_saved()
        self.assertEqual(rows[0]["name"], "第一篇")
        self.assertEqual(service.get_saved("第一篇").characters, ["阿岩", "小美"])
        service.delete_saved("第一篇")
        self.assertEqual(service.list_saved(), [])
        with self.assertRaises(NotFoundError):
            service.get_saved("第一篇")

    def test_saved_file_broken_json_is_skipped_in_list(self):
        path = ManuscriptStore(self.settings).path("坏稿")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("{坏掉的", encoding="utf-8")
        service, _ = self.make()
        self.assertEqual(service.list_saved(), [])
        with self.assertRaises(ConfigError):
            service.get_saved("坏稿")

    def test_discard_removes_draft(self):
        service, _ = self.make()
        draft = self.finish(service)
        service.discard(draft.id)
        self.assertEqual(service.list_drafts(), [])
        with self.assertRaises(NotFoundError):
            service.get(draft.id)

    def test_drafts_are_memory_only(self):
        service, _ = self.make()
        draft = self.finish(service)
        fresh = ManuscriptService(self.settings)
        self.assertEqual(fresh.list_drafts(), [])
        self.assertEqual(fresh.list_saved(), [])
        with self.assertRaises(NotFoundError):
            fresh.get(draft.id)


class ManuscriptApiTest(ScriptCase):
    def setUp(self):
        super().setUp()
        self.app = create_app(self.settings)
        self.fake = FakeScriptClient()
        self.app.state.services.manuscript.client_factory = lambda cfg: self.fake
        self.client = TestClient(self.app)

    def tearDown(self):
        self.client.close()
        super().tearDown()

    def activate(self):
        resp = self.client.post("/api/config?test=false&activate=true",
                                json={"type": "ollama", "model": "fake:latest"})
        self.assertEqual(resp.status_code, 201, resp.text)

    def start(self, **kwargs):
        payload = {"characters": ["阿岩"], "intensity": "normal", "length": 1000,
                   "reference_kind": "none"}
        payload.update(kwargs)
        resp = self.client.post("/api/community/manuscripts/start", json=payload)
        self.assertEqual(resp.status_code, 200, resp.text)
        return resp.json()["draft"]

    def finish(self, draft):
        for _ in range(12):
            resp = self.client.post(f"/api/community/manuscripts/{draft['id']}/next")
            self.assertEqual(resp.status_code, 200, resp.text)
            draft = resp.json()["draft"]
            if draft["phase"] == "ready":
                break
        self.assertEqual(draft["phase"], "ready")
        return draft

    def test_openapi_paths(self):
        paths = self.client.get("/openapi.json").json()["paths"]
        for path in ("/api/community/manuscripts", "/api/community/manuscripts/start",
                     "/api/community/manuscripts/{draft_id}",
                     "/api/community/manuscripts/{draft_id}/next",
                     "/api/community/manuscripts/{draft_id}/rewrite",
                     "/api/community/manuscripts/{draft_id}/body",
                     "/api/community/manuscripts/{draft_id}/save"):
            self.assertIn(path, paths)

    def test_panel_payload(self):
        body = self.client.get("/api/community/manuscripts").json()
        self.assertEqual(body["drafts"], [])
        self.assertEqual(body["saved"], [])
        self.assertEqual(body["lengths"], [500, 1000, 2000, 5000])
        self.assertEqual([level["key"] for level in body["levels"]],
                         ["normal", "hot", "weird", "mad"])
        self.assertEqual([kind["key"] for kind in body["references"]["kinds"]],
                         ["none", "story", "worldview", "text"])
        self.assertEqual(body["references"]["stories"][0]["name"], "冬泳")
        self.assertEqual(body["references"]["worldviews"][0]["name"], "卡通世界")

    def test_full_flow(self):
        self.activate()
        draft = self.start(length=1000)
        self.assertEqual(draft["total"], 2)
        draft = self.finish(draft)
        self.assertGreater(draft["body_length"], 0)
        # 打回
        resp = self.client.post(f"/api/community/manuscripts/{draft['id']}/rewrite",
                                json={"requirement": "结尾更荒诞一点"})
        self.assertEqual(resp.status_code, 200)
        draft = self.finish(resp.json()["draft"])
        self.assertEqual(draft["rounds"], 1)
        # 手动改 + 保存
        resp = self.client.put(f"/api/community/manuscripts/{draft['id']}/body",
                               json={"body": "手改后的第一段。\n\n手改后的第二段。"})
        self.assertEqual(resp.status_code, 200)
        resp = self.client.post(f"/api/community/manuscripts/{draft['id']}/save",
                                json={"name": "卡通夜"})
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.json()["manuscript"]["标题"], "卡通夜")
        self.assertEqual(resp.json()["saved"][0]["name"], "卡通夜")
        # 读已保存
        got = self.client.get("/api/community/manuscripts/saved/卡通夜").json()
        self.assertIn("手改后的第一段", got["正文"])
        # 丢弃草稿
        self.assertEqual(
            self.client.delete(f"/api/community/manuscripts/{draft['id']}").status_code, 200)
        self.assertEqual(self.client.get("/api/community/manuscripts").json()["drafts"], [])

    def test_start_requires_llm(self):
        bare = configure(os.path.join(self.tmp, "no-config"))
        CharacterStore(bare).create(Character(name="小帅", catchphrase="", style=""))
        app = create_app(bare)
        client = TestClient(app)
        try:
            resp = client.post("/api/community/manuscripts/start",
                               json={"characters": ["小帅"], "length": 500})
            self.assertEqual(resp.status_code, 400)
            self.assertIn("LLM", resp.json()["detail"].upper())
        finally:
            client.close()
            configure(self.tmp)

    def test_bad_length_is_422(self):
        self.activate()
        resp = self.client.post("/api/community/manuscripts/start",
                                json={"characters": ["阿岩"], "length": 700})
        self.assertEqual(resp.status_code, 422)

    def test_four_characters_is_422(self):
        self.activate()
        resp = self.client.post("/api/community/manuscripts/start",
                                json={"characters": ["阿岩", "小帅", "小美", "第四人"]})
        self.assertEqual(resp.status_code, 422)

    def test_unknown_character_is_404(self):
        self.activate()
        resp = self.client.post("/api/community/manuscripts/start",
                                json={"characters": ["查无此人"], "length": 500})
        self.assertEqual(resp.status_code, 404)

    def test_rewrite_empty_requirement_is_422(self):
        self.activate()
        draft = self.finish(self.start(length=500))
        resp = self.client.post(f"/api/community/manuscripts/{draft['id']}/rewrite",
                                json={"requirement": ""})
        self.assertEqual(resp.status_code, 422)

    def test_unknown_draft_is_404(self):
        self.assertEqual(self.client.get("/api/community/manuscripts/nope").status_code, 404)

    def test_saved_conflict(self):
        self.activate()
        draft = self.finish(self.start(length=500))
        self.assertEqual(
            self.client.post(f"/api/community/manuscripts/{draft['id']}/save",
                             json={"name": "第一稿"}).status_code, 200)
        other = self.finish(self.start(length=500))
        resp = self.client.post(f"/api/community/manuscripts/{other['id']}/save",
                                json={"name": "第一稿"})
        self.assertEqual(resp.status_code, 409)

    def test_delete_saved(self):
        self.activate()
        draft = self.finish(self.start(length=500))
        self.client.post(f"/api/community/manuscripts/{draft['id']}/save", json={"name": "待删稿"})
        self.assertEqual(self.client.delete("/api/community/manuscripts/saved/待删稿").status_code, 200)
        self.assertEqual(self.client.get("/api/community/manuscripts/saved").json()["saved"], [])

    def test_health_reports_scripts(self):
        self.activate()
        draft = self.finish(self.start(length=500))
        self.client.post(f"/api/community/manuscripts/{draft['id']}/save", json={"name": "健康稿"})
        body = self.client.get("/api/health").json()
        self.assertEqual(body["manuscript_count"], 1)
        self.assertEqual(body["draft_count"], 1)


if __name__ == "__main__":
    unittest.main()
