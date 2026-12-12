# -*- coding: utf-8 -*-
"""多元宇宙 · 导演模式测试（离线）：世界观 CRUD、开幕、导演/演员操作、action、free、cut。"""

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
from myzone.director import DirectorService, WorldviewStore, clean_worldview_name
from myzone.errors import ConfigError, ConflictError, LLMError, NotFoundError
from myzone.models import Character, Event, LLMConfig, Worldview

WORLD = "这是一个由卡通构成的世界，房子和云都长着眼睛。"
OPENING = "旁白：卡通世界的房子会自己眨眼睛。\n阿岩：这地方连墙都在看我。"


class FakeClient:
    """假 LLM：可随时换回复，记录每次调用"""

    def __init__(self, reply="（模型回复）"):
        self.reply = reply
        self.calls: list[list[dict]] = []

    def chat(self, messages):
        msgs = [dict(m) if isinstance(m, dict) else m.model_dump() for m in messages]
        self.calls.append(msgs)
        if isinstance(self.reply, Exception):
            raise self.reply
        return self.reply


class DirectorCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = self._tmp.name
        self.settings = configure(self.tmp)
        store = CharacterStore(self.settings)
        store.create(
            Character(name="阿岩", catchphrase="啊", style="神秘",
                      events=[Event(name="理想房东", description="把公寓交给主角管理")])
        )
        store.create(Character(name="阿岚", catchphrase="嗯哼", style="嘴毒"))
        ConfigStore(self.settings).activate(LLMConfig(type="ollama", model="fake:latest"))

    def tearDown(self):
        configure(None)
        self._tmp.cleanup()


class WorldviewStoreTest(DirectorCase):
    def setUp(self):
        super().setUp()
        self.store = WorldviewStore(self.settings)

    def make(self, name="卡通世界"):
        return Worldview(name=name, setting=WORLD, tone="荒诞")

    def test_create_get_list_delete(self):
        worldview = self.store.create(self.make())
        self.assertEqual(worldview.name, "卡通世界")
        self.assertEqual(self.store.list_names(), ["卡通世界"])
        self.assertIn("卡通", self.store.get("卡通世界").setting)
        self.store.delete("卡通世界")
        self.assertEqual(self.store.list_names(), [])

    def test_disk_uses_chinese_keys(self):
        self.store.create(self.make())
        raw = json.loads(
            (self.settings.worldviews_dir / "卡通世界.json").read_text(encoding="utf-8")
        )
        self.assertEqual(set(raw.keys()), {"名称", "设定", "基调", "创建时间", "更新时间"})
        self.assertEqual(raw["设定"], WORLD)

    def test_conflict(self):
        self.store.create(self.make())
        with self.assertRaises(ConflictError):
            self.store.create(self.make())

    def test_missing_is_404(self):
        with self.assertRaises(NotFoundError):
            self.store.get("不存在的世界")

    def test_rename_moves_file(self):
        self.store.create(self.make())
        worldview = self.store.get("卡通世界")
        worldview.name = "纸片世界"
        self.store.save(worldview, rename_from="卡通世界")
        self.assertEqual(self.store.list_names(), ["纸片世界"])
        self.assertFalse((self.settings.worldviews_dir / "卡通世界.json").exists())

    def test_rename_conflict(self):
        self.store.create(self.make("甲"))
        self.store.create(self.make("乙"))
        worldview = self.store.get("甲")
        worldview.name = "乙"
        with self.assertRaises(ConflictError):
            self.store.save(worldview, rename_from="甲")

    def test_broken_json_is_400(self):
        (self.settings.worldviews_dir / "坏世界.json").write_text("{oops", encoding="utf-8")
        with self.assertRaises(ConfigError):
            self.store.get("坏世界")

    def test_clean_name(self):
        self.assertEqual(clean_worldview_name("a/b:c"), "a_b_c")
        self.assertEqual(clean_worldview_name("   "), "")
        self.assertEqual(len(clean_worldview_name("长" * 80)), 64)


class DirectorServiceTest(DirectorCase):
    def make_service(self, client):
        return DirectorService(self.settings, client_factory=lambda cfg: client)

    def open(self, service, client, cast=None, participant=False, reply=OPENING):
        service.create_worldview(WORLD, "卡通世界", "荒诞")
        client.reply = reply
        return service.open_session("卡通世界", cast or ["阿岩"], participant)

    def test_create_worldview_auto_name(self):
        service = self.make_service(FakeClient())
        worldview = service.create_worldview(WORLD, None, "荒诞")
        self.assertTrue(worldview.name.startswith("这是一个由卡通构成的世界"))
        self.assertEqual(len(service.list_worldviews()), 1)
        self.assertEqual(service.list_worldviews()[0]["tone"], "荒诞")

    def test_create_worldview_empty_setting(self):
        with self.assertRaises(ConfigError):
            self.make_service(FakeClient()).create_worldview("   ")

    def test_create_worldview_conflict(self):
        service = self.make_service(FakeClient())
        service.create_worldview(WORLD, "卡通世界")
        with self.assertRaises(ConflictError):
            service.create_worldview(WORLD, "卡通世界")

    def test_update_worldview_and_rename(self):
        service = self.make_service(FakeClient())
        service.create_worldview(WORLD, "卡通世界")
        worldview = service.get_worldview("卡通世界")
        worldview.tone = "冷幽默"
        saved = service.update_worldview("卡通世界", worldview)
        self.assertEqual(saved.name, "卡通世界")
        self.assertEqual(service.get_worldview("卡通世界").tone, "冷幽默")

        worldview.name = "纸片世界"
        service.update_worldview("卡通世界", worldview)
        self.assertEqual(service.store.list_names(), ["纸片世界"])

    def test_open_session_prompt_and_opening(self):
        client = FakeClient()
        service = self.make_service(client)
        session = self.open(service, client)
        self.assertEqual([m.role for m in session.messages], ["system", "assistant"])
        system = session.messages[0].content
        self.assertIn("卡通构成的世界", system)
        self.assertIn("阿岩", system)
        self.assertIn("玩家是本场导演，不参演", system)
        self.assertNotIn("（世界观）", system)
        self.assertNotIn("（参演说明）", system)
        self.assertEqual(session.cast, ["阿岩"])
        self.assertFalse(session.participant)
        self.assertEqual(session.messages[1].content, OPENING)
        self.assertIn("第一个画面", client.calls[-1][-1]["content"])

    def test_open_with_participant(self):
        client = FakeClient()
        service = self.make_service(client)
        session = self.open(service, client, ["阿岩", "阿岚"], participant=True)
        self.assertTrue(session.participant)
        self.assertIn("玩家亲自参演", session.messages[0].content)
        self.assertIn("阿岚", session.messages[0].content)

    def test_open_worldview_missing(self):
        with self.assertRaises(NotFoundError):
            self.make_service(FakeClient()).open_session("没有的世界", ["阿岩"])

    def test_open_character_missing(self):
        service = self.make_service(FakeClient())
        service.create_worldview(WORLD, "卡通世界")
        with self.assertRaises(NotFoundError):
            service.open_session("卡通世界", ["查无此人"])

    def test_cast_limits_and_dedupe(self):
        service = self.make_service(FakeClient())
        service.create_worldview(WORLD, "卡通世界")
        with self.assertRaises(ConfigError):
            service.open_session("卡通世界", [])
        with self.assertRaises(ConfigError):
            service.open_session("卡通世界", ["阿岩", "阿岚", "阿岩", "阿岚", "外来甲", "外来乙"])
        session = service.open_session("卡通世界", ["阿岩", "阿岩", "阿岚"])
        self.assertEqual(session.cast, ["阿岩", "阿岚"])

    def test_player_as_director(self):
        client = FakeClient()
        service = self.make_service(client)
        session = self.open(service, client)
        client.reply = "旁白：阿岩蹲下去抓兔子。\n阿岩：我没吃过，你觉得这好吃吗"
        turn = service.player(session.id, "主角和阿岩打着游戏睡着了，醒来就在卡通世界")
        self.assertEqual(turn.reply, client.reply)
        self.assertEqual(client.calls[-1][-1]["content"], "导演：主角和阿岩打着游戏睡着了，醒来就在卡通世界")
        self.assertEqual(service.get_session(session.id).messages[-2].content.startswith("导演："), True)

    def test_player_as_participant(self):
        client = FakeClient()
        service = self.make_service(client)
        session = self.open(service, client, participant=True)
        client.reply = "旁白：路灯一闪。\n阿岩：你醒了？"
        service.player(session.id, "我揉了揉眼睛，问这是哪儿")
        self.assertEqual(client.calls[-1][-1]["content"], "主角：我揉了揉眼睛，问这是哪儿")

    def test_participant_can_still_direct(self):
        client = FakeClient()
        service = self.make_service(client)
        session = self.open(service, client, participant=True)
        client.reply = "旁白：雨点落在卡通云上。"
        service.player(session.id, "旁白：天色暗下来，卡通云开始下雨")
        self.assertEqual(client.calls[-1][-1]["content"], "旁白：天色暗下来，卡通云开始下雨")

    def test_action_prefixes_missing_character_line(self):
        client = FakeClient()
        service = self.make_service(client)
        session = self.open(service, client)
        client.reply = "（他把兔子举起来）你先说，这玩意算荤还是素？"
        turn = service.action(session.id, "阿岩")
        self.assertTrue(turn.reply.startswith("阿岩："))
        self.assertIn("导演点了「阿岩」", client.calls[-1][-1]["content"])

    def test_action_keeps_existing_line(self):
        client = FakeClient()
        service = self.make_service(client)
        session = self.open(service, client)
        client.reply = "旁白：兔子冒汗。\n阿岩：（举起兔子）算荤还是素？"
        turn = service.action(session.id, "阿岩")
        self.assertEqual(turn.reply, client.reply)

    def test_action_only_for_cast(self):
        client = FakeClient()
        service = self.make_service(client)
        session = self.open(service, client)
        with self.assertRaises(ConfigError):
            service.action(session.id, "局外人")

    def test_free_rounds_then_cut(self):
        client = FakeClient()
        service = self.make_service(client)
        session = self.open(service, client, ["阿岩", "阿岚"])
        client.reply = "旁白：兔子踢了他一脚。\n阿岩：嗷。\n阿岚：连兔子都嫌你。"
        first = service.free_step(session.id)
        self.assertEqual(first.mode, "free")
        self.assertEqual(first.free_round, 1)
        self.assertIn("自由演绎第1轮", client.calls[-1][-1]["content"])
        self.assertIn("阿岚", client.calls[-1][-1]["content"])
        second = service.free_step(session.id)
        self.assertEqual(second.free_round, 2)
        self.assertEqual(service.cut(session.id).mode, "idle")
        self.assertEqual(service.cut(session.id).free_round, 2)

    def test_player_after_free_returns_to_idle(self):
        client = FakeClient()
        service = self.make_service(client)
        session = self.open(service, client)
        client.reply = "旁白：雨停了。"
        service.free_step(session.id)
        turn = service.player(session.id, "让阿岩去屋檐下躲雨")
        self.assertEqual(turn.mode, "idle")

    def test_llm_error_rolls_back_user_message(self):
        client = FakeClient()
        service = self.make_service(client)
        session = self.open(service, client)
        before = len(service.get_session(session.id).messages)
        client.reply = LLMError("模型挂了")
        with self.assertRaises(LLMError):
            service.player(session.id, "随便说点什么")
        self.assertEqual(len(service.get_session(session.id).messages), before)

    def test_sessions_list_and_delete(self):
        client = FakeClient()
        service = self.make_service(client)
        session = self.open(service, client)
        self.assertEqual(len(service.list_sessions()), 1)
        service.delete_session(session.id)
        with self.assertRaises(NotFoundError):
            service.get_session(session.id)

    def test_client_is_cached(self):
        created = []

        def factory(cfg):
            created.append(cfg)
            return FakeClient(OPENING)

        service = DirectorService(self.settings, client_factory=factory)
        service.create_worldview(WORLD, "卡通世界")
        service.open_session("卡通世界", ["阿岩"])
        service.open_session("卡通世界", ["阿岚"])
        self.assertEqual(len(created), 1)


class DirectorApiTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = self._tmp.name
        self.settings = configure(self.tmp)
        store = CharacterStore(self.settings)
        store.create(Character(name="阿岩", catchphrase="啊", style="神秘"))
        store.create(Character(name="阿岚", catchphrase="嗯哼", style="嘴毒"))
        self.fake = FakeClient(OPENING)
        app = create_app(self.settings)
        app.state.services.director.client_factory = lambda cfg: self.fake
        self.client = TestClient(app)

    def tearDown(self):
        self.client.close()
        configure(None)
        self._tmp.cleanup()

    def activate(self):
        resp = self.client.post(
            "/api/config?test=false&activate=true",
            json={"type": "ollama", "model": "fake:latest"},
        )
        self.assertEqual(resp.status_code, 201, resp.text)

    def test_worldview_crud(self):
        resp = self.client.post("/api/worldviews", json={"setting": WORLD, "name": "卡通世界", "tone": "荒诞"})
        self.assertEqual(resp.status_code, 201, resp.text)
        self.assertEqual(resp.json()["name"], "卡通世界")

        self.assertEqual(self.client.get("/api/worldviews").json()["worldviews"][0]["name"], "卡通世界")
        self.assertEqual(self.client.get("/api/worldviews/卡通世界").json()["setting"], WORLD)
        self.assertEqual(self.client.post("/api/worldviews", json={"setting": WORLD, "name": "卡通世界"}).status_code, 409)

        wv = self.client.get("/api/worldviews/卡通世界").json()
        wv["name"] = "纸片世界"
        resp = self.client.put("/api/worldviews/卡通世界", json=wv)
        self.assertEqual(resp.status_code, 200, resp.text)
        self.assertEqual(self.client.get("/api/worldviews/纸片世界").status_code, 200)
        self.assertEqual(self.client.get("/api/worldviews/卡通世界").status_code, 404)

        self.assertEqual(self.client.delete("/api/worldviews/纸片世界").status_code, 200)
        self.assertEqual(self.client.post("/api/worldviews", json={"setting": ""}).status_code, 422)

    def test_open_needs_active_config(self):
        self.client.post("/api/worldviews", json={"setting": WORLD, "name": "卡通世界"})
        resp = self.client.post(
            "/api/director/sessions",
            json={"worldview": "卡通世界", "cast": ["阿岩"], "participant": False},
        )
        self.assertEqual(resp.status_code, 400)
        self.assertIn("LLM", resp.json()["detail"])

    def test_session_flow(self):
        self.activate()
        self.client.post("/api/worldviews", json={"setting": WORLD, "name": "卡通世界"})
        resp = self.client.post(
            "/api/director/sessions",
            json={"worldview": "卡通世界", "cast": ["阿岩", "阿岚"], "participant": True},
        )
        self.assertEqual(resp.status_code, 201, resp.text)
        session = resp.json()
        self.assertEqual(session["cast"], ["阿岩", "阿岚"])
        self.assertTrue(session["participant"])
        self.assertEqual(session["mode"], "idle")
        sid = session["id"]

        self.fake.reply = "旁白：兔子踢了他一脚。"
        resp = self.client.post(f"/api/director/sessions/{sid}/player", json={"content": "我蹲下去抓那只兔子"})
        self.assertEqual(resp.status_code, 200, resp.text)
        self.assertEqual(resp.json()["reply"], "旁白：兔子踢了他一脚。")
        self.assertEqual(resp.json()["mode"], "idle")

        self.fake.reply = "阿岩：（举起兔子）算荤还是素？"
        resp = self.client.post(f"/api/director/sessions/{sid}/action", json={"character": "阿岩"})
        self.assertEqual(resp.status_code, 200, resp.text)

        resp = self.client.post(f"/api/director/sessions/{sid}/action", json={"character": "局外人"})
        self.assertEqual(resp.status_code, 400)

        self.fake.reply = "旁白：雨点落下来。\n阿岩：躲雨。\n阿岚：这雨是画的。"
        resp = self.client.post(f"/api/director/sessions/{sid}/free-step")
        self.assertEqual(resp.status_code, 200, resp.text)
        self.assertEqual(resp.json()["mode"], "free")
        self.assertEqual(resp.json()["free_round"], 1)

        resp = self.client.post(f"/api/director/sessions/{sid}/cut")
        self.assertEqual(resp.status_code, 200, resp.text)
        self.assertEqual(resp.json()["mode"], "idle")

        self.assertEqual(self.client.get("/api/director/sessions").json()["sessions"][0]["free_round"], 1)
        self.assertEqual(self.client.get(f"/api/director/sessions/{sid}").status_code, 200)
        self.assertEqual(self.client.delete(f"/api/director/sessions/{sid}").status_code, 200)

    def test_cast_validation(self):
        self.activate()
        self.client.post("/api/worldviews", json={"setting": WORLD, "name": "卡通世界"})
        resp = self.client.post(
            "/api/director/sessions",
            json={"worldview": "卡通世界", "cast": ["阿岩", "阿岚", "甲", "乙"], "participant": False},
        )
        self.assertEqual(resp.status_code, 422)
        resp = self.client.post(
            "/api/director/sessions",
            json={"worldview": "卡通世界", "cast": ["查无此人"], "participant": False},
        )
        self.assertEqual(resp.status_code, 404)

    def test_health_counts(self):
        self.client.post("/api/worldviews", json={"setting": WORLD, "name": "卡通世界"})
        body = self.client.get("/api/health").json()
        self.assertEqual(body["worldview_count"], 1)
        self.assertEqual(body["director_session_count"], 0)
