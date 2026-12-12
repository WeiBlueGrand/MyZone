# -*- coding: utf-8 -*-
"""多元宇宙 · 故事书服务层测试（离线）：提炼、成书、改名、开书、旁白续写。"""

import json
import os
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.path.join(ROOT, "src")
sys.path.insert(0, SRC)

from myzone.characters import CharacterStore
from myzone.config import configure
from myzone.configstore import ConfigStore
from myzone.errors import ConflictError, ConfigError, LLMError, NotFoundError
from myzone.models import Character, Event, LLMConfig
from myzone.stories import (
    StoryService,
    StoryStore,
    clean_story_name,
    parse_story_extraction,
)

STORY_JSON = '{"title":"湖边冬泳","core_logic":"冬天跳进湖里，用一次硬扛换一身热","rules":["怕冷的人难以接受","水冷，不能久泡"],"stages":["被怂恿","下水前犹豫","入水","上岸"],"tone":"冷冽里带一点逞强"}'

OPENING = "旁白：湖面冒着白气，风把芦苇吹得哗哗响。\n阿岩：反正闲着也是闲着，要不去水里游游？"


class FakeClient:
    """假 LLM：可切换回复，记录每次调用"""

    def __init__(self, reply="（模型回复）"):
        self.reply = reply
        self.calls: list[list[dict]] = []

    def chat(self, messages):
        msgs = [dict(m) if isinstance(m, dict) else m.model_dump() for m in messages]
        self.calls.append(msgs)
        if isinstance(self.reply, Exception):
            raise self.reply
        return self.reply


class StoryCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = self._tmp.name
        self.settings = configure(self.tmp)
        CharacterStore(self.settings).create(
            Character(name="阿岩", catchphrase="啊", style="神秘",
                      events=[Event(name="理想房东", description="把公寓交给主角管理")])
        )
        ConfigStore(self.settings).activate(LLMConfig(type="ollama", model="fake:latest"))

    def tearDown(self):
        configure(None)
        self._tmp.cleanup()


class StoryParseTest(unittest.TestCase):
    def test_parse_plain_json(self):
        core, title = parse_story_extraction(STORY_JSON)
        self.assertEqual(title, "湖边冬泳")
        self.assertIn("硬扛", core.core_logic)
        self.assertEqual(core.rules[1], "水冷，不能久泡")
        self.assertEqual(len(core.stages), 4)
        self.assertIn("逞强", core.tone)

    def test_parse_code_fence(self):
        core, title = parse_story_extraction("```json\n" + STORY_JSON + "\n```")
        self.assertEqual(title, "湖边冬泳")
        self.assertEqual(len(core.rules), 2)

    def test_parse_chinese_keys(self):
        raw = '{"书名":"停电夜","核心逻辑":"灯灭了才看得见彼此","规则":["不能点蜡烛"],"阶段":["摸黑"],"基调":"闷热"}'
        core, title = parse_story_extraction(raw)
        self.assertEqual(title, "停电夜")
        self.assertEqual(core.core_logic, "灯灭了才看得见彼此")

    def test_parse_labelled_text(self):
        raw = (
            "书名：冬日之浴\n\n"
            "核心逻辑：冬泳是在极低温的水里游泳，用一次硬扛换一身热。\n\n"
            "规则：1. 水温在 0℃ 以下；2. 不能久泡；3. 小心呛咳。\n\n"
            "阶段：1. 被怂恿 - 朋友劝说；2. 下水前的犹豫 - 主角迟疑；3. 淡水惊喜。\n\n"
            "叙事基调：带着自我发现的幽默。"
        )
        core, title = parse_story_extraction(raw)
        self.assertEqual(title, "冬日之浴")
        self.assertIn("硬扛", core.core_logic)
        self.assertEqual(len(core.rules), 3)
        self.assertEqual(core.rules[0], "水温在 0℃ 以下")
        self.assertEqual(len(core.stages), 3)
        self.assertIn("被怂恿", core.stages[0])
        self.assertIn("幽默", core.tone)
    def test_parse_fallback_on_garbage(self):
        core, title = parse_story_extraction("模型这次没按格式回答", "冬泳描述")
        self.assertIn("没按格式", core.core_logic)
        self.assertEqual(title, "")
        self.assertEqual(core.rules, [])

    def test_clean_name(self):
        self.assertEqual(clean_story_name("a/b:c"), "a_b_c")
        self.assertEqual(clean_story_name("  《冬泳》  "), "《冬泳》")
        self.assertEqual(clean_story_name("   "), "")
        self.assertEqual(len(clean_story_name("长" * 80)), 64)


class StoryStoreTest(StoryCase):
    def setUp(self):
        super().setUp()
        self.store = StoryStore(self.settings)
        self.core = parse_story_extraction(STORY_JSON)[0]

    def make(self, name="冬泳"):
        from myzone.models import Story

        return Story(name=name, source_text="冬泳是人们在冬天去水里游泳。", core=self.core)

    def test_create_get_list_delete(self):
        story = self.store.create(self.make())
        self.assertEqual(story.name, "冬泳")
        self.assertEqual(self.store.list_names(), ["冬泳"])
        self.assertIn("硬扛", self.store.get("冬泳").core.core_logic)
        self.store.delete("冬泳")
        self.assertEqual(self.store.list_names(), [])

    def test_disk_uses_chinese_keys(self):
        self.store.create(self.make())
        raw = json.loads((self.settings.stories_dir / "冬泳.json").read_text(encoding="utf-8"))
        self.assertEqual(set(raw.keys()), {"名称", "原文", "核心", "登场人物", "创建时间", "更新时间"})
        self.assertEqual(set(raw["核心"].keys()), {"核心逻辑", "规则", "阶段", "基调"})

    def test_conflict(self):
        self.store.create(self.make())
        with self.assertRaises(ConflictError):
            self.store.create(self.make())

    def test_missing_is_404(self):
        with self.assertRaises(NotFoundError):
            self.store.get("不存在")

    def test_rename_moves_file(self):
        self.store.create(self.make())
        story = self.store.get("冬泳")
        story.name = "湖边冬泳"
        self.store.save(story, rename_from="冬泳")
        self.assertEqual(self.store.list_names(), ["湖边冬泳"])
        self.assertFalse((self.settings.stories_dir / "冬泳.json").exists())

    def test_rename_conflict(self):
        self.store.create(self.make("甲"))
        self.store.create(self.make("乙"))
        story = self.store.get("甲")
        story.name = "乙"
        with self.assertRaises(ConflictError):
            self.store.save(story, rename_from="甲")

    def test_broken_json_is_400(self):
        (self.settings.stories_dir / "坏书.json").write_text("{oops", encoding="utf-8")
        with self.assertRaises(ConfigError):
            self.store.get("坏书")

class StoryServiceTest(StoryCase):
    def make_service(self, client):
        return StoryService(self.settings, client_factory=lambda cfg: client)

    def test_create_story_extracts_core(self):
        client = FakeClient(STORY_JSON)
        service = self.make_service(client)
        text = "冬泳是人们在冬天去水里游泳，能让人强身健体，但怕冷的人有些难以接受。"
        story = service.create_story(text)
        self.assertEqual(story.name, "湖边冬泳")
        self.assertEqual(story.source_text, text)
        self.assertEqual(len(client.calls), 1)
        self.assertIn("冬泳是人们在冬天", client.calls[0][0]["content"])
        self.assertIn("core_logic", client.calls[0][0]["content"])

    def test_create_with_given_name_and_conflict(self):
        service = self.make_service(FakeClient(STORY_JSON))
        service.create_story("冬泳", "我的一本")
        self.assertEqual(service.get_story("我的一本").name, "我的一本")
        with self.assertRaises(ConflictError):
            service.create_story("冬泳二", "我的一本")

    def test_create_empty_text(self):
        with self.assertRaises(ConfigError):
            self.make_service(FakeClient(STORY_JSON)).create_story("   ")

    def test_create_without_active_config(self):
        ConfigStore(self.settings).delete("active_config.json")
        with self.assertRaises(ConfigError):
            self.make_service(FakeClient(STORY_JSON)).create_story("冬泳")

    def test_open_session_then_expand(self):
        client = FakeClient(STORY_JSON)
        service = self.make_service(client)
        story = service.create_story("冬泳描述")
        client.reply = OPENING
        session = service.open_session(story.name, "阿岩")

        self.assertEqual([m.role for m in session.messages], ["system", "assistant"])
        system = session.messages[0].content
        self.assertIn("湖边冬泳", system)
        self.assertIn("硬扛", system)
        self.assertIn("怕冷的人难以接受", system)
        self.assertIn("阿岩", system)
        self.assertNotIn("（核心逻辑）", system)
        self.assertIn("旁白：", session.messages[1].content)
        self.assertEqual(service.get_story(story.name).cast, ["阿岩"])

        turn = service.send(session.id, "我把外套一脱，先伸一只脚试了试水温")
        self.assertEqual(turn.message_count, 4)
        self.assertEqual(turn.reply, OPENING)
        self.assertEqual(service.get_session(session.id).messages[-2].role, "user")
        self.assertEqual(client.calls[-1][-1]["content"], "主角：我把外套一脱，先伸一只脚试了试水温")

    def test_opening_calls_client_with_opening_prompt(self):
        client = FakeClient(STORY_JSON)
        service = self.make_service(client)
        story = service.create_story("冬泳描述")
        client.reply = OPENING
        service.open_session(story.name, "阿岩")
        self.assertEqual(len(client.calls), 2)
        self.assertIn("第一个画面", client.calls[1][-1]["content"])

    def test_open_unknown_story(self):
        with self.assertRaises(NotFoundError):
            self.make_service(FakeClient()).open_session("没有这本书", "阿岩")

    def test_open_unknown_character(self):
        service = self.make_service(FakeClient(STORY_JSON))
        story = service.create_story("冬泳描述", "冬泳")
        with self.assertRaises(NotFoundError):
            service.open_session(story.name, "没有这个人")

    def test_cast_does_not_duplicate(self):
        client = FakeClient(STORY_JSON)
        service = self.make_service(client)
        story = service.create_story("冬泳描述", "冬泳")
        client.reply = OPENING
        service.open_session("冬泳", "阿岩")
        service.open_session("冬泳", "阿岩")
        self.assertEqual(service.get_story("冬泳").cast, ["阿岩"])

    def test_llm_error_rolls_back_user_message(self):
        client = FakeClient(STORY_JSON)
        service = self.make_service(client)
        story = service.create_story("冬泳描述", "冬泳")
        client.reply = OPENING
        session = service.open_session(story.name, "阿岩")
        client.reply = LLMError("模型挂了")
        with self.assertRaises(LLMError):
            service.send(session.id, "我下水了")
        self.assertEqual(len(service.get_session(session.id).messages), 2)

    def test_sessions_list_and_delete(self):
        client = FakeClient(STORY_JSON)
        service = self.make_service(client)
        story = service.create_story("冬泳描述", "冬泳")
        client.reply = OPENING
        session = service.open_session(story.name, "阿岩")
        self.assertEqual(len(service.list_sessions()), 1)
        service.delete_session(session.id)
        with self.assertRaises(NotFoundError):
            service.get_session(session.id)

    def test_client_is_cached(self):
        created = []

        def factory(cfg):
            created.append(cfg)
            return FakeClient(STORY_JSON)

        service = StoryService(self.settings, client_factory=factory)
        service.create_story("冬泳")
        service.create_story("第二段事件", "第二本")
        self.assertEqual(len(created), 1)

    def test_update_story_and_rename(self):
        service = self.make_service(FakeClient(STORY_JSON))
        story = service.create_story("冬泳描述", "冬泳")
        story.core.rules.append("新加一条规则")
        saved = service.update_story("冬泳", story)
        self.assertEqual(saved.name, "冬泳")
        self.assertIn("新加一条规则", service.get_story("冬泳").core.rules)

        story.name = "湖边冬泳"
        service.update_story("冬泳", story)
        self.assertEqual(service.store.list_names(), ["湖边冬泳"])