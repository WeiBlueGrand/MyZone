# -*- coding: utf-8 -*-
"""CLI 层测试：菜单判断与角色录入，验证 CLI 与 API 共用同一套服务口径。"""

import builtins
import io
import os
import sys
import tempfile
import unittest
from contextlib import redirect_stdout

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.path.join(ROOT, "src")
sys.path.insert(0, SRC)

import mainBack
import playMain
from myzone.config import configure
from myzone.configstore import ConfigStore
from myzone.models import LLMConfig


class CliTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = self._tmp.name
        self.settings = configure(self.tmp)

    def tearDown(self):
        configure(None)
        self._tmp.cleanup()

    def test_has_config_false_without_active(self):
        self.assertFalse(mainBack.has_config())

    def test_has_config_true_with_valid_active(self):
        ConfigStore(self.settings).activate(LLMConfig(type="ollama", model="m"))
        self.assertTrue(mainBack.has_config())

    def test_has_config_false_when_other_json_only(self):
        ConfigStore(self.settings).save(LLMConfig(type="ollama", model="m"), "config_x.json")
        self.assertFalse(mainBack.has_config())

    def test_menu_hides_play_mode(self):
        buf = io.StringIO()
        with redirect_stdout(buf):
            mainBack.show_menu()
        self.assertNotIn("玩法模式", buf.getvalue())

    def test_menu_shows_play_mode(self):
        ConfigStore(self.settings).activate(LLMConfig(type="ollama", model="m"))
        buf = io.StringIO()
        with redirect_stdout(buf):
            mainBack.show_menu()
        self.assertIn("2. 玩法模式", buf.getvalue())

    def test_create_character_via_cli(self):
        answers = iter(["新角色", "哎呀", "神秘", "借书", "来借一本旧书", ""])
        real_input = builtins.input
        builtins.input = lambda *a: next(answers)
        try:
            with redirect_stdout(io.StringIO()):
                playMain.create_character()
        finally:
            builtins.input = real_input
        self.assertEqual(os.listdir(self.settings.characters_dir), ["新角色.json"])


    def test_play_menu_shows_universe(self):
        ConfigStore(self.settings).activate(LLMConfig(type="ollama", model="m"))
        real_input = builtins.input
        builtins.input = lambda *a: "0"
        buf = io.StringIO()
        try:
            with redirect_stdout(buf):
                playMain.run()
        finally:
            builtins.input = real_input
        self.assertIn("6. 多元宇宙", buf.getvalue())

    def test_universe_menu_lists_story_books(self):
        from myzone.models import Story, StoryCore
        from myzone.stories import StoryStore

        StoryStore(self.settings).create(
            Story(name="冬泳", source_text="冬泳", core=StoryCore(core_logic="冬天跳进湖里硬扛"))
        )
        real_input = builtins.input
        answers = iter(["1", "0"])
        builtins.input = lambda *a: next(answers)
        buf = io.StringIO()
        try:
            with redirect_stdout(buf):
                playMain.universe_menu()
        finally:
            builtins.input = real_input
        self.assertIn("多元宇宙", buf.getvalue())
        self.assertIn("冬泳", buf.getvalue())

if __name__ == "__main__":
    unittest.main(verbosity=2)
