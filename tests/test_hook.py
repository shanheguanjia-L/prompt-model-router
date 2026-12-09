import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = ROOT / "scripts"
sys.path.insert(0, str(SCRIPTS_DIR))


class TestRouterHook(unittest.TestCase):
    def setUp(self):
        import hook
        self.hook = hook
        self.tmp = tempfile.TemporaryDirectory()
        self.state_dir = Path(self.tmp.name) / "state"
        self.off_file = Path(self.tmp.name) / "off_flag"

    def tearDown(self):
        self.tmp.cleanup()

    def test_conversational_and_slash_prompts_are_silent(self):
        short_inputs = ["好", "A", "接上去", "繼續", "可以，謝謝", "/compact", "<system>hello</system>", "   "]
        for text in short_inputs:
            with self.subTest(text=text):
                claude_out = self.hook.handle_payload(
                    {"hook_event_name": "UserPromptSubmit", "session_id": "s1", "prompt": text, "model": "claude-opus-5-5"},
                    state_dir=self.state_dir,
                    off_file=self.off_file,
                )
                self.assertEqual(claude_out, "")

                agy_out = self.hook.handle_payload(
                    {"hookEventName": "PreInvocation", "conversationId": "c1", "lastUserInput": text, "modelName": "Gemini Pro"},
                    state_dir=self.state_dir,
                    off_file=self.off_file,
                )
                self.assertEqual(json.loads(agy_out), {})

    def test_matched_normal_task_is_silent(self):
        prompt = "幫我寫一個 Python 函式 parse_duration(text)，支援 5m、2h、30s 轉成秒數，並附上 unittest 單元測試。"
        claude_out = self.hook.handle_payload(
            {"hook_event_name": "UserPromptSubmit", "session_id": "s2", "prompt": prompt, "model": "claude-sonnet-5-5"},
            state_dir=self.state_dir,
            off_file=self.off_file,
        )
        self.assertEqual(claude_out, "")

        agy_out = self.hook.handle_payload(
            {"hookEventName": "PreInvocation", "conversationId": "c2", "lastUserInput": prompt, "modelName": "Gemini Flash"},
            state_dir=self.state_dir,
            off_file=self.off_file,
        )
        self.assertEqual(json.loads(agy_out), {})

    def test_underpowered_task_injects_subagent_upgrade_and_warning(self):
        prompt = "高併發下偶爾會發生死鎖，而且重跑測試又不會穩定重現，幫我找出所有可能的競爭條件並設計重現與驗證方法。"
        claude_raw = self.hook.handle_payload(
            {"hook_event_name": "UserPromptSubmit", "session_id": "s3", "prompt": prompt, "model": "claude-haiku"},
            state_dir=self.state_dir,
            off_file=self.off_file,
        )
        payload = json.loads(claude_raw)
        ctx = payload["hookSpecificOutput"]["additionalContext"]
        self.assertIn("L4", ctx)
        self.assertIn("underpowered", ctx)
        self.assertIn("opus", ctx.lower())

        agy_raw = self.hook.handle_payload(
            {"hookEventName": "PreInvocation", "conversationId": "c3", "lastUserInput": prompt, "modelName": "Gemini Flash-Lite"},
            state_dir=self.state_dir,
            off_file=self.off_file,
        )
        agy_payload = json.loads(agy_raw)
        self.assertIn("injectSteps", agy_payload)
        sys_msg = agy_payload["injectSteps"][0]["systemMessage"]["systemMessage"]
        self.assertIn("L4", sys_msg)
        self.assertIn("pro", sys_msg.lower())

    def test_overkill_task_injects_quota_saving_guidance(self):
        prompt = "把這段英文翻成繁體中文：Welcome to our developer documentation and release notes."
        claude_raw = self.hook.handle_payload(
            {"hook_event_name": "UserPromptSubmit", "session_id": "s4", "prompt": prompt, "model": "claude-opus-5-5"},
            state_dir=self.state_dir,
            off_file=self.off_file,
        )
        payload = json.loads(claude_raw)
        ctx = payload["hookSpecificOutput"]["additionalContext"]
        self.assertIn("L1", ctx)
        self.assertIn("overkill", ctx)
        self.assertIn("haiku", ctx.lower())

    def test_explicit_routing_question_always_injects_even_when_matched(self):
        prompt = "這題該用什麼模型執行：幫我寫一個 Python 函式計算移動平均並附單測"
        claude_raw = self.hook.handle_payload(
            {"hook_event_name": "UserPromptSubmit", "session_id": "s5", "prompt": prompt, "model": "claude-sonnet-5-5"},
            state_dir=self.state_dir,
            off_file=self.off_file,
        )
        payload = json.loads(claude_raw)
        ctx = payload["hookSpecificOutput"]["additionalContext"]
        self.assertIn("L2", ctx)
        self.assertIn("Claude", ctx)
        self.assertIn("Gemini", ctx)

    def test_antigravity_preinvocation_deduplicates_within_same_turn(self):
        prompt = "高併發下偶爾會發生死鎖且無法穩定重現，找出所有競爭條件並設計重現方案。"
        ev = {
            "hookEventName": "PreInvocation",
            "conversationId": "conv-dedup-1",
            "invocationNum": 1,
            "lastUserInput": prompt,
            "modelName": "Gemini Flash-Lite",
        }
        first = json.loads(self.hook.handle_payload(ev, state_dir=self.state_dir, off_file=self.off_file))
        self.assertIn("injectSteps", first)

        # Tool loop continuation in same turn has same conversationId + lastUserInput
        ev2 = {**ev, "invocationNum": 2}
        second = json.loads(self.hook.handle_payload(ev2, state_dir=self.state_dir, off_file=self.off_file))
        self.assertEqual(second, {})

    def test_kill_switch_disables_hook_cleanly(self):
        self.off_file.write_text("", encoding="utf-8")
        prompt = "高併發下偶爾會發生死鎖且無法穩定重現，找出所有競爭條件。"
        out = self.hook.handle_payload(
            {"hook_event_name": "UserPromptSubmit", "session_id": "s6", "prompt": prompt, "model": "claude-haiku"},
            state_dir=self.state_dir,
            off_file=self.off_file,
        )
        self.assertEqual(out, "")

    def test_turn1_unknown_model_still_guards_high_stakes_and_l4(self):
        # Turn 1 with model="auto" (unknown tier): normal L2 stays silent, L4/high-stakes injects guard
        l2_out = self.hook.handle_payload(
            {"hookEventName": "PreInvocation", "conversationId": "c-auto-1", "lastUserInput": "寫一個 Python 函式 parse_duration 並附 unittest", "modelName": "auto"},
            state_dir=self.state_dir,
            off_file=self.off_file,
        )
        self.assertEqual(json.loads(l2_out), {})

        l4_out = self.hook.handle_payload(
            {"hookEventName": "PreInvocation", "conversationId": "c-auto-2", "lastUserInput": "高併發下偶爾發生死鎖且無法重現，找出所有競爭條件並設計重現方案", "modelName": "auto"},
            state_dir=self.state_dir,
            off_file=self.off_file,
        )
        self.assertIn("injectSteps", json.loads(l4_out))

    def test_cli_subprocess_execution_never_fails(self):
        script = SCRIPTS_DIR / "hook.py"
        # Broken JSON should still exit 0 (fail-open)
        proc = subprocess.run(
            [sys.executable, str(script)],
            input="{broken json",
            capture_output=True,
            text=True,
        )
        self.assertEqual(proc.returncode, 0)


if __name__ == "__main__":
    unittest.main()
