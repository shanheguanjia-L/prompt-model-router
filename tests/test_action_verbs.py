"""動作同義詞不能因動詞拼法不同而繞過風險閘門。"""
import sys
from pathlib import Path
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/"src"))
import network_guard
network_guard.install()

from prompt_model_router import evaluate


class ActionVerbTests(unittest.TestCase):
    def test_construction_and_debugging_verbs(self):
        cases = [
            ("Build an OAuth authentication middleware.", "auth_security", "L3"),
            ("Debug a flaky deadlock that cannot be reproduced.", "concurrency_heisenbug", "L4"),
            ("Please create a migration for an obsolete database column.", "db_schema_change", "L3"),
        ]
        for prompt, floor, level in cases:
            with self.subTest(prompt=prompt):
                result = evaluate(prompt)
                self.assertIn(floor, result.escalations)
                self.assertEqual(result.level, level)

    def test_conceptual_build_and_debug_terms_are_questions(self):
        for prompt in ("What is a build system?", "What does debugging a deadlock mean?"):
            with self.subTest(prompt=prompt):
                result = evaluate(prompt)
                self.assertEqual(result.intent, "question")
                self.assertEqual(result.escalations, [])
