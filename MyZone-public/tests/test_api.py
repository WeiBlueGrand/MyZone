# -*- coding: utf-8 -*-
"""HTTP 接口测试：FastAPI TestClient，模型调用用假客户端，不碰真实 Ollama。"""

import os
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.path.join(ROOT, "src")
sys.path.insert(0, SRC)

from fastapi.testclient import TestClient

from api.app import create_app
from myzone.config import configure


class FakeClient:
    def chat(self, messages):
        return "（API 假回复）"


class ApiTestCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = self._tmp.name
        self.settings = configure(self.tmp)

        app = create_app(self.settings)
        app.state.services.chat.client_factory = lambda cfg: FakeClient()
        app.state.services.story.client_factory = lambda cfg: FakeClient()
        self.app = app
        self.client = TestClient(app)

    def tearDown(self):
        self.client.close()
        configure(None)
        self._tmp.cleanup()

    def activate(self):
        payload = {"type": "ollama", "model": "fake:latest"}
        resp = self.client.post("/api/config?test=false&activate=true", json=payload)
        self.assertEqual(resp.status_code, 201, resp.text)
        return resp.json()


class SystemApiTest(ApiTestCase):
    def test_root(self):
        body = self.client.get("/").json()
        self.assertEqual(body["service"], "MyZone API")
        self.assertIn("/docs", body["docs"])

    def test_health_without_config(self):
        body = self.client.get("/api/health").json()
        self.assertEqual(body["status"], "ok")
        self.assertFalse(body["active_config"])
        self.assertIn("尚未激活", body["active_config_reason"])

    def test_health_after_activate(self):
        self.activate()
        body = self.client.get("/api/health").json()
        self.assertTrue(body["active_config"])
        self.assertEqual(body["active_config_reason"], "")


class UiPageTest(ApiTestCase):
    def test_ui_page_served(self):
        r = self.client.get("/ui/")
        self.assertEqual(r.status_code, 200, r.text[:200])
        self.assertIn("多元宇宙工作台", r.text)
        self.assertIn("/api/chat/sessions", r.text)
        self.assertIn('id="regionCard"', r.text)

    def test_root_points_to_ui(self):
        self.assertEqual(self.client.get("/").json()["ui"], "/ui/")

    def test_ui_page_supports_cors_preflight(self):
        r = self.client.options("/api/health", headers={
            "Origin": "null",
            "Access-Control-Request-Method": "GET",
        })
        self.assertIn(r.status_code, (200, 204))
        self.assertIn("*", r.headers.get("access-control-allow-origin", ""))


class CharacterApiTest(ApiTestCase):
    CARD = {
        "name": "测试角色",
        "catchphrase": "嗯",
        "style": "友好",
        "events": [{"name": "借杯子", "description": "来借个杯子"}],
    }

    def test_crud(self):
        r = self.client.post("/api/characters", json=self.CARD)
        self.assertEqual(r.status_code, 201, r.text)
        self.assertEqual(r.json()["name"], "测试角色")

        listing = self.client.get("/api/characters").json()
        self.assertEqual(listing["characters"], ["测试角色"])
        self.assertEqual(listing["builtin"], [])

        r = self.client.get("/api/characters/测试角色")
        self.assertEqual(r.json()["catchphrase"], "嗯")
        self.assertEqual(r.json()["events"][0]["name"], "借杯子")

        r = self.client.put("/api/characters/测试角色", json={**self.CARD, "style": "冷淡"})
        self.assertEqual(r.json()["style"], "冷淡")

        self.assertEqual(self.client.delete("/api/characters/测试角色").json(), {"deleted": "测试角色"})

    def test_builtin_character_cannot_be_deleted(self):
        card = {**self.CARD, "name": "管理员", "内置": True}
        self.assertEqual(self.client.post("/api/characters", json=card).status_code, 201)

        listing = self.client.get("/api/characters").json()
        self.assertEqual(listing["builtin"], ["管理员"])

        resp = self.client.delete("/api/characters/管理员")
        self.assertEqual(resp.status_code, 409, resp.text)
        self.assertIn("内置角色", resp.json()["detail"])

        # 覆盖保存不能把保护标记去掉
        saved = self.client.put(
            "/api/characters/管理员", json={**self.CARD, "name": "管理员", "内置": False}
        )
        self.assertTrue(saved.json()["builtin"])
        self.assertEqual(self.client.delete("/api/characters/管理员").status_code, 409)
        self.assertEqual(self.client.get("/api/characters/测试角色").status_code, 404)

    def test_accepts_chinese_keys(self):
        r = self.client.post("/api/characters", json={"name": "中文字段", "口头禅": "啊", "事件": [{"名称": "事件A"}]})
        self.assertEqual(r.status_code, 201, r.text)
        self.assertEqual(self.client.get("/api/characters/中文字段").json()["catchphrase"], "啊")

    def test_duplicate_is_409(self):
        self.client.post("/api/characters", json=self.CARD)
        self.assertEqual(self.client.post("/api/characters", json=self.CARD).status_code, 409)

    def test_invalid_name_is_400(self):
        r = self.client.post("/api/characters", json={"name": "../evil"})
        self.assertEqual(r.status_code, 400, r.text)

    def test_missing_character_is_404(self):
        self.assertEqual(self.client.get("/api/characters/没有").status_code, 404)


class ConfigApiTest(ApiTestCase):
    def test_list_empty(self):
        body = self.client.get("/api/config").json()
        self.assertFalse(body["available"])
        self.assertEqual(body["files"], [])

    def test_save_and_activate_masks_key(self):
        payload = {"type": "api", "api_url": "http://x/v1", "api_key": "sk-abcdefghijklmnop", "model": "m"}
        r = self.client.post("/api/config?test=false&activate=true", json=payload)
        self.assertEqual(r.status_code, 201, r.text)

        files = self.client.get("/api/config").json()["files"]
        self.assertEqual(len(files), 2)  # 时间戳文件 + active_config.json
        for f in files:
            if f["config"]["api_key"]:
                self.assertNotIn("abcdefghij", f["config"]["api_key"])

        self.assertEqual(self.client.get("/api/config/status").json()["available"], True)
        self.assertEqual(self.client.get("/api/config/active").json()["config"]["model"], "m")

    def test_invalid_payload_422(self):
        r = self.client.post("/api/config?test=false", json={"type": "api", "api_url": "http://x/v1"})
        self.assertEqual(r.status_code, 422, r.text)

    def test_delete(self):
        name = self.activate()["file"]
        self.assertEqual(self.client.delete(f"/api/config/{name}").json(), {"deleted": name})
        self.assertEqual(self.client.delete("/api/config/none.json").status_code, 404)

        # 路径分隔符会被 ASGI 归一化（就近变成普通文件名），带非法字符的名字才会 400
        self.assertEqual(self.client.delete("/api/config/bad%20name.json").status_code, 400)


class ChatApiTest(ApiTestCase):
    def setUp(self):
        super().setUp()
        self.client.post("/api/characters", json={"name": "阿岩", "口头禅": "啊"})
        self.activate()

    def test_session_flow(self):
        r = self.client.post("/api/chat/sessions", json={"character": "阿岩", "mode": "visit"})
        self.assertEqual(r.status_code, 201, r.text)
        sid = r.json()["id"]
        self.assertEqual(len(r.json()["messages"]), 1)

        r = self.client.post(f"/api/chat/sessions/{sid}/messages", json={"content": "你好"})
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(r.json()["reply"], "（API 假回复）")
        self.assertEqual(r.json()["message_count"], 3)

        self.assertEqual(len(self.client.get("/api/chat/sessions").json()["sessions"]), 1)

        detail = self.client.get(f"/api/chat/sessions/{sid}").json()
        self.assertEqual([m["role"] for m in detail["messages"]], ["system", "user", "assistant"])

        self.assertEqual(self.client.delete(f"/api/chat/sessions/{sid}").status_code, 200)
        self.assertEqual(self.client.get(f"/api/chat/sessions/{sid}").status_code, 404)

    def test_invite_has_opener(self):
        r = self.client.post("/api/chat/sessions", json={"character": "阿岩", "mode": "invite"})
        self.assertEqual(r.status_code, 201, r.text)
        self.assertEqual([m["role"] for m in r.json()["messages"]], ["system", "assistant"])

    def test_unknown_character_404(self):
        r = self.client.post("/api/chat/sessions", json={"character": "不存在"})
        self.assertEqual(r.status_code, 404, r.text)

    def test_empty_message_422(self):
        sid = self.client.post("/api/chat/sessions", json={"character": "阿岩"}).json()["id"]
        self.assertEqual(self.client.post(f"/api/chat/sessions/{sid}/messages", json={"content": ""}).status_code, 422)

    def test_unknown_session_404(self):
        self.assertEqual(self.client.post("/api/chat/sessions/nope/messages", json={"content": "hi"}).status_code, 404)

    def test_stateless_completion(self):
        r = self.client.post("/api/chat/completions", json={"messages": [{"role": "user", "content": "hi"}]})
        self.assertEqual(r.json()["reply"], "（API 假回复）")

    def test_chat_without_config_400(self):
        self.client.delete("/api/config/active_config.json")
        r = self.client.post("/api/chat/sessions", json={"character": "阿岩", "mode": "invite"})
        self.assertEqual(r.status_code, 400, r.text)


class StoryApiTest(ApiTestCase):
    def setUp(self):
        super().setUp()
        self.client.post("/api/characters", json={"name": "阿岩", "口头禅": "啊"})
        self.activate()

    def test_shelf_and_session_flow(self):
        r = self.client.post("/api/stories", json={
            "name": "冬泳",
            "text": "冬泳是人们在冬天去水里游泳，能让人强身健体，但怕冷的人有些难以接受。",
        })
        self.assertEqual(r.status_code, 201, r.text)
        self.assertEqual(r.json()["name"], "冬泳")
        # 假模型不返回 JSON：把回答兜底成核心逻辑，成书不失败
        self.assertTrue(r.json()["core"]["core_logic"])

        shelf = self.client.get("/api/stories").json()["stories"]
        self.assertEqual([s["name"] for s in shelf], ["冬泳"])
        self.assertEqual(shelf[0]["cast"], [])

        detail = self.client.get("/api/stories/冬泳").json()
        self.assertIn("冬泳是人们在冬天", detail["source_text"])

        r = self.client.post("/api/story/sessions", json={"story": "冬泳", "character": "阿岩"})
        self.assertEqual(r.status_code, 201, r.text)
        sid = r.json()["id"]
        self.assertEqual([m["role"] for m in r.json()["messages"]], ["system", "assistant"])
        self.assertIn("冬泳", r.json()["messages"][0]["content"])
        self.assertEqual(self.client.get("/api/stories").json()["stories"][0]["cast"], ["阿岩"])

        r = self.client.post(
            f"/api/story/sessions/{sid}/messages",
            json={"content": "我把外套一脱，先伸一只脚试了试水温"},
        )
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(r.json()["message_count"], 4)

        self.assertEqual(len(self.client.get("/api/story/sessions").json()["sessions"]), 1)
        self.assertEqual(self.client.delete(f"/api/story/sessions/{sid}").status_code, 200)
        self.assertEqual(self.client.get(f"/api/story/sessions/{sid}").status_code, 404)

        self.assertEqual(self.client.delete("/api/stories/冬泳").json(), {"deleted": "冬泳"})
        self.assertEqual(self.client.get("/api/stories/冬泳").status_code, 404)

    def test_put_rename_and_edit(self):
        self.client.post("/api/stories", json={"name": "冬泳", "text": "冬泳"})
        story = self.client.get("/api/stories/冬泳").json()
        story["name"] = "湖边冬泳"
        story["core"]["rules"].append("不能久泡")
        r = self.client.put("/api/stories/冬泳", json=story)
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(r.json()["name"], "湖边冬泳")
        self.assertEqual(self.client.get("/api/stories/冬泳").status_code, 404)
        self.assertEqual(
            self.client.get("/api/stories/湖边冬泳").json()["core"]["rules"][-1], "不能久泡"
        )

    def test_duplicate_and_missing(self):
        self.client.post("/api/stories", json={"name": "冬泳", "text": "冬泳"})
        self.assertEqual(
            self.client.post("/api/stories", json={"name": "冬泳", "text": "另一段"}).status_code, 409
        )
        self.assertEqual(self.client.get("/api/stories/没有").status_code, 404)
        self.assertEqual(
            self.client.post("/api/story/sessions",
                             json={"story": "没有", "character": "阿岩"}).status_code, 404
        )

    def test_requires_active_config(self):
        self.client.delete("/api/config/active_config.json")
        r = self.client.post("/api/stories", json={"text": "冬泳"})
        self.assertEqual(r.status_code, 400, r.text)
        self.assertIn("LLM 配置", r.json()["detail"])

    def test_empty_text_422(self):
        self.assertEqual(self.client.post("/api/stories", json={"text": ""}).status_code, 422)

    def test_health_reports_story_counts(self):
        self.client.post("/api/stories", json={"name": "冬泳", "text": "冬泳"})
        body = self.client.get("/api/health").json()
        self.assertEqual(body["story_count"], 1)
        self.assertEqual(body["story_session_count"], 0)

if __name__ == "__main__":
    unittest.main(verbosity=2)
