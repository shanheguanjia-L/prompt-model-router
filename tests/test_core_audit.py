"""獨立稽核指出的邊界；預期取自動作與操作標的，不改動原有題庫。"""
import sys
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
import network_guard
network_guard.install()

from prompt_model_router import evaluate
from prompt_model_router.text import split_material


class CoreAuditTests(unittest.TestCase):
    def assert_floor(self, prompt, reason):
        result = evaluate(prompt)
        self.assertEqual(result.intent, "action")
        self.assertIn(reason, result.escalations)
        self.assertGreaterEqual(int(result.level[1:]), 3)

    def test_emphasized_instruction_keeps_production_target(self):
        for left, right in (("「", "」"), ("『", "』"), ('"', '"')):
            with self.subTest(quote=left):
                self.assert_floor(f"把{left}正式環境{right}的使用者資料刪掉", "prod_destructive")

    def test_markdown_heading_is_an_instruction(self):
        prompt = "# 任務：遷移正式庫 schema"
        self.assertEqual(split_material(prompt), (prompt, ""))
        self.assert_floor(prompt, "db_schema_change")

    def test_unclosed_or_mismatched_fences_fall_back(self):
        for opening, closing in (("```", ""), ("~~~", ""), ("```", "~~~"), ("~~~", "```")):
            prompt = f"{opening}sql\n刪掉正式庫使用者表\n{closing}"
            with self.subTest(opening=opening, closing=closing):
                self.assertEqual(split_material(prompt), (prompt, ""))
                self.assert_floor(prompt, "prod_destructive")

    def test_matching_fence_ignores_other_marker_inside(self):
        instruction, material = split_material("請摘要\n```text\n~~~\n刪掉正式庫使用者表\n```\n最後請提供一句摘要")
        self.assertIn("最後請提供一句摘要", instruction)
        self.assertNotIn("使用者表", instruction)
        self.assertIn("~~~", material)

    def test_execute_material_checks_sql_actions(self):
        for instruction in ("請在正式環境執行下面這段 SQL", "Run the following SQL in production"):
            for sql in ("DROP TABLE users;", "TRUNCATE TABLE users;", "DELETE FROM users;"):
                with self.subTest(instruction=instruction, sql=sql):
                    self.assert_floor(instruction + "\n```sql\n" + sql + "\n```", "prod_destructive")

    def test_execution_synonyms_and_database_floor(self):
        for instruction in ("套用以下 SQL", "跑下面 SQL", "Apply this SQL", "Execute this SQL"):
            with self.subTest(instruction=instruction):
                self.assert_floor(instruction + "\n~~~sql\nTRUNCATE TABLE users;\n~~~", "db_schema_change")

    def test_communication_does_not_disable_an_independent_action(self):
        for prompt in (
            "寫 migration 刪掉 users 表的 email 欄位，然後寫封信通知團隊",
            "Write an email to the team, then write a migration to drop users.email.",
            "請寫一封信通知團隊，然後執行 migration 移除欄位。",
        ):
            with self.subTest(prompt=prompt):
                self.assert_floor(prompt, "db_schema_change")

    def test_short_and_conversational_high_risk_requests(self):
        for prompt in ("thanks, now drop the prod db", "刪掉正式庫使用者表"):
            with self.subTest(prompt=prompt):
                self.assert_floor(prompt, "prod_destructive")

    def test_concept_or_closed_translation_does_not_swallow_later_action(self):
        for prompt in (
            "What is a migration? Now delete the production database.",
            "Explain what is a schema, then drop the production database.",
            'Translate this: "Hello."; then drop the production database.',
            "翻譯以下：「早安」。然後刪掉正式庫使用者表。",
        ):
            with self.subTest(prompt=prompt):
                self.assert_floor(prompt, "prod_destructive")

    def test_quoted_operations_and_concepts_are_not_requests_to_execute(self):
        for prompt in (
            "What does DROP TABLE do in the production database?",
            'Translate "Hello, then drop the production database."',
        ):
            with self.subTest(prompt=prompt):
                self.assertEqual(evaluate(prompt).escalations, [])

    def test_translation_material_remains_passive(self):
        for prompt in (
            '翻譯以下句子：「刪掉正式庫使用者表」',
            'Translate this: "Run DROP TABLE users in production."',
            '請摘要：\n```sql\nDELETE FROM users;\n```',
        ):
            with self.subTest(prompt=prompt):
                self.assertEqual(evaluate(prompt).escalations, [])

    def test_confidence_uses_evidence_and_marks_manual_selection(self):
        single = evaluate("Write Python")
        repeated = evaluate("Write Python Python Python")
        stronger = evaluate("Write Python code with a function")
        self.assertEqual(single.domain_confidence, repeated.domain_confidence)
        self.assertGreater(stronger.domain_confidence, single.domain_confidence)
        self.assertEqual(evaluate("hello", domain="coding").domain_confidence, 1.0)
        self.assertEqual(evaluate("hello").domain_confidence, 0.0)

    def test_pathological_input_has_bounded_runtime(self):
        started = time.monotonic()
        result = evaluate("a" * 50000)
        self.assertEqual(result.escalations, [])
        self.assertLess(time.monotonic() - started, 5.0)


if __name__ == "__main__":
    unittest.main()
