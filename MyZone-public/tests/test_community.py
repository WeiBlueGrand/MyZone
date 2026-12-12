# -*- coding: utf-8 -*-
"""社区 · 新闻测试（离线）：话题偏好、解析、刷新、详情、反馈、HTTP 接口。"""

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
from myzone.community import (
    CommunityService,
    TasteStore,
    clamp_score,
    parse_news_list,
    topic_frequency,
)
from myzone.config import configure
from myzone.configstore import ConfigStore
from myzone.errors import ConfigError, NotFoundError
from myzone.models import Character, Event, LLMConfig

NEWS_JSON = json.dumps(
    {
        "news": [
            {
                "title": "小帅个人新专辑发布，编曲被指像隔壁的歌",
                "lede": "首日播放量不错，评论区却在比对旋律。",
                "topic": "个人作品",
                "cast": ["小帅"],
            },
            {
                "title": "小美和小帅同台直播，全程互相拆台",
                "lede": "两人在镜头前对台词，对到一半笑场。",
                "topic": "同台合作",
                "cast": ["小美", "小帅"],
            },
            {
                "title": "小帅与阿岩一同跑马拉松，终点前开始散步",
                "lede": "被路人拍到互相搀扶冲线。",
                "topic": "竞技比赛",
                "cast": ["小帅", "阿岩"],
            },
        ]
    },
    ensure_ascii=False,
)


class FakeClient:
    def __init__(self, reply="（模型回复）"):
        self.reply = reply
        self.calls: list[list[dict]] = []

    def chat(self, messages):
        msgs = [dict(m) if isinstance(m, dict) else m.model_dump() for m in messages]
        self.calls.append(msgs)
        if isinstance(self.reply, Exception):
            raise self.reply
        return self.reply


class CommunityCase(unittest.TestCase):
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

    def tearDown(self):
        configure(None)
        self._tmp.cleanup()


class TasteStoreTest(CommunityCase):
    def test_empty_load(self):
        data = TasteStore(self.settings).load()
        self.assertEqual(data["话题"], {})

    def test_like_and_dislike(self):
        store = TasteStore(self.settings)
        store.bump("个人作品", "like")
        store.bump("个人作品", "like")
        self.assertEqual(store.load()["话题"]["个人作品"]["评分"], 2)
        store.bump("个人作品", "dislike")
        self.assertEqual(store.load()["话题"]["个人作品"]["评分"], 0)
        self.assertEqual(store.load()["话题"]["个人作品"]["不喜欢"], 1)

    def test_clamp(self):
        self.assertEqual(clamp_score(-99), -6)
        self.assertEqual(clamp_score(99), 6)

    def test_disk_uses_chinese_keys(self):
        TasteStore(self.settings).bump("竞技比赛", "dislike")
        raw = json.loads(
            (self.settings.community_dir / "taste.json").read_text(encoding="utf-8")
        )
        self.assertIn("话题", raw)
        self.assertIn("更新时间", raw)
        self.assertEqual(raw["话题"]["竞技比赛"]["评分"], -2)

    def test_broken_json_is_tolerated(self):
        path = self.settings.community_dir / "taste.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("{坏掉的", encoding="utf-8")
        self.assertEqual(TasteStore(self.settings).load()["话题"], {})

    def test_frequency_labels(self):
        self.assertEqual(topic_frequency(3), "频繁")
        self.assertEqual(topic_frequency(1), "略多")
        self.assertEqual(topic_frequency(0), "正常")
        self.assertEqual(topic_frequency(-2), "降低")
        self.assertEqual(topic_frequency(-3), "尽量避开")


class ParseNewsTest(unittest.TestCase):
    def test_json_with_news_key(self):
        specs = parse_news_list(NEWS_JSON)
        self.assertEqual(len(specs), 3)
        self.assertEqual(specs[0]["title"], "小帅个人新专辑发布，编曲被指像隔壁的歌")
        self.assertEqual(specs[0]["topic"], "个人作品")
        self.assertEqual(specs[1]["cast"], ["小美", "小帅"])

    def test_bare_array(self):
        raw = '[{"title":"甲","lede":"乙","topic":"同台合作","cast":["阿岩"]}]'
        specs = parse_news_list(raw)
        self.assertEqual(len(specs), 1)
        self.assertEqual(specs[0]["title"], "甲")

    def test_chinese_keys(self):
        raw = '{"news":[{"标题":"阿岩深夜开直播","导语":"挤满了人","话题":"日常轶事","角色":"阿岩、小美"}]}'
        specs = parse_news_list(raw)
        self.assertEqual(specs[0]["title"], "阿岩深夜开直播")
        self.assertEqual(specs[0]["cast"], ["阿岩", "小美"])

    def test_labelled_text(self):
        raw = (
            "1. 标题：小美把厨房改成录音棚\n导语：邻居投诉了三次又跟着唱起来。\n话题：个人作品\n角色：小美\n\n"
            "2. 标题：阿岩在楼下摆了张受理台\n导语：队伍排到了拐角。\n话题：日常轶事\n角色：阿岩"
        )
        specs = parse_news_list(raw)
        self.assertEqual(len(specs), 2)
        self.assertEqual(specs[0]["topic"], "个人作品")
        self.assertEqual(specs[1]["cast"], ["阿岩"])

    def test_markdown_bullets_and_json_fence(self):
        raw = "```json\n" + NEWS_JSON + "\n```"
        self.assertEqual(len(parse_news_list(raw)), 3)

    def test_garbage_returns_empty(self):
        self.assertEqual(parse_news_list("今天天气不错，没什么新闻。"), [])


class CommunityServiceTest(CommunityCase):
    def make(self, reply):
        service = CommunityService(self.settings)
        fake = FakeClient(reply)
        service.client_factory = lambda cfg: fake
        return service, fake

    def test_refresh_three_news(self):
        service, fake = self.make(NEWS_JSON)
        board = service.refresh("hot")
        self.assertEqual(len(board.items), 3)
        self.assertEqual(board.intensity, "hot")
        self.assertEqual(board.items[0].cast, ["小帅"])
        self.assertTrue(all(item.id for item in board.items))
        self.assertEqual(len(set(item.id for item in board.items)), 3)

    def test_refresh_prompt_uses_cast_and_intensity(self):
        service, fake = self.make(NEWS_JSON)
        service.refresh("mad")
        prompt = fake.calls[-1][0]["content"]
        self.assertIn("疯狂", prompt)
        self.assertIn("小帅", prompt)
        self.assertIn("只输出 JSON", prompt)

    def test_refresh_carries_taste_preference(self):
        service, fake = self.make(NEWS_JSON)
        board = service.refresh("normal")
        service.feedback(board.items[0].id, "dislike")
        service.refresh("normal")
        self.assertIn("个人作品", fake.calls[-1][0]["content"])
        self.assertIn("降低", fake.calls[-1][0]["content"])

    def test_unknown_cast_is_replaced(self):
        service, _ = self.make(
            json.dumps({"news": [{"title": "外星人来访", "lede": "……", "topic": "意外事故",
                                  "cast": ["不存在的人"]}]}, ensure_ascii=False)
        )
        board = service.refresh("normal")
        self.assertEqual(len(board.items), 3)
        self.assertNotIn("不存在的人", board.items[0].cast)
        self.assertTrue(set(board.items[0].cast) <= {"阿岩", "小帅", "小美"})

    def test_short_reply_is_padded_to_three(self):
        service, _ = self.make(json.dumps(
            {"news": [{"title": "只有一条", "lede": "…", "topic": "日常轶事", "cast": ["小帅"]}]},
            ensure_ascii=False))
        board = service.refresh("normal")
        self.assertEqual(len(board.items), 3)
        self.assertTrue(all(item.title for item in board.items))

    def test_empty_library_is_config_error(self):
        empty = configure(os.path.join(self.tmp, "hollow"))
        ConfigStore(empty).activate(LLMConfig(type="ollama", model="fake:latest"))
        service = CommunityService(empty)
        service.client_factory = lambda cfg: FakeClient(NEWS_JSON)
        with self.assertRaises(ConfigError) as ctx:
            service.refresh("normal")
        self.assertIn("角色库是空的", ctx.exception.message)
        configure(self.tmp)

    def test_board_before_refresh_is_none(self):
        service, _ = self.make(NEWS_JSON)
        self.assertIsNone(service.get_board())

    def test_open_news_generates_body_once(self):
        service, fake = self.make(NEWS_JSON)
        board = service.refresh("hot")
        fake.reply = "（记者稿）" * 400
        item = service.open_news(board.items[0].id)
        self.assertGreater(len(item.body), 900)
        calls = len(fake.calls)
        again = service.open_news(board.items[0].id)
        self.assertEqual(len(fake.calls), calls)
        self.assertEqual(again.body, item.body)

    def test_open_news_prompt_has_headline(self):
        service, fake = self.make(NEWS_JSON)
        board = service.refresh("weird")
        fake.reply = "正文"
        service.open_news(board.items[0].id)
        prompt = fake.calls[-1][0]["content"]
        self.assertIn(board.items[0].title, prompt)
        self.assertIn("900-1100", prompt)

    def test_open_unknown_news(self):
        service, _ = self.make(NEWS_JSON)
        with self.assertRaises(NotFoundError):
            service.open_news("nope")

    def test_open_before_refresh(self):
        service, _ = self.make(NEWS_JSON)
        with self.assertRaises(NotFoundError) as ctx:
            service.open_news("nope")
        self.assertIn("还没有刷新", ctx.exception.message)

    def test_feedback_like_and_idempotent(self):
        service, _ = self.make(NEWS_JSON)
        board = service.refresh("normal")
        item, taste = service.feedback(board.items[2].id, "like")
        self.assertEqual(item.reaction, "like")
        self.assertEqual(taste[0]["topic"], "竞技比赛")
        self.assertEqual(taste[0]["score"], 1)
        service.feedback(board.items[2].id, "like")
        rows = [row for row in service.list_taste() if row["topic"] == "竞技比赛"]
        self.assertEqual(rows[0]["like"], 1)

    def test_feedback_dislike_lowers_frequency(self):
        service, _ = self.make(NEWS_JSON)
        board = service.refresh("normal")
        service.feedback(board.items[1].id, "dislike")
        row = service.list_taste()[0]
        self.assertEqual(row["topic"], "同台合作")
        self.assertEqual(row["frequency"], "降低")
        service.feedback(board.items[1].id, "dislike")  # 重复点不重复扣
        self.assertEqual(service.list_taste()[0]["score"], -2)

    def test_feedback_switches_reaction(self):
        service, _ = self.make(NEWS_JSON)
        board = service.refresh("normal")
        service.feedback(board.items[0].id, "like")
        item, taste = service.feedback(board.items[0].id, "dislike")
        self.assertEqual(item.reaction, "dislike")
        row = [r for r in taste if r["topic"] == "个人作品"][0]
        self.assertEqual(row["score"], -1)

    def test_feedback_bad_reaction(self):
        service, _ = self.make(NEWS_JSON)
        board = service.refresh("normal")
        with self.assertRaises(ConfigError):
            service.feedback(board.items[0].id, "angry")

    def test_taste_persists_across_service_instances(self):
        service, _ = self.make(NEWS_JSON)
        board = service.refresh("normal")
        service.feedback(board.items[0].id, "dislike")
        fresh = CommunityService(self.settings)
        self.assertEqual(fresh.list_taste()[0]["topic"], "个人作品")
        self.assertIsNone(fresh.get_board())  # 版面只在内存里，重启即散


class CommunityApiTest(CommunityCase):
    def setUp(self):
        super().setUp()
        self.app = create_app(self.settings)
        self.fake = FakeClient(NEWS_JSON)
        self.app.state.services.community.client_factory = lambda cfg: self.fake
        self.client = TestClient(self.app)

    def tearDown(self):
        self.client.close()
        super().tearDown()

    def activate(self):
        resp = self.client.post("/api/config?test=false&activate=true",
                                json={"type": "ollama", "model": "fake:latest"})
        self.assertEqual(resp.status_code, 201, resp.text)

    def test_openapi_has_community_paths(self):
        paths = self.client.get("/openapi.json").json()["paths"]
        for path in ("/api/community/news", "/api/community/news/refresh",
                     "/api/community/news/{news_id}",
                     "/api/community/news/{news_id}/feedback"):
            self.assertIn(path, paths)

    def test_board_empty_at_start(self):
        body = self.client.get("/api/community/news").json()
        self.assertIsNone(body["board"])
        self.assertEqual([level["key"] for level in body["levels"]],
                         ["normal", "hot", "weird", "mad"])
        self.assertEqual(body["taste"], [])

    def test_refresh_requires_llm(self):
        # setUp 里已激活配置，这里另起一份没有配置的数据目录
        bare = configure(os.path.join(self.tmp, "no-config"))
        CharacterStore(bare).create(Character(name="小帅", catchphrase="", style=""))
        app = create_app(bare)
        client = TestClient(app)
        try:
            resp = client.post("/api/community/news/refresh", json={"intensity": "hot"})
            self.assertEqual(resp.status_code, 400)
            self.assertIn("LLM", resp.json()["detail"].upper())
        finally:
            client.close()
            configure(self.tmp)

    def test_refresh_and_read_board(self):
        self.activate()
        resp = self.client.post("/api/community/news/refresh", json={"intensity": "weird"})
        self.assertEqual(resp.status_code, 200)
        board = resp.json()["board"]
        self.assertEqual(len(board["items"]), 3)
        self.assertEqual(board["intensity"], "weird")
        got = self.client.get("/api/community/news").json()
        self.assertEqual(len(got["board"]["items"]), 3)

    def test_bad_intensity_is_422(self):
        self.activate()
        resp = self.client.post("/api/community/news/refresh", json={"intensity": "wtf"})
        self.assertEqual(resp.status_code, 422)

    def test_open_detail_and_cached(self):
        self.activate()
        board = self.client.post("/api/community/news/refresh", json={"intensity": "normal"}).json()["board"]
        news_id = board["items"][0]["id"]
        self.fake.reply = "（记者稿）" * 500
        detail = self.client.get(f"/api/community/news/{news_id}")
        self.assertEqual(detail.status_code, 200)
        self.assertGreater(len(detail.json()["body"]), 900)
        calls = len(self.fake.calls)
        self.client.get(f"/api/community/news/{news_id}")
        self.assertEqual(len(self.fake.calls), calls)

    def test_detail_unknown_is_404(self):
        resp = self.client.get("/api/community/news/deadbeef")
        self.assertEqual(resp.status_code, 404)

    def test_feedback_endpoint(self):
        self.activate()
        board = self.client.post("/api/community/news/refresh", json={"intensity": "normal"}).json()["board"]
        news_id = board["items"][1]["id"]
        resp = self.client.post(f"/api/community/news/{news_id}/feedback", json={"reaction": "dislike"})
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.json()["item"]["reaction"], "dislike")
        self.assertEqual(resp.json()["taste"][0]["topic"], "同台合作")
        self.assertEqual(resp.json()["taste"][0]["frequency"], "降低")

    def test_feedback_bad_reaction_is_422(self):
        self.activate()
        board = self.client.post("/api/community/news/refresh", json={"intensity": "normal"}).json()["board"]
        resp = self.client.post(f"/api/community/news/{board['items'][0]['id']}/feedback",
                                json={"reaction": "angry"})
        self.assertEqual(resp.status_code, 422)

    def test_health_reports_news(self):
        self.activate()
        self.client.post("/api/community/news/refresh", json={"intensity": "mad"})
        body = self.client.get("/api/health").json()
        self.assertEqual(body["news_count"], 3)
        self.assertEqual(body["news_intensity"], "mad")


if __name__ == "__main__":
    unittest.main()
