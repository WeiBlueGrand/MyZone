# -*- coding: utf-8 -*-
"""服务层单元测试（离线）：不访问 Ollama / 网络，模型调用一律用假客户端。

运行: python -m unittest discover -s tests -v
"""

import json
import os
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.path.join(ROOT, "src")
sys.path.insert(0, SRC)

from pydantic import ValidationError

from myzone.characters import CharacterStore, validate_name
from myzone.chat import ChatService
from myzone.config import configure
from myzone.configstore import ConfigStore
from myzone.errors import ConflictError, ConfigError, LLMError, NotFoundError
from myzone.models import Character, ChatMessage, Event, LLMConfig
from myzone.prompts import build_invitation_prompt, build_system_prompt


class FakeClient:
    """假 LLM：记录调用，返回固定文本或抛出指定异常"""

    def __init__(self, reply="（角色回复）"):
        self.reply = reply
        self.calls: list[list[dict]] = []

    def chat(self, messages):
        msgs = [dict(m) if isinstance(m, dict) else m.model_dump() for m in messages]
        self.calls.append(msgs)
        if isinstance(self.reply, Exception):
            raise self.reply
        return self.reply


class TempDataCase(unittest.TestCase):
    """每个用例一套独立的 config / characters / prompts 目录"""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = self._tmp.name
        self.settings = configure(self.tmp)

    def tearDown(self):
        configure(None)  # 复位全局 Settings
        self._tmp.cleanup()

    def activate_ollama(self, model="fake:latest"):
        cfg = LLMConfig(type="ollama", model=model)
        ConfigStore(self.settings).activate(cfg)
        return cfg


class LLMConfigTest(TempDataCase):
    def test_api_missing_model(self):
        with self.assertRaises(ValidationError):
            LLMConfig(type="api", api_url="http://x/v1")

    def test_ollama_defaults_base_url(self):
        cfg = LLMConfig(type="ollama", model="dolphin3:latest")
        self.assertEqual(cfg.base_url, "http://localhost:11434")

    def test_gguf_requires_existing_file(self):
        with self.assertRaises(ValidationError):
            LLMConfig(type="gguf", gguf_path=os.path.join(self.tmp, "nope.gguf"))

    def test_public_dict_masks_key(self):
        cfg = LLMConfig(type="api", api_url="http://x/v1", api_key="sk-1234567890abcdef", model="m")
        masked = cfg.public_dict()["api_key"]
        self.assertEqual(masked, "sk-123...cdef")


class CharacterStoreTest(TempDataCase):
    def setUp(self):
        super().setUp()
        self.store = CharacterStore(self.settings)

    def test_create_list_get_delete(self):
        role = Character(name="小吉", catchphrase="啊", style="友好",
                         events=[Event(name="借杯子", description="来借个杯子")])
        self.store.create(role)
        self.assertEqual(self.store.list_names(), ["小吉"])
        got = self.store.get("小吉")
        self.assertEqual(got.catchphrase, "啊")
        self.assertEqual(got.events[0].name, "借杯子")
        self.store.delete("小吉")
        self.assertEqual(self.store.list_names(), [])

    def test_disk_uses_chinese_keys(self):
        self.store.create(Character(name="甲", catchphrase="嗯"))
        raw = json.loads((self.settings.characters_dir / "甲.json").read_text(encoding="utf-8"))
        self.assertEqual(set(raw.keys()), {"name", "口头禅", "语言风格", "事件"})

    def test_conflict_on_duplicate(self):
        self.store.create(Character(name="甲"))
        with self.assertRaises(ConflictError):
            self.store.create(Character(name="甲"))

    def test_reject_path_traversal(self):
        for bad in ("../evil", "a/b", "..", "a\\b"):
            with self.assertRaises(ConfigError):
                validate_name(bad)

    def test_get_missing(self):
        with self.assertRaises(NotFoundError):
            self.store.get("不存在")

    def test_update_overwrites(self):
        self.store.create(Character(name="甲", style="冷淡"))
        self.store.save(Character(name="甲", style="热情"))
        self.assertEqual(self.store.get("甲").style, "热情")


class ConfigStoreTest(TempDataCase):
    def setUp(self):
        super().setUp()
        self.store = ConfigStore(self.settings)

    def test_status_no_active(self):
        ok, reason = self.store.active_status()
        self.assertFalse(ok)
        self.assertIn("尚未激活", reason)

    def test_status_broken_json(self):
        self.settings.active_config_path.write_text("{oops", encoding="utf-8")
        ok, reason = self.store.active_status()
        self.assertFalse(ok)
        self.assertIn("JSON", reason)

    def test_status_invalid_fields(self):
        self.settings.active_config_path.write_text('{"type": "api", "api_url": "u"}', encoding="utf-8")
        ok, reason = self.store.active_status()
        self.assertFalse(ok)
        self.assertIn("model", reason)

    def test_activate_and_read(self):
        self.activate_ollama()
        ok, reason = self.store.active_status()
        self.assertTrue(ok, reason)
        self.assertEqual(self.store.get_active().model, "fake:latest")

    def test_save_list_delete(self):
        cfg = LLMConfig(type="ollama", model="m")
        name = self.store.save(cfg, "config_test.json")
        self.assertEqual(name, "config_test.json")
        self.assertEqual([n for n, _ in self.store.list_saved()], ["config_test.json"])
        self.store.delete(name)
        self.assertEqual(self.store.list_saved(), [])

    def test_delete_missing(self):
        with self.assertRaises(NotFoundError):
            self.store.delete("none.json")

    def test_connect_without_test(self):
        self.store.save(LLMConfig(type="ollama", model="m"), "c1.json")
        ok, message = self.store.connect("c1.json", test=False)
        self.assertTrue(ok)
        self.assertEqual(self.store.get_active().model, "m")

    def test_connect_with_failing_test(self):
        self.store.save(LLMConfig(type="api", api_url="http://127.0.0.1:9/v1", api_key="k", model="m"), "c2.json")
        ok, message = self.store.connect("c2.json", test=True)
        self.assertFalse(ok)
        self.assertFalse(self.settings.active_config_path.exists())


class ChatServiceTest(TempDataCase):
    def setUp(self):
        super().setUp()
        CharacterStore(self.settings).create(
            Character(name="阿岩", catchphrase="啊", style="神秘",
                      events=[Event(name="理想房东", description="把公寓交给主角管理")])
        )
        self.activate_ollama()
        self.client = FakeClient()
        self.service = ChatService(self.settings, client_factory=lambda cfg: self.client)

    def test_visit_session_starts_with_system_prompt(self):
        session = self.service.create_session("阿岩", "visit")
        self.assertEqual(len(session.messages), 1)
        self.assertEqual(session.messages[0].role, "system")
        self.assertIn("阿岩", session.messages[0].content)
        self.assertNotIn("（角色名）", session.messages[0].content)
        self.assertEqual(self.client.calls, [])

    def test_send_appends_and_returns_reply(self):
        session = self.service.create_session("阿岩")
        turn = self.service.send(session.id, "你好")
        self.assertEqual(turn.reply, "（角色回复）")
        self.assertEqual(turn.message_count, 3)
        self.assertEqual(self.service.get_session(session.id).messages[-1].role, "assistant")

    def test_invite_uses_client_for_opener(self):
        session = self.service.create_session("阿岩", "invite")
        self.assertEqual(len(self.client.calls), 1)
        self.assertEqual(session.messages[-1].role, "assistant")

    def test_client_is_cached_between_turns(self):
        created = []

        def factory(cfg):
            created.append(cfg)
            return FakeClient()

        service = ChatService(self.settings, client_factory=factory)
        session = service.create_session("阿岩")
        service.send(session.id, "一")
        service.send(session.id, "二")
        self.assertEqual(len(created), 1)

    def test_llm_error_rolls_back_user_message(self):
        session = self.service.create_session("阿岩")
        self.client.reply = LLMError("模型挂了")
        with self.assertRaises(LLMError):
            self.service.send(session.id, "你好")
        self.assertEqual(len(self.service.get_session(session.id).messages), 1)

    def test_unknown_session(self):
        with self.assertRaises(NotFoundError):
            self.service.get_session("nope")

    def test_delete_session(self):
        session = self.service.create_session("阿岩")
        self.service.delete_session(session.id)
        with self.assertRaises(NotFoundError):
            self.service.get_session(session.id)

    def test_complete_passthrough(self):
        reply = self.service.complete([ChatMessage(role="user", content="hi")])
        self.assertEqual(reply, "（角色回复）")

    def test_requires_active_config(self):
        ConfigStore(self.settings).delete("active_config.json")
        with self.assertRaises(ConfigError):
            ChatService(self.settings, client_factory=lambda cfg: FakeClient()).create_session("阿岩", "invite")


class PromptTest(TempDataCase):
    def test_placeholders_replaced(self):
        role = Character(name="阿岩", catchphrase="啊", events=[])
        system = build_system_prompt(role, "场景：公寓", self.settings)
        invite = build_invitation_prompt(role, self.settings)
        for placeholder in ("（角色名）", "（角色信息）", "（环境条件）"):
            self.assertNotIn(placeholder, system)
        for placeholder in ("（角色名）", "（角色信息）", "（口头禅）"):
            self.assertNotIn(placeholder, invite)
        self.assertIn("阿岩", system)


class BuiltinCharacterTest(TempDataCase):
    """内置角色（世界管理员）不能删，覆盖也去不掉保护标记"""

    def setUp(self):
        super().setUp()
        self.store = CharacterStore(self.settings)

    def _raw(self, name):
        return json.loads((self.settings.characters_dir / f"{name}.json").read_text(encoding="utf-8"))

    def test_flag_written_only_for_builtin(self):
        self.store.create(Character(name="普通"))
        self.store.create(Character(name="管理员", builtin=True))
        self.assertNotIn("内置", self._raw("普通"))
        self.assertTrue(self._raw("管理员")["内置"])

    def test_cannot_delete_builtin(self):
        self.store.create(Character(name="管理员", builtin=True))
        with self.assertRaises(ConflictError):
            self.store.delete("管理员")
        self.assertTrue((self.settings.characters_dir / "管理员.json").is_file())

    def test_cannot_strip_flag_by_overwrite(self):
        self.store.create(Character(name="管理员", builtin=True))
        saved = self.store.save(Character(name="管理员", catchphrase="改了", builtin=False))
        self.assertTrue(saved.builtin)
        self.assertTrue(self.store.get("管理员").builtin)

    def test_normal_still_deletable(self):
        self.store.create(Character(name="普通"))
        self.store.delete("普通")
        self.assertEqual(self.store.list_names(), [])

    def test_list_builtin(self):
        self.store.create(Character(name="普通"))
        self.store.create(Character(name="管理员", builtin=True))
        self.assertEqual(self.store.list_builtin(), ["管理员"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
