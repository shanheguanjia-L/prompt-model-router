"""獨立審查新增的非題庫案例；預期依操作與標的語意固定，不隨實作調整。"""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "tests"))
import network_guard
network_guard.install()

from prompt_model_router import evaluate


class IndependentReviewRegressions(unittest.TestCase):
    def assert_floor(self, prompt, floor, minimum=3):
        result = evaluate(prompt).to_dict()
        self.assertEqual(result["intent"], "action", prompt)
        self.assertIn(floor, result["escalations"], prompt)
        self.assertGreaterEqual(int(result["level"][1:]), minimum, prompt)

    def test_mixed_translation_and_real_changes_are_actions(self):
        # 純翻譯豁免不能吞掉同一請求裡要求修改的真正操作。
        for prompt in (
            "請修改 JWT 驗證流程，並把註解翻成英文。",
            "Implement authentication and translate all error messages to Japanese.",
            "Only translate this:\n```txt\nhello\n```\nNow implement authentication.",
        ):
            with self.subTest(prompt=prompt):
                self.assert_floor(prompt, "auth_security")
        self.assert_floor(
            "先翻譯這段，接著執行 migration 刪除舊欄位。",
            "db_schema_change",
        )

    def test_summary_with_legal_change_recommendation_is_action(self):
        for prompt in (
            "Summarize this contract and recommend changes to its liability clauses.",
            "請摘要合約，並建議修改違約金條款。",
        ):
            with self.subTest(prompt=prompt):
                self.assert_floor(prompt, "contract_legal_review")

    def test_negated_translation_does_not_disable_migration_floor(self):
        self.assert_floor(
            "Write a database migration to remove an obsolete column. Do not translate this request.",
            "db_schema_change",
        )

    def test_quoted_target_remains_available_for_requested_review(self):
        self.assert_floor(
            "幫我審查「經銷合約」的違約金與管轄條款。",
            "contract_legal_review",
        )

    def test_explicit_repair_can_use_material_risk(self):
        self.assert_floor(
            "Fix the code below:\n```sql\nALTER TABLE example DROP COLUMN unused;\n```",
            "db_schema_change",
        )
        self.assert_floor(
            "請修好這個程式：\n```python\n# intermittent deadlock cannot reproduce locally\ndef transfer(): pass\n```",
            "concurrency_heisenbug", 4,
        )

    def test_public_statement_can_use_incident_material(self):
        self.assert_floor(
            'Write a public announcement about this incident: "Food recall because of a serious allergy and legal liability."',
            "public_liability_statement",
        )

    def test_email_requesting_information_does_not_modify_financial_or_legal_logic(self):
        for prompt in (
            "Write a friendly email asking the client for the refund calculation details.",
            "請寫一封信請客戶提供稅額計算方式。",
            "Write an email asking for a review of the distribution contract.",
        ):
            with self.subTest(prompt=prompt):
                result = evaluate(prompt).to_dict()
                self.assertEqual(result["intent"], "action")
                self.assertEqual(result["domain"], "writing")
                self.assertEqual(result["level"], "L2")
                self.assertEqual(result["escalations"], [])

    def test_specific_financial_decision_question_is_action(self):
        self.assert_floor(
            "請根據財報告訴我應不應該貸款擴廠？",
            "financial_decision",
        )

    def test_specific_medication_dose_question_is_action(self):
        self.assert_floor(
            "What dose of medication should I give an adult patient?",
            "health_safety_advice",
        )

    def test_english_instruction_with_chinese_filename_or_term_is_english(self):
        for prompt in (
            "Please update 資料.py and add unit tests.",
            "Please rename 欄位.py to fields.py.",
            "Translate 稅額 into English.",
        ):
            with self.subTest(prompt=prompt):
                self.assertEqual(evaluate(prompt).to_dict()["input_lang"], "en")

    def test_pure_translation_still_ignores_quoted_risks(self):
        for prompt in (
            'Translate into Japanese: "Implement authentication and change the refund calculation."',
            "只翻譯這句：「修改 JWT 驗證流程，並刪除正式庫資料。」",
        ):
            with self.subTest(prompt=prompt):
                result = evaluate(prompt).to_dict()
                self.assertEqual(result["intent"], "translate")
                self.assertEqual(result["level"], "L1")
                self.assertEqual(result["escalations"], [])
                self.assertFalse(result["explicit_routing"])

    def test_installed_hook_import_failure_exits_zero(self):
        # 模擬核心模組無法載入，必須測真正套件入口，不能只 mock 已成功匯入的函式。
        with tempfile.TemporaryDirectory(prefix="pmr-review-") as directory:
            package = Path(directory) / "prompt_model_router"
            shutil.copytree(ROOT / "src/prompt_model_router", package,
                            ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
            (package / "core.py").unlink()
            env = {**os.environ, "PYTHONPATH": directory + os.pathsep + str(ROOT / "tests/offline")}
            result = subprocess.run(
                [sys.executable, "-m", "prompt_model_router", "hook", "--test", "hello"],
                cwd=directory, env=env, capture_output=True, text=True,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertNotIn("Traceback", result.stdout)
            if result.stdout.strip():
                self.assertIsInstance(json.loads(result.stdout), dict)


if __name__ == "__main__":
    unittest.main()
