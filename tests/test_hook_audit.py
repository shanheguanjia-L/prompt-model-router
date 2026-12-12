"""獨立稽核指出的 Hook 邊界與效能回歸。"""
import contextlib
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from prompt_model_router import hook


class HookAudit(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.directory = Path(self.temp.name)
        self.registry = ROOT / "src/prompt_model_router/data/models.json"
        self.environment = patch.dict(os.environ, {
            "PMR_CURRENT_MODEL": "", "PMR_STATUSLINE_FILE": "", "PMR_REGISTRY": str(self.registry),
        })
        self.environment.start()
        self.addCleanup(self.environment.stop)

    def handle(self, data, **kwargs):
        return hook.handle_payload(data, state_dir=self.directory / "state", off_file=self.directory / "off", **kwargs)

    def run_main(self, raw, platform):
        output = io.StringIO()
        with patch.object(sys, "stdin", io.StringIO(raw)), contextlib.redirect_stdout(output):
            self.assertEqual(hook.main(["--platform", platform]), 0)
        return output.getvalue()

    def test_unknown_model_risk_guard_is_neutral_in_both_envelopes(self):
        for prompt, level in (("Write a database migration to drop a column.", "L3"),
                              ("Find the intermittent deadlock that cannot be reproduced.", "L4")):
            for other in (False, True):
                with self.subTest(level=level, other=other):
                    data = {"lastUserInput": prompt, "modelName": "auto"} if other else {"prompt": prompt, "model": "auto"}
                    result = json.loads(self.handle(data))
                    message = result["injectSteps"][0]["systemMessage"]["systemMessage"] if other else result["hookSpecificOutput"]["additionalContext"]
                    self.assertIn(level, message)
                    self.assertIn("high-risk", message)
                    self.assertIn("unknown", message)
                    self.assertNotIn("underpowered", message)

    def test_prompt_echo_scans_only_message_windows(self):
        class MeasuredPrompt(str):
            searches = 0

            def __getitem__(self, key):
                raise AssertionError("原始提示詞不可逐字切片")

            def __contains__(self, value):
                self.searches += 1
                return super().__contains__(value)

        message = "A fixed policy message without matching user material."
        prompt = MeasuredPrompt("z" * hook.MAX_PAYLOAD)
        self.assertFalse(hook._has_prompt_echo(message, prompt))
        self.assertEqual(prompt.searches, len(message) - 11)
        self.assertTrue(hook._has_prompt_echo(message, "user text " + message[7:19]))
        self.assertFalse(hook._has_prompt_echo("short", "short"))

    def test_main_parse_and_shape_errors_use_selected_platform(self):
        malformed = ("{", "null", "[]", '"text"', "1", "{}", '{"event":"unrecognized"}', "x" * (hook.MAX_PAYLOAD + 1))
        for platform in ("claude", "antigravity"):
            for raw in malformed:
                with self.subTest(platform=platform, prefix=raw[:20]):
                    self.assertEqual(self.run_main(raw, platform), "{}\n" if platform == "antigravity" else "")

    def test_main_loader_failure_preserves_antigravity_silence(self):
        with patch("prompt_model_router.core.evaluate", side_effect=ImportError("合成匯入失敗")):
            self.assertEqual(self.run_main('{"lastUserInput":"Modify production authentication"}', "antigravity"), "{}\n")

    def test_fifty_thousand_character_pathological_inputs_fail_open(self):
        for prompt in ("a" * 50000, "「" * 50000, "(" * 50000):
            with self.subTest(character=prompt[0]):
                self.assertEqual(self.handle({"prompt": prompt, "model": "auto"}), "")

    def test_hook_default_language_follows_prompt(self):
        english = json.loads(self.handle({"prompt": "Write a database migration to drop a column.", "model": "auto"}))
        self.assertIn("high-risk", english["hookSpecificOutput"]["additionalContext"])
        chinese = json.loads(self.handle({"prompt": "寫 migration 刪除資料庫欄位", "model": "auto"}))
        self.assertIn("高風險", chinese["hookSpecificOutput"]["additionalContext"])

    def test_statusline_is_opt_in_and_session_scoped(self):
        self.assertIsNone(hook.STATUSLINE_FILE)
        statusline = self.directory / "custom-statusline.json"
        statusline.write_text(json.dumps({"session_id": "same", "model": "custom-model"}))
        with patch.object(Path, "read_text", side_effect=AssertionError("不可讀預設 statusline")):
            self.assertIsNone(hook.detect_current_model({"session_id": "same"}))
        with patch.dict(os.environ, {"PMR_STATUSLINE_FILE": str(statusline)}):
            self.assertEqual(hook.detect_current_model({"session_id": "same"}), "custom-model")
            self.assertIsNone(hook.detect_current_model({"session_id": "different"}))

    def test_no_turn_id_dedup_expires_within_ten_minutes(self):
        state = self.directory / "state"
        with patch.object(hook.time, "time", return_value=1000):
            self.assertFalse(hook.check_and_mark_seen(state, "conversation", "prompt"))
        with patch.object(hook.time, "time", return_value=1100):
            self.assertTrue(hook.check_and_mark_seen(state, "conversation", "prompt"))
        with patch.object(hook.time, "time", return_value=1601):
            self.assertFalse(hook.check_and_mark_seen(state, "conversation", "prompt"))

    def test_turn_id_is_not_expired_by_time_window(self):
        state = self.directory / "state"
        with patch.object(hook.time, "time", return_value=1000):
            self.assertFalse(hook.check_and_mark_seen(state, "conversation", "prompt", "turn"))
        with patch.object(hook.time, "time", return_value=1601):
            self.assertTrue(hook.check_and_mark_seen(state, "conversation", "prompt", "turn"))
            self.assertFalse(hook.check_and_mark_seen(state, "conversation", "prompt", "next-turn"))

    def test_off_path_uses_the_configuration_directory(self):
        self.assertEqual(hook.DEFAULT_OFF_FILE.parts[-3:], (".config", "prompt-model-router", "off"))


if __name__ == "__main__":
    unittest.main()
