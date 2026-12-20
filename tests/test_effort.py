"""面向使用者的離線預覽與能力限制。"""

import json
import subprocess
import sys
import unittest

from prompt_model_router import choose_effort


class PreviewTests(unittest.TestCase):
    def test_cap_and_unknown(self):
        choice = choose_effort("除錯偶發死鎖", supported=["low", "medium", "high"])
        self.assertEqual(
            (choice.target, choice.selected, choice.limited), ("xhigh", "high", True)
        )
        self.assertIsNone(choose_effort("Hello", supported=[]).selected)
        self.assertIsNone(choose_effort("Hello", supported=["max", "unknown"]).selected)

    def test_floor_and_quotes(self):
        choice = choose_effort("[low] 除錯偶發死鎖")
        self.assertTrue(choice.floor_applied)
        self.assertEqual(choice.selected, "xhigh")
        for text in ["什麼是偶發死鎖", "翻譯成英文「除錯偶發死鎖」"]:
            self.assertEqual(choose_effort(text).selected, "low")

    def test_special(self):
        for text in (
            "[手動] 請改寫",
            "[manual] Hello",
            "/help",
            "",
            " " * 3,
            "x" * 240001,
        ):
            self.assertIsNone(choose_effort(text).selected)
        self.assertEqual(choose_effort("continue", previous="high").selected, "high")
        self.assertEqual(choose_effort("[medium] Hello").selected, "medium")

    def test_cli(self):
        proc = subprocess.run(
            [
                sys.executable,
                "-m",
                "prompt_model_router",
                "effort",
                "--stdin",
                "--supported",
                "low,medium",
                "--json",
            ],
            input="[high] sample-text-for-cli",
            text=True,
            capture_output=True,
            timeout=10,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertNotIn("sample-text", proc.stdout)
        self.assertEqual(json.loads(proc.stdout)["selected"], "medium")
