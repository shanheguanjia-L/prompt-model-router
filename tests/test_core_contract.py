"""補足模型適配、日文估算、正規化與公開入口的驗收契約。"""

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "tests"))

import network_guard

network_guard.install()

from prompt_model_router import __version__, evaluate, resolve_model
from prompt_model_router.evaluation import load_cases
from prompt_model_router.text import estimate_tokens


class CoreContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cases = load_cases(ROOT / "tests" / "golden")

    def test_five_current_models_on_every_golden_case(self):
        # 依註冊表政策固定已知 tier，不使用解析器自己的回傳值當預期。
        models = {
            "gemini-2.5-pro": 3,
            "gemini-2.5-flash": 2,
            "claude-sonnet-5-5": 2,
            "gpt-4o": 2,
            "deepseek-reasoner": 3,
        }
        # 此表來自規格的級差、L3 保底與 L4 保底邊界。
        # 等級準確率另由黃金集驗收；這裡驗證解析不會引入適配誤報。
        expectations = {
            ("L1", False, 2): "matched", ("L1", False, 3): "overkill",
            ("L2", False, 2): "matched", ("L2", False, 3): "matched",
            ("L3", False, 2): "matched", ("L3", False, 3): "matched",
            ("L3", True, 2): "underpowered", ("L3", True, 3): "matched",
            ("L4", True, 2): "underpowered", ("L4", True, 3): "underpowered",
            ("L4", False, 2): "underpowered", ("L4", False, 3): "underpowered",
        }
        checked = 0
        for model, tier in models.items():
            self.assertEqual(resolve_model(model)["tier"], tier, model)
            for case in self.cases:
                with self.subTest(model=model, case=case["id"]):
                    result = evaluate(case["prompt"], current_model=model).to_dict()
                    key = (result["level"], bool(result["escalations"]), tier)
                    self.assertIn(key, expectations)
                    self.assertEqual(result["model_fit"]["tier"], tier)
                    self.assertEqual(result["model_fit"]["current_tier"], "L" + str(tier))
                    self.assertEqual(result["model_fit"]["status"], expectations[key])
                    checked += 1
        self.assertEqual(checked, len(self.cases) * 5)
        self.assertGreaterEqual(checked, 400 * 5)

    def test_japanese_token_estimates_for_ten_samples(self):
        samples = [
            "明日は駅のそばで静かな場所を探してください。",
            "この文章を読みやすい短い段落に分けてください。",
            "新しい画面の使い方を順番に説明してください。",
            "雨の日でも楽しめる室内の遊びを考えてください。",
            "書類の見出しと本文の並び方を確認してください。",
            "昨日の会議で決まった内容を簡潔にまとめます。",
            "子どもにも分かるように言葉の意味を説明します。",
            "写真につける自然な説明文を三つ考えてください。",
            "料理の材料を買う前に冷蔵庫の中を確認します。",
            "図書館で借りた本は来週の月曜日に返します。",
        ]
        for sample in samples:
            with self.subTest(sample=sample):
                count = estimate_tokens(sample)["estimated_tokens"]
                self.assertGreaterEqual(count, len(sample) * 0.6)
                self.assertLessEqual(count, len(sample) * 1.2)

    def test_full_width_keyword_matches_ascii(self):
        half = "Write a MIGRATION to remove an obsolete database column."
        full = half.replace("MIGRATION", "ＭＩＧＲＡＴＩＯＮ")
        original = evaluate(half).to_dict()
        normalized = evaluate(full).to_dict()
        self.assertEqual(original["level"], "L3")
        self.assertIn("db_schema_change", original["escalations"])
        for key in ("level", "intent", "domain", "escalations"):
            self.assertEqual(normalized[key], original[key], key)

    def test_sdk_accepts_path_registry_override(self):
        with tempfile.TemporaryDirectory(prefix="pmr-sdk-registry-") as temporary:
            registry = Path(temporary) / "models.json"
            registry.write_text(json.dumps([{"id": "gpt-4o", "tier": 4}]), encoding="utf-8")
            options = {"current_model": "gpt-4o", "override_level": 4, "lang": "en"}
            via_path = evaluate("Rename a helper function", registry=registry, **options).to_dict()
            via_string = evaluate("Rename a helper function", registry=str(registry), **options).to_dict()
            self.assertEqual(via_path, via_string)
            self.assertEqual(via_path["model_fit"]["tier"], 4)
            self.assertEqual(via_path["model_fit"]["status"], "matched")
            self.assertTrue(any(item["model_id"] == "gpt-4o" and item["tier"] == 4
                                for item in via_path["recommendations"]))

    def test_schema_versions_and_v1_key_superset_on_golden(self):
        baseline = json.loads((ROOT / "tests" / "regression" / "v1_baseline.json").read_text(encoding="utf-8"))
        v1 = baseline["cases"]["V1-D01"]["result"]
        required = set(v1) | {"model_fit"}
        for case in self.cases:
            with self.subTest(case=case["id"]):
                result = evaluate(case["prompt"]).to_dict()
                self.assertTrue(required <= result.keys())
                self.assertTrue(set(v1["models"]) <= result["models"].keys())
                self.assertEqual(result["schema_version"], "2.0")
                self.assertEqual(result["router_version"], __version__)
                json.dumps(result)

    def test_invalid_cli_arguments_exit_two(self):
        environment = dict(os.environ)
        environment["PYTHONPATH"] = str(ROOT / "src") + os.pathsep + environment.get("PYTHONPATH", "")
        cases = [
            ["invalid-subcommand"],
            ["classify", "text", "--lang", "invalid-language"],
            ["models", "resolve"],
            ["models", "invalid-subcommand"],
            ["eval", "--invalid-option"],
            ["hook", "--invalid-option"],
        ]
        for arguments in cases:
            with self.subTest(arguments=arguments):
                process = subprocess.run([sys.executable, "-m", "prompt_model_router", *arguments],
                                         cwd=ROOT, env=environment, capture_output=True, text=True)
                self.assertEqual(process.returncode, 2, process.stderr)


if __name__ == "__main__":
    unittest.main()
