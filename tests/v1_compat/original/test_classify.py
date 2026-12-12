import json
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = ROOT / "scripts"
sys.path.insert(0, str(SCRIPTS_DIR))


class TestClassifyPrompt(unittest.TestCase):
    def setUp(self):
        import classify
        self.classify = classify

    def test_l1_simple_translation_and_formatting(self):
        cases = [
            "把這段英文翻成繁體中文：Welcome to our developer documentation.",
            "把下面兩行 CSV 轉成 JSON 陣列：item,qty\npen,3\nbook,5",
            "Python 怎麼把字串裡的空白全部去掉？",
            "Translate this sentence to Japanese: Have a nice weekend.",
        ]
        for prompt in cases:
            with self.subTest(prompt=prompt):
                res = self.classify.evaluate_prompt(prompt)
                self.assertEqual(res["level"], "L1", f"Expected L1 for {prompt!r}, got {res}")
                self.assertLess(res["score"], 25)
                self.assertEqual(res["subagent_tier"], "flash_lite")

    def test_l2_daily_single_file_coding_and_bugfix(self):
        cases = [
            "幫我寫一個 Python 函式 parse_duration(text)，支援 5m、2h、30s 轉成秒數，並附上 unittest 單元測試。",
            "修好 utils/parser.py 的 ValueError：當輸入空字串時回傳預設字典而不是拋出例外，順便補一個測試。",
            "讀一下 scripts/format_table.py，解釋裡面對齊欄寬的迴圈是怎麼算的。",
            "Write a TypeScript helper function debounce(fn, delayMs) in src/utils/debounce.ts with unit tests.",
        ]
        for prompt in cases:
            with self.subTest(prompt=prompt):
                res = self.classify.evaluate_prompt(prompt)
                self.assertEqual(res["level"], "L2", f"Expected L2 for {prompt!r}, got {res}")
                self.assertGreaterEqual(res["score"], 25)
                self.assertLess(res["score"], 50)
                self.assertEqual(res["subagent_tier"], "flash")

    def test_l3_cross_module_refactor_and_root_cause_debug(self):
        cases = [
            "把預約狀態判斷從 router、service、worker 三個模組抽成共用狀態機，更新所有整合測試，確保既有 REST API 回傳格式完全相容。",
            "為什麼批次匯入超過五千筆資料時記憶體會一路暴增不釋放？幫我跨模組追出根因、比較兩種修法並附上驗證測試。",
            "設計支援多幣別退貨與部分折讓的資料表結構與 API 規格，分析兩種拆帳寫法的優缺點與邊界條件。",
        ]
        for prompt in cases:
            with self.subTest(prompt=prompt):
                res = self.classify.evaluate_prompt(prompt)
                self.assertIn(res["level"], ("L3", "L4"), f"Expected >=L3 for {prompt!r}, got {res}")
                self.assertEqual(res["level"], "L3", f"Expected L3 for {prompt!r}, got {res}")
                self.assertEqual(res["subagent_tier"], "pro")

    def test_hard_escalation_short_high_stakes_prompts_floor_at_l3(self):
        cases = [
            "寫一個資料庫 migration 把舊欄位 drop 掉並搬移既有索引",
            "修改 OAuth JWT token 簽章驗證與管理員權限檢查邏輯",
            "調整對帳單稅額四捨五入與退款扣款計算",
        ]
        for prompt in cases:
            with self.subTest(prompt=prompt):
                res = self.classify.evaluate_prompt(prompt)
                self.assertIn(res["level"], ("L3", "L4"), f"Expected high-stakes floor >=L3 for {prompt!r}, got {res}")
                self.assertIn("high_stakes_floor", res["escalations"])

    def test_l4_short_heisenbug_concurrency_trap(self):
        prompt = "高併發下偶爾會發生死鎖，而且重跑測試又不會穩定重現，幫我找出所有可能的競爭條件並設計重現與驗證方法。"
        res = self.classify.evaluate_prompt(prompt)
        self.assertEqual(res["level"], "L4", f"Expected L4 for concurrency trap, got {res}")
        self.assertIn("concurrency_heisenbug_trap", res["escalations"])
        self.assertEqual(res["subagent_tier"], "pro")

    def test_l4_full_architecture_and_zero_downtime_high_stakes(self):
        cases = [
            "從零設計一套多租戶沙箱執行平台架構：隔離網路與檔案系統、防止提示詞注入繞過驗收測試、支援失敗自動回滾與稽核軌跡，比較三種隔離方案優缺點並寫出完整規格書。",
            "在不關機（zero-downtime）的前提下，把單體帳務系統的同步扣款遷移成跨服務事件驅動架構，保證冪等、對帳一致與補償交易，並列出所有故障模式與回滾策略。",
        ]
        for prompt in cases:
            with self.subTest(prompt=prompt):
                res = self.classify.evaluate_prompt(prompt)
                self.assertEqual(res["level"], "L4", f"Expected L4 for {prompt!r}, got {res}")

    def test_ambiguous_short_prompt_flags_semantic_check(self):
        res = self.classify.evaluate_prompt("幫我把這個檔案修好")
        self.assertTrue(res["semantic_check_needed"])

    def test_current_model_mismatch_advisor(self):
        # Overkill: using Opus (tier 4) on L1 translation
        over = self.classify.evaluate_prompt(
            "把 Hello world 翻成繁體中文",
            current_model="claude-opus-4-6",
        )
        self.assertEqual(over["model_fit"]["status"], "overkill")

        # Underpowered: using Haiku (tier 1) on L4 architecture/deadlock
        under = self.classify.evaluate_prompt(
            "高併發下偶爾發生死鎖且無法重現，找出所有競爭條件並設計驗證方案",
            current_model="claude-haiku",
        )
        self.assertEqual(under["model_fit"]["status"], "underpowered")

        # Underpowered on high-stakes L3 when using Flash/Sonnet? Wait: tier 1 (flash-lite) on L3 high-stakes
        under_stakes = self.classify.evaluate_prompt(
            "寫一個資料庫 migration 把舊欄位 drop 掉",
            current_model="gemini-flash-lite",
        )
        self.assertEqual(under_stakes["model_fit"]["status"], "underpowered")

        # Matched: using Sonnet (tier 2) on L2 coding task
        matched = self.classify.evaluate_prompt(
            "幫我寫一個 Python 函式 parse_duration(text) 並附上 unittest 單元測試。",
            current_model="claude-sonnet",
        )
        self.assertEqual(matched["model_fit"]["status"], "matched")

    def test_cli_json_and_stdin(self):
        script = SCRIPTS_DIR / "classify.py"
        proc = subprocess.run(
            [sys.executable, str(script), "--json", "--current-model", "opus", "把 apple 翻成中文"],
            capture_output=True,
            text=True,
            check=True,
        )
        payload = json.loads(proc.stdout)
        self.assertEqual(payload["level"], "L1")
        self.assertEqual(payload["model_fit"]["status"], "overkill")
        self.assertIn("claude", payload["models"])
        self.assertIn("gemini", payload["models"])
        self.assertIn("openai", payload["models"])

        proc_stdin = subprocess.run(
            [sys.executable, str(script), "--stdin", "--json"],
            input="寫一個資料庫 migration 更新權限表與索引",
            capture_output=True,
            text=True,
            check=True,
        )
        payload_stdin = json.loads(proc_stdin.stdout)
        self.assertIn(payload_stdin["level"], ("L3", "L4"))

    def test_no_false_positive_escalation_on_pure_translation_or_glossary_question(self):
        cases = [
            "把這句英文翻成繁體中文：Please check your monthly billing statement and refund policy.",
            "把這句英文翻成繁體中文：Please update your monthly billing statement and modify OAuth permissions.",
            "Translate to Japanese: Drop old database migration column before payment refund.",
            "用兩句話解釋什麼是資料庫 migration？",
            "Translate to Traditional Chinese: OAuth token signature expired.",
        ]
        for prompt in cases:
            with self.subTest(prompt=prompt):
                res = self.classify.evaluate_prompt(prompt)
                self.assertEqual(res["level"], "L1", f"Pure translation/definition should stay L1: {prompt!r} -> {res}")
                self.assertNotIn("high_stakes_floor", res["escalations"])

    def test_l3_model_on_l4_hard_trap_is_flagged_underpowered(self):
        res = self.classify.evaluate_prompt(
            "高併發下偶爾會發生死鎖，而且重跑測試又不會穩定重現，幫我找出所有可能的競爭條件並設計重現與驗證方法。",
            current_model="claude-sonnet-5-5 (extended thinking)",
        )
        self.assertEqual(res["level"], "L4")
        self.assertEqual(res["model_fit"]["status"], "underpowered")

    def test_security_audit_and_english_heisenbug_escalate_properly(self):
        audit = self.classify.evaluate_prompt("幫我稽核這支登入 API 的權限檢查與 SQL injection 資安漏洞")
        self.assertIn(audit["level"], ("L3", "L4"))
        self.assertIn("high_stakes_floor", audit["escalations"])

        en_trap = self.classify.evaluate_prompt(
            "Intermittent deadlock under heavy concurrency, cannot reproduce in CI. Identify all race conditions and verification strategy."
        )
        self.assertEqual(en_trap["level"], "L4")
        self.assertIn("concurrency_heisenbug_trap", en_trap["escalations"])

    def test_empty_prompt_and_model_tier_variants(self):
        empty = self.classify.evaluate_prompt("   ")
        self.assertEqual(empty["level"], "L1")

        self.assertEqual(self.classify.parse_model_tier("gpt-4o-mini"), 1)
        self.assertEqual(self.classify.parse_model_tier("o4-mini"), 2)
        self.assertEqual(self.classify.parse_model_tier("claude-sonnet-5-5 (extended thinking)"), 3)
        self.assertEqual(self.classify.parse_model_tier("claude-opus-5-5"), 4)


if __name__ == "__main__":
    unittest.main()
