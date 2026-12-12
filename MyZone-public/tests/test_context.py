# -*- coding: utf-8 -*-
"""
本次重构新增/改动的行为测试：
- 历史裁剪（context.trim_history）
- 五个玩法共用一个客户端缓存（deps.Services）
- 写稿同一篇不许并发推进（不再整段占锁，改用 in-flight 标记）
- 换数据目录不影响提示词模板（MYZONE_HOME 只搬数据）

运行: python -m unittest discover -s tests -v
"""

import os
import sys
import tempfile
import threading
import time
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.path.join(ROOT, "src")
sys.path.insert(0, SRC)

from myzone.characters import CharacterStore
from myzone.chat import ChatService
from myzone.config import Settings, configure
from myzone.configstore import ConfigStore
from myzone.context import DEFAULT_HISTORY_CHARS, MIN_KEEP, TRIM_NOTE, trim_history
from myzone.errors import ConfigError
from myzone.models import Character, ChatMessage, Event, LLMConfig, Story, StoryCore


class FakeClient:
    def __init__(self, reply="（回复）"):
        self.reply = reply
        self.calls = []

    def chat(self, messages):
        self.calls.append([dict(m) if isinstance(m, dict) else m.model_dump() for m in messages])
        return self.reply


class TrimHistoryTest(unittest.TestCase):
    def _msgs(self, n, size=100):
        return [ChatMessage(role="system", content="你是角色")] + [
            ChatMessage(role="user" if i % 2 == 0 else "assistant", content="字" * size)
            for i in range(n)
        ]

    def test_short_history_untouched(self):
        msgs = self._msgs(3)
        self.assertEqual(len(trim_history(msgs, budget=10000)), len(msgs))

    def test_long_history_keeps_system_and_latest(self):
        msgs = self._msgs(40, size=200)
        out = trim_history(msgs, budget=1000)
        self.assertEqual(out[0].role, "system")
        self.assertEqual(out[0].content, "你是角色")
        self.assertEqual(out[1].content, TRIM_NOTE)      # 截断处有提示
        self.assertEqual(out[-1].content, msgs[-1].content)  # 最新一条一定在
        self.assertLess(len(out), len(msgs))
        self.assertLessEqual(sum(len(m.content) for m in out[2:]), 1000 + 200)

    def test_at_least_min_keep(self):
        msgs = self._msgs(6, size=5000)
        out = trim_history(msgs, budget=1)
        self.assertEqual(len(out), 1 + 1 + MIN_KEEP)     # system + 提示 + MIN_KEEP 条

    def test_dict_messages_stay_dict(self):
        msgs = [{"role": "system", "content": "s"}] + [
            {"role": "user", "content": "字" * 400} for _ in range(20)
        ]
        out = trim_history(msgs, budget=500)
        self.assertIsInstance(out[0], dict)
        self.assertEqual(out[1]["content"], TRIM_NOTE)

    def test_env_budget(self):
        os.environ["MYZONE_HISTORY_CHARS"] = "300"
        try:
            from myzone.context import history_budget
            self.assertEqual(history_budget(), 300)
        finally:
            os.environ.pop("MYZONE_HISTORY_CHARS", None)
            from myzone.context import history_budget
            self.assertEqual(history_budget(), DEFAULT_HISTORY_CHARS)


class ChatTrimTest(unittest.TestCase):
    """会话里留全量，发给模型的是裁剪后的"""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.settings = configure(self._tmp.name)
        ConfigStore(self.settings).activate(LLMConfig(type="ollama", model="fake:latest"))
        CharacterStore(self.settings).create(
            Character(name="小吉", catchphrase="啊", style="友好",
                      events=[Event(name="日常", description="在家")])
        )
        self.service = ChatService(self.settings)
        self.fake = FakeClient("好的")
        self.service.client_factory = lambda cfg: self.fake
        os.environ["MYZONE_HISTORY_CHARS"] = "400"

    def tearDown(self):
        os.environ.pop("MYZONE_HISTORY_CHARS", None)
        configure(None)
        self._tmp.cleanup()

    def test_long_chat_trims_payload_but_keeps_session(self):
        session = self.service.create_session("小吉")
        for i in range(20):
            self.service.send(session.id, f"第 {i} 句" + "字" * 100)
        last_payload = self.fake.calls[-1]
        full = self.service.get_session(session.id)
        self.assertEqual(len(full.messages), 1 + 20 * 2)          # 1 system + 20 问 20 答
        self.assertLess(len(last_payload), len(full.messages))    # 发出去的更短
        self.assertIn(TRIM_NOTE, [m["content"] for m in last_payload])
        self.assertNotIn("第 0 句", "".join(m["content"] for m in last_payload))


class SharedClientCacheTest(unittest.TestCase):
    def test_all_services_share_one_cache(self):
        from api.deps import Services
        with tempfile.TemporaryDirectory() as tmp:
            services = Services(Settings(tmp))
            self.assertIs(services.chat.clients, services.manuscript.clients)
            self.assertIs(services.story.clients, services.director.clients)
            self.assertIs(services.community.clients, services.chat.clients)


class PromptsStayWithCodeTest(unittest.TestCase):
    """MYZONE_HOME 换的是数据目录，提示词模板不跟着走（旧版本这里会全崩）"""

    def test_prompts_dir_independent_of_data_root(self):
        from myzone.prompts import load_template
        with tempfile.TemporaryDirectory() as tmp:
            settings = Settings(tmp)
            self.assertNotEqual(settings.prompts_dir, settings.root)
            self.assertTrue(settings.prompts_ready())
            self.assertIn("（角色名）", load_template("初始提示词.txt", settings))


class ManuscriptConcurrencyTest(unittest.TestCase):
    """写稿时不再整段占锁：模型调用期间，别的操作能照常进行；同一篇不许并发推进"""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.settings = configure(self._tmp.name)
        ConfigStore(self.settings).activate(LLMConfig(type="ollama", model="fake:latest"))
        CharacterStore(self.settings).create(
            Character(name="小吉", catchphrase="啊", style="友好",
                      events=[Event(name="日常", description="在家")])
        )

    def tearDown(self):
        configure(None)
        self._tmp.cleanup()

    def test_other_operations_not_blocked_during_write(self):
        from myzone.manuscript import ManuscriptService

        service = ManuscriptService(self.settings)
        holder = {}

        class SlowClient:
            def chat(self, messages):
                # 模型还在"写"的时候，去读草稿列表 / 读另一篇草稿
                holder["listed"] = service.list_drafts()
                return "写出来的正文。"

        service.client_factory = lambda cfg: SlowClient()
        started = time.time()
        draft = service.start(characters=["小吉"], length=500)
        holder.clear()
        result = service.next_unit(draft.id)
        self.assertLess(time.time() - started, 5)
        self.assertEqual(result.phase, "ready")
        self.assertEqual(len(holder["listed"]), 1)

    def test_same_draft_cannot_advance_twice(self):
        from myzone.manuscript import ManuscriptService

        service = ManuscriptService(self.settings)
        holder = {}

        class ReentrantClient:
            def chat(self, messages):
                draft_id = holder.get("draft_id")
                if draft_id and not holder.get("reentered"):
                    holder["reentered"] = True
                    try:
                        service.next_unit(draft_id)   # 自己还在写，再点一次应被挡住
                    except ConfigError:
                        holder["blocked"] = True
                    else:
                        holder["blocked"] = False
                return "写出来的正文。"

        service.client_factory = lambda cfg: ReentrantClient()
        draft = service.start(characters=["小吉"], length=2000)  # 2000 -> 3 段，还有下一段
        holder["draft_id"] = draft.id
        service.next_unit(draft.id)
        self.assertTrue(holder.get("blocked"))


if __name__ == "__main__":
    unittest.main()
