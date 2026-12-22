"""避免 E-P0-08 再次漏掃資料詞典、語言片段與題號。"""
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
from contextlib import ExitStack
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tools import audit_acceptance_boundaries as scanner
from tools.audit_acceptance_boundaries import fixture_prompts, fragments, overlap_audit


class AuditScannerTests(unittest.TestCase):
    def test_model_names_are_caught_but_tool_names_are_not(self):
        from tools.audit import model_literals
        for text in ("gemini-4-neon", "Gemini 2.5", "gemini_3", 'startswith("gemini-")', "claude-sonnet-5-6", "gpt-6"):
            self.assertTrue(model_literals(text), text)
        for text in ("pmr gemini", "GEMINI_API_KEY", "GOOGLE_GEMINI_BASE_URL", "from .gemini import run"):
            self.assertEqual(model_literals(text), [], text)

    def test_data_lexicon_and_python_share_full_scan(self):
        with tempfile.TemporaryDirectory(prefix="pmr-audit-scan-") as temporary:
            root = Path(temporary)
            (root / "tests").mkdir()
            prompt = "這是一個完整資料移轉範例 critical production ledger"
            (root / "tests/cases.json").write_text(json.dumps([
                {"id": "probe", "prompt": prompt}
            ], ensure_ascii=False), encoding="utf-8")
            folder = root / "src/package/data/lexicon"
            folder.mkdir(parents=True)
            (folder / "signals.json").write_text(json.dumps({"signal": prompt}, ensure_ascii=False), encoding="utf-8")
            (root / "src/package/example.py").write_text(
                '# ADV-probe floor-probe COL-probe negative-probe\nvalue = "CRITICAL  production ledger"\n', encoding="utf-8")
            cases, _ = fixture_prompts(root)
            result = overlap_audit(root, cases)
            self.assertEqual(result["source_file_count"], 2)
            self.assertTrue(result["chinese_8"])
            self.assertEqual({row["file"] for row in result["chinese_8"]}, {"src/package/data/lexicon/signals.json"})
            self.assertEqual({row["file"] for row in result["english_3_words"]},
                             {"src/package/data/lexicon/signals.json", "src/package/example.py"})
            self.assertEqual(len(result["case_id_literals"]), 4)
            self.assertFalse(result["strict_zero_overlap"])

    def test_holdout_is_not_an_evaluation_source(self):
        with tempfile.TemporaryDirectory(prefix="pmr-audit-source-") as temporary:
            root = Path(temporary)
            folder = root / "tests/fixtures"
            folder.mkdir(parents=True)
            (folder / "existing.json").write_text('{"id":"existing","prompt":"ordinary source example"}', encoding="utf-8")
            (folder / "holdout_audit_60.json").write_text('{"prompt":"private independent holdout"}', encoding="utf-8")
            cases, hashes = fixture_prompts(root)
            self.assertEqual(len(cases), 1)
            self.assertEqual(cases[0]["id"], "existing")
            self.assertEqual(list(hashes), ["tests/fixtures/existing.json"])

    def test_fragment_boundaries_require_eight_characters_or_three_words(self):
        self.assertEqual(list(fragments("一二三四五六七", "chinese_8")), [])
        self.assertEqual(list(fragments("alpha beta", "english_3_words")), [])
        self.assertEqual(list(fragments("alpha, beta gamma", "english_3_words")), [])
        self.assertEqual([value for value, _ in fragments("ALPHA  beta\ngamma delta", "english_3_words")],
                         ["alpha beta gamma", "beta gamma delta"])

    def test_cli_fails_for_overlap_and_fixture_read_even_when_other_checks_pass(self):
        for overlap, fixture_read in ((True, False), (False, True)):
            with self.subTest(overlap=overlap, fixture_read=fixture_read):
                with tempfile.TemporaryDirectory(prefix="pmr-audit-gate-") as temporary:
                    args = SimpleNamespace(root=Path(temporary), report=Path(temporary)/"report.json")
                    answers = {
                        "fixture_prompts": ([{"prompt":"existing evaluation fixture"}], {}),
                        "overlap_audit": {"strict_zero_overlap":not overlap,"chinese_8":[],"english_3_words":[],"case_id_literals":[]},
                        "import_audit": {"evaluation_isolated":True,"fixtures_not_read":not fixture_read},
                        "locale_audit": {"output_locale_does_not_change_decisions":True},
                        "v1_audit": {"all_identical_bytes":True},
                        "render_html": "<html></html>"}
                    with ExitStack() as stack:
                        stack.enter_context(patch("argparse.ArgumentParser.parse_args", return_value=args))
                        stack.enter_context(patch("builtins.print"))
                        for name, value in answers.items():
                            stack.enter_context(patch.object(scanner,name,return_value=value))
                        self.assertEqual(scanner.main(),1)


if __name__ == "__main__":
    unittest.main()
