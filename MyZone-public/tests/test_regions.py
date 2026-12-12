# -*- coding: utf-8 -*-
"""
区域（世界）与内容门禁的测试：新建 / 切换 / 删除 / 导出 / 导入 / 搜索 / 成年认证。

全部离线：区域与门禁都不碰模型，只有建会话的地方用假客户端。
"""

import io
import json
import os
import sys
import tempfile
import unittest
import zipfile
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.path.join(ROOT, "src")
sys.path.insert(0, SRC)

from fastapi.testclient import TestClient

from api.app import create_app
from myzone import guardian
from myzone.characters import CharacterStore
from myzone.config import DEFAULT_REGION, Settings, configure
from myzone.errors import ConfigError
from myzone.models import Character, Event
from myzone.prompts import build_system_prompt
from myzone.regions import RegionStore
from myzone.search import search


TEST_CODE = "测试用授权口令"


class FakeClient:
    def chat(self, messages):
        return "（假回复）"


class RegionCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = self._tmp.name
        self.settings = configure(self.tmp)
        # 用测试口令替换授权指纹：真实口令不写进仓库，测的仍是"校验 + 解锁"这套机制
        self._real_fp = guardian._ALLOWED_FINGERPRINT
        guardian._ALLOWED_FINGERPRINT = guardian._fingerprint(TEST_CODE)
        guardian.reset_attempts()
        app = create_app(self.settings)
        for name in ("chat", "story", "director", "community", "manuscript"):
            getattr(app.state.services, name).client_factory = lambda cfg: FakeClient()
        self.app = app
        self.client = TestClient(app)

    def tearDown(self):
        self.client.close()
        guardian._ALLOWED_FINGERPRINT = self._real_fp
        guardian.reset_attempts()
        configure(None)
        self._tmp.cleanup()

    def make_character(self, name):
        CharacterStore(self.settings).create(
            Character(name=name, catchphrase="啊", style="温和",
                      events=[Event(name="日常", description="在公寓里晃")])
        )

    def api(self, method, path, **kwargs):
        return getattr(self.client, method)(path, **kwargs)


class RegionBasicsTest(RegionCase):
    def test_default_region_created(self):
        body = self.api("get", "/api/regions").json()
        self.assertEqual(body["current"], DEFAULT_REGION)
        self.assertEqual([r["name"] for r in body["regions"]], [DEFAULT_REGION])
        self.assertTrue((self.settings.regions_root / DEFAULT_REGION / "characters").is_dir())

    def test_legacy_layout_migrated(self):
        """老版本的数据直接摊在 data/ 下，第一次启动要自动搬进默认区域"""
        with tempfile.TemporaryDirectory() as tmp:
            os.makedirs(os.path.join(tmp, "characters"))
            with open(os.path.join(tmp, "characters", "老角色.json"), "w", encoding="utf-8") as f:
                json.dump({"name": "老角色"}, f, ensure_ascii=False)
            settings = Settings(tmp)
            self.assertEqual(settings.region, DEFAULT_REGION)
            self.assertTrue((settings.characters_dir / "老角色.json").is_file())
            self.assertFalse(os.path.isdir(os.path.join(tmp, "characters")))

    def test_create_and_switch_region(self):
        created = self.api("post", "/api/regions", json={"name": "第二个世界"}).json()
        self.assertEqual(created["created"], "第二个世界")
        self.assertTrue((self.settings.regions_root / "第二个世界" / "stories").is_dir())

        switched = self.api("post", "/api/regions/第二个世界/activate").json()
        self.assertEqual(switched["current"], "第二个世界")
        self.assertEqual(self.settings.region, "第二个世界")

    def test_duplicate_name_conflict(self):
        self.api("post", "/api/regions", json={"name": "重名"})
        resp = self.api("post", "/api/regions", json={"name": "重名"})
        self.assertEqual(resp.status_code, 409, resp.text)

    def test_delete_current_region_refused(self):
        resp = self.api("delete", f"/api/regions/{DEFAULT_REGION}")
        self.assertEqual(resp.status_code, 400, resp.text)
        self.assertIn("正在使用", resp.json()["detail"])

    def test_delete_other_region(self):
        self.api("post", "/api/regions", json={"name": "临时"})
        resp = self.api("delete", "/api/regions/临时")
        self.assertEqual(resp.status_code, 200, resp.text)
        self.assertFalse((self.settings.regions_root / "临时").exists())
        # 删除不是真的删：进了回收站
        self.assertEqual(len(resp.json()["trash"]), 1)
        self.assertEqual(resp.json()["trash"][0]["name"], "临时")


class RegionIsolationTest(RegionCase):
    def test_data_does_not_leak_between_regions(self):
        self.make_character("甲")
        self.api("post", "/api/regions", json={"name": "另一界"})
        self.api("post", "/api/regions/另一界/activate")

        self.assertEqual(self.api("get", "/api/characters").json()["characters"], [])
        self.make_character("乙")
        self.assertEqual(self.api("get", "/api/characters").json()["characters"], ["乙"])

        self.api("post", f"/api/regions/{DEFAULT_REGION}/activate")
        self.assertEqual(self.api("get", "/api/characters").json()["characters"], ["甲"])

    def test_sessions_cleared_on_switch(self):
        self.make_character("甲")
        session = self.api("post", "/api/chat/sessions", json={"character": "甲", "mode": "visit"}).json()
        self.assertEqual(len(self.api("get", "/api/chat/sessions").json()["sessions"]), 1)

        self.api("post", "/api/regions", json={"name": "空白世界"})
        self.api("post", "/api/regions/空白世界/activate")
        self.assertEqual(self.api("get", "/api/chat/sessions").json()["sessions"], [])

        # 切回默认区域，旧会话也不该"复活"（内存已清）
        self.api("post", f"/api/regions/{DEFAULT_REGION}/activate")
        self.assertEqual(self.api("get", "/api/chat/sessions").json()["sessions"], [])
        self.assertTrue(session["id"])


class RegionTransferTest(RegionCase):
    def test_export_contains_region_json_and_files(self):
        self.make_character("甲")
        resp = self.client.get(f"/api/regions/{DEFAULT_REGION}/export")
        self.assertEqual(resp.status_code, 200)
        self.assertIn("application/zip", resp.headers["content-type"])
        with zipfile.ZipFile(io.BytesIO(resp.content)) as zf:
            names = zf.namelist()
        self.assertIn("region.json", names)
        self.assertTrue(any(n.endswith("characters/甲.json") for n in names))

    def test_import_renames_and_resets_adult(self):
        self.make_character("甲")
        RegionStore(self.settings).set_adult(DEFAULT_REGION, True)
        blob = self.client.get(f"/api/regions/{DEFAULT_REGION}/export").content

        resp = self.client.post("/api/regions/import", content=blob)
        self.assertEqual(resp.status_code, 200, resp.text)
        imported = resp.json()["imported"]
        self.assertNotEqual(imported, DEFAULT_REGION)   # 重名自动加后缀

        store = RegionStore(self.settings)
        self.assertFalse(store.adult_of(imported))      # 认证不能跟着包走
        self.assertTrue((store.path_of(imported) / "characters" / "甲.json").is_file())

    def test_import_rejects_path_traversal(self):
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as zf:
            zf.writestr("../逃出去.txt", "x")
            zf.writestr("region.json", json.dumps({"名称": "坏人区域"}, ensure_ascii=False))
        resp = self.client.post("/api/regions/import", content=buf.getvalue())
        self.assertEqual(resp.status_code, 400, resp.text)

    def test_import_rejects_garbage(self):
        resp = self.client.post("/api/regions/import", content=b"not a zip")
        self.assertEqual(resp.status_code, 400, resp.text)


class GuardianTest(RegionCase):
    def test_restricted_region_appends_boundary(self):
        role = Character(name="甲")
        text = build_system_prompt(role, "场景", self.settings)
        self.assertIn("内容边界", text)
        self.assertIn("尚未通过成年认证", text)

    def test_verify_wrong_code_no_hint(self):
        resp = self.api("post", "/api/guardian/verify", json={"code": "随便写的"})
        self.assertEqual(resp.status_code, 400)
        detail = resp.json()["detail"]
        self.assertNotIn(TEST_CODE, detail)          # 回显输入就等于泄露口令

    def test_verify_unlocks_and_persists(self):
        resp = self.api("post", "/api/guardian/verify", json={"code": TEST_CODE})
        self.assertEqual(resp.status_code, 200, resp.text)
        self.assertTrue(resp.json()["adult"])
        self.assertNotIn("内容边界", build_system_prompt(Character(name="甲"), "场景", self.settings))

        # 重开一次 Settings，认证应还在（写在 regions.json 里）
        again = configure(self.tmp)
        self.assertTrue(guardian.is_adult(again))

    def test_lockout_after_repeated_failures(self):
        for _ in range(guardian.FAIL_LIMIT):
            self.api("post", "/api/guardian/verify", json={"code": "错的"})
        resp = self.api("post", "/api/guardian/verify", json={"code": TEST_CODE})
        self.assertEqual(resp.status_code, 400)
        self.assertIn("秒后再试", resp.json()["detail"])

    def test_adult_does_not_carry_across_regions(self):
        self.api("post", "/api/guardian/verify", json={"code": TEST_CODE})
        self.api("post", "/api/regions", json={"name": "儿童区"})
        self.api("post", "/api/regions/儿童区/activate")
        self.assertFalse(self.api("get", "/api/guardian").json()["adult"])
        self.assertIn("内容边界", build_system_prompt(Character(name="乙"), "场景", self.settings))


class SearchTest(RegionCase):
    def test_search_only_hits_current_region(self):
        self.make_character("甲")
        found = self.api("get", "/api/search", params={"q": "甲"}).json()
        self.assertEqual(found["total"], 1)
        self.assertEqual(found["groups"][0]["items"][0]["name"], "甲")

        self.api("post", "/api/regions", json={"name": "空世界"})
        self.api("post", "/api/regions/空世界/activate")
        empty = self.api("get", "/api/search", params={"q": "甲"}).json()
        self.assertEqual(empty["total"], 0)

    def test_empty_query_returns_nothing(self):
        self.assertEqual(self.api("get", "/api/search", params={"q": "  "}).json()["total"], 0)

    def test_search_service_direct(self):
        self.make_character("阿岩")
        result = search(self.settings, "阿岩")
        self.assertEqual(result["groups"][0]["kind"], "character")


class RegionNameValidationTest(unittest.TestCase):
    def test_bad_names_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = RegionStore(configure(tmp))
            for bad in ("", "  ", "..", "regions.json"):
                with self.assertRaises(ConfigError):
                    store.create(bad)
            configure(None)

    def test_dangerous_chars_cleaned(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = RegionStore(configure(tmp))
            info = store.create('a/b:c*?')
            self.assertEqual(info["name"], "a_b_c")
            configure(None)


class ExportPrivacyTest(RegionCase):
    """导出的包不能带模型配置：里面有 API Key"""

    def test_export_excludes_config(self):
        from myzone.configstore import ConfigStore
        from myzone.models import LLMConfig
        ConfigStore(self.settings).activate(
            LLMConfig(type="api", api_url="https://example.com/v1",
                      api_key="sk-should-not-leak-123456", model="m")
        )
        self.make_character("甲")
        blob = self.client.get(f"/api/regions/{DEFAULT_REGION}/export").content
        with zipfile.ZipFile(io.BytesIO(blob)) as zf:
            names = zf.namelist()
            raw = b"".join(zf.read(n) for n in names)
        self.assertFalse([n for n in names if n.startswith("config/")])
        self.assertNotIn(b"sk-should-not-leak", raw)
        self.assertTrue(any(n.endswith("characters/甲.json") for n in names))

    def test_import_strips_legacy_config(self):
        """老版本的导出包里带着密钥，导入时要丢掉"""
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as zf:
            zf.writestr("region.json", json.dumps({"名称": "别人给的"}, ensure_ascii=False))
            zf.writestr("characters/甲.json", json.dumps({"name": "甲"}, ensure_ascii=False))
            zf.writestr("config/active_config.json",
                        json.dumps({"type": "api", "api_url": "u", "api_key": "sk-theirs", "model": "m"}))
        resp = self.client.post("/api/regions/import", content=buf.getvalue())
        self.assertEqual(resp.status_code, 200, resp.text)
        name = resp.json()["imported"]
        base = self.settings.regions_root / name
        self.assertTrue((base / "characters" / "甲.json").is_file())
        self.assertFalse((base / "config" / "active_config.json").exists())


class TrashTest(RegionCase):
    def _make_region_with_character(self, name, char):
        self.api("post", "/api/regions", json={"name": name})
        self.api("post", f"/api/regions/{name}/activate")
        self.make_character(char)
        self.api("post", f"/api/regions/{DEFAULT_REGION}/activate")

    def test_delete_then_restore(self):
        self._make_region_with_character("待删", "甲")
        deleted = self.api("delete", "/api/regions/待删").json()
        self.assertEqual(deleted["deleted"], "待删")

        trash = self.api("get", "/api/regions/trash").json()["trash"]
        self.assertEqual(len(trash), 1)
        self.assertEqual(trash[0]["name"], "待删")
        self.assertEqual(trash[0]["counts"]["characters"], 1)

        restored = self.api("post", f"/api/regions/trash/{trash[0]['id']}/restore").json()
        self.assertEqual(restored["restored"], "待删")
        self.assertEqual(restored["trash"], [])
        self.assertTrue((self.settings.regions_root / "待删" / "characters" / "甲.json").is_file())

    def test_restore_resets_adult(self):
        self._make_region_with_character("解锁过的", "甲")
        RegionStore(self.settings).set_adult("解锁过的", True)
        self.api("delete", "/api/regions/解锁过的")
        item = self.api("get", "/api/regions/trash").json()["trash"][0]
        self.api("post", f"/api/regions/trash/{item['id']}/restore")
        self.assertFalse(RegionStore(self.settings).adult_of("解锁过的"))

    def test_purge_is_final(self):
        self._make_region_with_character("不要了", "甲")
        self.api("delete", "/api/regions/不要了")
        item = self.api("get", "/api/regions/trash").json()["trash"][0]
        resp = self.api("delete", f"/api/regions/trash/{item['id']}")
        self.assertEqual(resp.status_code, 200, resp.text)
        self.assertEqual(resp.json()["trash"], [])
        self.assertFalse((self.settings.regions_root / ".trash" / item["id"]).exists())

    def test_bad_trash_id_rejected(self):
        resp = self.api("post", "/api/regions/trash/../../etc/restore")
        self.assertIn(resp.status_code, (400, 404, 405), resp.text)


class IndexRecoveryTest(unittest.TestCase):
    """清单写坏了不能让所有区域消失"""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = self._tmp.name
        self.settings = configure(self.tmp)
        self.store = RegionStore(self.settings)
        self.store.ensure()

    def tearDown(self):
        configure(None)
        self._tmp.cleanup()

    def test_recovers_from_backup(self):
        self.store.create("重要区")
        self.store.create("另一个")          # 这一步会写 .bak
        self.store.index_path.write_text("{坏掉的", encoding="utf-8")
        names = [r["name"] for r in self.store.list_regions()]
        self.assertIn(DEFAULT_REGION, names)
        self.assertIn("另一个", names)

    def test_rebuilds_from_dirs_without_backup(self):
        self.store.create("重要区")
        self.store.backup_path.unlink(missing_ok=True)
        self.store.index_path.write_text("{坏掉的", encoding="utf-8")
        names = [r["name"] for r in self.store.list_regions()]
        self.assertIn("重要区", names)
        # 坏文件留档，不静默消失
        self.assertTrue(list(self.settings.home.glob("regions.json.bad-*")))

    def test_atomic_write_keeps_previous(self):
        self.store.create("甲区")
        self.store.create("乙区")
        self.assertTrue(self.store.backup_path.is_file())
        self.assertFalse((self.settings.home / ".regions.json.tmp").exists())


class InheritConfigTest(RegionCase):
    def test_new_region_can_inherit_model_config(self):
        from myzone.configstore import ConfigStore
        from myzone.models import LLMConfig
        ConfigStore(self.settings).activate(LLMConfig(type="ollama", model="fake:latest"))

        body = self.api("post", "/api/regions", json={"name": "带配置", "inherit_config": True}).json()
        created = next(r for r in body["regions"] if r["name"] == "带配置")
        self.assertTrue(created["counts"]["has_config"])

        body2 = self.api("post", "/api/regions", json={"name": "空配置", "inherit_config": False}).json()
        blank = next(r for r in body2["regions"] if r["name"] == "空配置")
        self.assertFalse(blank["counts"]["has_config"])


class ReservedNameTest(unittest.TestCase):
    def test_windows_reserved_names_get_suffix(self):
        from myzone.textutil import safe_filename
        self.assertEqual(safe_filename("CON"), "CON_")
        self.assertEqual(safe_filename("com1"), "com1_")
        self.assertEqual(safe_filename("nul.txt"), "nul.txt_")
        self.assertEqual(safe_filename("正常名字"), "正常名字")

    def test_reserved_region_name_is_usable(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = RegionStore(configure(tmp))
            info = store.create("CON")
            self.assertEqual(info["name"], "CON_")
            self.assertTrue(store.path_of("CON_").is_dir())
            configure(None)


class DeleteSafetyTest(unittest.TestCase):
    """删除 / 恢复只准改名。

    0.7.4 用 shutil.move：改名被占用而失败时它会退化成「复制 -> 删源」，
    结果接口报 500，源目录里的角色卡却已经被删掉了。这组用例就是钉住这条线。
    """

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.settings = configure(self._tmp.name)
        self.store = RegionStore(self.settings)
        self.store.ensure()
        self.store.create("甲")
        self.base = self.store.path_of("甲")
        self.card = self.base / "characters" / "小林.json"
        self.card.write_text('{"名字": "小林"}', encoding="utf-8")

    def tearDown(self):
        configure(None)
        self._tmp.cleanup()

    def _lock_rename(self):
        """模拟 Windows 的占用：改名一律 PermissionError，重试的 sleep 也跳过"""
        from myzone import regions as regions_module
        return (
            mock.patch.object(regions_module.os, "rename", side_effect=PermissionError(13, "被占用")),
            mock.patch.object(regions_module.time, "sleep", lambda *_: None),
        )

    def test_lock_does_not_delete_data(self):
        from myzone.errors import ConflictError

        p1, p2 = self._lock_rename()
        with p1, p2:
            with self.assertRaises(ConflictError):
                self.store.delete("甲")

        self.assertTrue(self.card.is_file(), "删除失败时源文件必须还在")
        self.assertEqual(self.card.read_text(encoding="utf-8"), '{"名字": "小林"}')
        self.assertEqual(self.store.list_trash(), [])
        self.assertIn("甲", [r["name"] for r in self.store.list_regions()])

    def test_lock_returns_conflict_not_traceback(self):
        from myzone.errors import ConflictError

        p1, p2 = self._lock_rename()
        with p1, p2:
            with self.assertRaises(ConflictError) as ctx:
                self.store.delete("甲")
        self.assertIn("占用", str(ctx.exception))
        self.assertEqual(ctx.exception.status_code, 409)

    def test_purge_locked_keeps_entry(self):
        from myzone import regions as regions_module
        from myzone.errors import ConflictError

        self.store.delete("甲")
        item = self.store.list_trash()[0]["id"]

        patch_rmtree = mock.patch.object(
            regions_module.shutil, "rmtree", side_effect=OSError(32, "被占用")
        )
        patch_sleep = mock.patch.object(regions_module.time, "sleep", lambda *_: None)
        with patch_rmtree, patch_sleep:
            with self.assertRaises(ConflictError):
                self.store.purge(item)
        self.assertEqual([t["id"] for t in self.store.list_trash()], [item])

    def test_counts_reports_readable(self):
        info = next(r for r in self.store.list_regions() if r["name"] == "甲")
        self.assertTrue(info["counts"]["readable"])
        self.assertEqual(info["counts"]["characters"], 1)

    def test_delete_moves_whole_tree(self):
        self.store.delete("甲")
        trash = self.store.list_trash()
        self.assertEqual(len(trash), 1)
        self.assertEqual(trash[0]["counts"]["characters"], 1)


if __name__ == "__main__":
    unittest.main()
