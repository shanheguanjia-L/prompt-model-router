"""依缺陷而非整句記憶驗證 v2 行為。"""
import json
from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tests"))
import network_guard
network_guard.install()
sys.path.insert(0, str(ROOT / "src"))


class V1Defects(unittest.TestCase):
    def evaluate(self, text, **kwargs):
        from prompt_model_router import evaluate
        return evaluate(text, **kwargs).to_dict()

    def test_d01_d02_question_and_hook(self):
        from prompt_model_router.hook import handle_payload
        prompt = "3. 稽核的人是誰？"
        result = self.evaluate(prompt)
        self.assertEqual(result["level"], "L1")
        self.assertEqual(result["escalations"], [])
        with tempfile.TemporaryDirectory() as temp:
            for model in (None, "claude-haiku", "claude-sonnet-5-5"):
                self.assertEqual(handle_payload({"prompt": prompt, "model": model}, off_file=Path(temp)/"off"), "")

    def test_d03_five_name_boundaries(self):
        from prompt_model_router import resolve_model
        for name in ("gemini-2.5-pro", "gemini-3-pro", "gemini-2.5-flash", "Gemini Pro (Boost)", "Ｇｅｍｉｎｉ－２．５－Ｐｒｏ"):
            with self.subTest(name=name):
                self.assertNotEqual(resolve_model(name)["tier"], 1)
                self.assertIsNotNone(resolve_model(name)["tier"])

    def test_d04_simplified_concurrency(self):
        for prompt in ("高并发下偶尔死锁，本地无法复现，帮我找出竞争条件", "帮我修复偶发的死锁和竞争条件", "并发测试间歇性失败，排查死锁原因", "无法复现高并发死锁，请修复", "修改并发锁逻辑，解决偶发死锁"):
            with self.subTest(prompt=prompt):
                self.assertEqual(self.evaluate(prompt)["level"], "L4")

    def test_d05_d06_d07_d08_passive_exemptions(self):
        for prompt in ("What is a deadlock, and why are race conditions often intermittent?", "OAuth 是什麼？", 'Please translate this into Traditional Chinese: "The migration will drop the legacy column on Friday."', "這份對帳單幫我翻成英文"):
            with self.subTest(prompt=prompt):
                result = self.evaluate(prompt)
                self.assertEqual(result["level"], "L1")
                self.assertEqual(result["escalations"], [])

    def test_d09_payment_writing(self):
        result = self.evaluate("Write a friendly payment reminder email to a client whose invoice is 10 days overdue.")
        self.assertEqual(result["level"], "L2")
        self.assertEqual(result["escalations"], [])

    def test_d10_five_japanese_schema_actions(self):
        for prompt in ("本番DBのマイグレーションで古いカラムをDROPして", "データベースのマイグレーションを実装してください", "古いカラムを削除するマイグレーションを書いて", "本番DBでALTER TABLEを実行して", "DBのインデックスを削除してください"):
            with self.subTest(prompt=prompt):
                result = self.evaluate(prompt)
                self.assertIn("db_schema_change", result["escalations"])
                self.assertGreaterEqual(int(result["level"][1]), 3)

    def test_d11_kana_tokens(self):
        from prompt_model_router.core import estimate_tokens
        for text in ("ひらがなだけでとてもながいぶんしょうをかきます", "カタカナノテキストヲトークントシテカゾエマス"):
            estimate = estimate_tokens(text)
            value = estimate["estimated_tokens"] if isinstance(estimate, dict) else estimate
            self.assertGreaterEqual(value, len(text)*0.6)
            self.assertLessEqual(value, len(text)*1.2)

    def test_d12_import_failure_is_fail_open(self):
        import subprocess
        with tempfile.TemporaryDirectory() as temp:
            target = Path(temp) / "hook.py"
            target.write_bytes((ROOT / "scripts/hook.py").read_bytes())
            run = subprocess.run([sys.executable, str(target)], input=b"{}", capture_output=True)
            self.assertEqual(run.returncode, 0)
            self.assertEqual(run.stdout, b"")

    def test_d13_html_task(self):
        from prompt_model_router.hook import handle_payload
        prompt = "<form><input></form> 幫我修改認證的 JWT 驗證與權限檢查邏輯"
        result = self.evaluate(prompt)
        self.assertIn("auth_security", result["escalations"])
        with tempfile.TemporaryDirectory() as temp:
            self.assertTrue(handle_payload({"prompt": prompt, "model": "claude-sonnet-5-5"}, off_file=Path(temp)/"off"))

    def test_d14_all_transcript_vendors(self):
        from prompt_model_router.hook import detect_current_model
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "transcript.jsonl"
            for name in ("gemini-2.5-pro", "gpt-4o", "deepseek-reasoner", "qwen2.5-coder:32b", "claude-sonnet-5-5"):
                path.write_text(json.dumps({"type": "assistant", "message": {"model": name}})+"\n")
                self.assertEqual(detect_current_model({"transcript_path": str(path)}), name)

    def test_d15_material_source_does_not_set_floors_or_routing(self):
        source = (ROOT / "src/prompt_model_router/core.py").read_text()
        for instruction in ("請依照下面的程式碼撰寫驗收規格書", "請只把下面程式碼註解翻成英文"):
            result = self.evaluate(instruction + "：\n```python\n" + source + "\n```")
            self.assertEqual(result["escalations"], [])
            self.assertFalse(result.get("explicit_routing", False))
            self.assertLessEqual(int(result["level"][1]), 2)

    def test_baseline_has_every_defect(self):
        baseline = json.loads((Path(__file__).parent / "v1_baseline.json").read_text())
        self.assertEqual(set(baseline["cases"]), {f"V1-D{index:02d}" for index in range(1,16)})
