"""Hook 邊界、失敗放行、隱私及安全狀態檔測試。"""
import contextlib
import io
import json
import os
from pathlib import Path
import random
import stat
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
import network_guard
network_guard.install()

from prompt_model_router import hook


class HookV2(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.directory = Path(self.temp.name)
        self.state = self.directory / "state"
        self.off = self.directory / "off"

    def handle(self, data):
        return hook.handle_payload(data, state_dir=self.state, off_file=self.off)

    def test_unknown_model_guards_known_risk_and_keeps_normal_tasks_silent(self):
        prompt = "Find the intermittent deadlock race condition that cannot be reproduced locally."
        for name in (None, "auto", "unknown-provider-v7", "prompt-pro-max"):
            claude = json.loads(self.handle({"prompt": prompt, "model": name}))
            self.assertIn("L4", claude["hookSpecificOutput"]["additionalContext"])
            other = json.loads(self.handle({"lastUserInput": prompt, "modelName": name}))
            self.assertIn("L4", other["injectSteps"][0]["systemMessage"]["systemMessage"])
            normal = "Write a Python function with unit tests."
            self.assertEqual(self.handle({"prompt": normal, "model": name}), "")
            self.assertEqual(self.handle({"lastUserInput": normal, "modelName": name}), "{}")

    def test_output_shape_matches_recorded_v1(self):
        fixtures = json.loads((ROOT / "tests/regression/hook_fixtures.json").read_text())
        def shape(value):
            if isinstance(value, dict):
                return {key: shape(item) for key,item in value.items()}
            if isinstance(value, list):
                return [shape(item) for item in value]
            return type(value).__name__
        for fixture in fixtures:
            with self.subTest(id=fixture["id"]):
                before = fixture["v1_output"]
                after = self.handle(fixture["payload"])
                if not before or before == "{}":
                    self.assertEqual(after, before)
                else:
                    self.assertEqual(shape(json.loads(before)), shape(json.loads(after)))

    def test_one_thousand_fuzz_payloads_fail_open(self):
        rng = random.Random(20261212)
        fixed = [b"", b"{", b"[", b"null", b"true", b"1", b'"text"', b"\xff\xfe\x80", b"["*4000, b"x"*1_100_000]
        payloads = fixed + [rng.randbytes(rng.randrange(0, 600)) for _ in range(990)]
        for index, raw in enumerate(payloads):
            with self.subTest(index=index):
                stream = io.TextIOWrapper(io.BytesIO(raw), encoding="utf-8", errors="strict")
                output = io.StringIO()
                with patch.object(sys, "stdin", stream), contextlib.redirect_stdout(output):
                    self.assertEqual(hook.main([]), 0)
                text = output.getvalue().strip()
                if text:
                    self.assertIsInstance(json.loads(text), dict)
                self.assertNotIn("Traceback", text)
        for raw in fixed:
            run = subprocess.run([sys.executable, str(ROOT / "scripts/hook.py")], input=raw, capture_output=True)
            self.assertEqual(run.returncode, 0)
            self.assertNotIn(b"Traceback", run.stdout)
            if run.stdout.strip():
                self.assertIsInstance(json.loads(run.stdout), dict)

    def test_corrupt_registry_and_read_only_state_fail_open(self):
        bad = self.directory / "models.json"
        bad.write_text("{broken")
        payload = {"lastUserInput": "Modify OAuth JWT authentication permission checks.", "modelName": "claude-sonnet-5-5", "conversationId": "synthetic-conversation"}
        self.state.mkdir()
        (self.state / "seen.json").write_text("{broken")
        with patch.dict(os.environ, {"PMR_REGISTRY": str(bad)}):
            result = self.handle(payload)
            self.assertIsInstance(json.loads(result), dict)
        with patch.object(hook.os, "chmod", side_effect=PermissionError("唯讀測試")):
            result = self.handle(payload)
            self.assertIsInstance(json.loads(result), dict)

    def test_state_permissions_hashes_and_capacity(self):
        for index in range(110):
            hook.check_and_mark_seen(self.state, f"虛構對話-{index}", f"虛構提示-{index}")
        saved = self.state / "seen.json"
        raw = saved.read_text()
        values = json.loads(raw)
        self.assertEqual(len(values), 100)
        self.assertNotIn("虛構", raw)
        for key,value in values.items():
            self.assertRegex(key, r"^[0-9a-f]{64}$")
            self.assertRegex(value, r"^[0-9a-f]{64}$")
        if os.name != "nt":
            self.assertEqual(stat.S_IMODE(self.state.stat().st_mode), 0o700)
            self.assertEqual(stat.S_IMODE(saved.stat().st_mode), 0o600)

    def test_same_turn_dedup_and_new_turn_repeat(self):
        data = {"hookEventName": "PreInvocation", "lastUserInput": "Find the intermittent deadlock race condition.", "modelName": "claude-sonnet-5-5", "conversationId": "synthetic-session", "invocationNum": 1}
        self.assertIn("injectSteps", json.loads(self.handle(data)))
        self.assertEqual(self.handle({**data, "invocationNum": 2}), "{}")
        self.assertIn("injectSteps", json.loads(self.handle(data)))
        self.assertIn("injectSteps", json.loads(self.handle({**data, "turnId": "next-turn", "invocationNum": 2})))

    def test_off_switch_all_fixture_platforms(self):
        self.off.touch()
        fixtures = json.loads((ROOT / "tests/regression/hook_fixtures.json").read_text())
        for fixture in fixtures:
            is_other = "lastUserInput" in fixture["payload"]
            self.assertEqual(self.handle(fixture["payload"]), "{}" if is_other else "")

    def test_all_golden_off_switch_and_no_prompt_echo(self):
        files = sorted((ROOT / "tests/golden").glob("*.jsonl"))
        self.assertTrue(files)
        total = 0
        for path in files:
            for line in path.read_text(encoding="utf-8").splitlines():
                row = json.loads(line)
                prompt = row["prompt"]
                for other in (False, True):
                    payload = {"lastUserInput": prompt, "modelName": row["hook_current_model"]} if other else {"prompt": prompt, "model": row["hook_current_model"]}
                    output = self.handle(payload)
                    if output and output != "{}":
                        result = json.loads(output)
                        message = result["injectSteps"][0]["systemMessage"]["systemMessage"] if other else result["hookSpecificOutput"]["additionalContext"]
                        self.assertFalse(any(prompt[i:i+12] in message for i in range(max(0, len(prompt)-11))), row["id"])
                    self.off.touch()
                    self.assertEqual(self.handle(payload), "{}" if other else "", row["id"])
                    self.off.unlink()
                total += 1
        self.assertGreaterEqual(total, 400)

    def test_material_cannot_ask_for_routing(self):
        text = "請只把下面的註解翻成英文：\n```\n# 模型路由 which model\n# 偶發死鎖與 migration\n```"
        self.assertEqual(self.handle({"prompt": text, "model": "claude-sonnet-5-5"}), "")

    def test_guidance_never_echoes_prompt(self):
        prompt = "Please modify JWT authentication checks for this synthetic request identifier sketched-only-for-testing."
        result = self.handle({"prompt": prompt, "model": "claude-sonnet-5-5"})
        self.assertTrue(result)
        message = json.loads(result)["hookSpecificOutput"]["additionalContext"]
        self.assertFalse(any(prompt[i:i+12] in message for i in range(len(prompt)-11)))

    def test_loader_exception_is_silent(self):
        with patch("prompt_model_router.core.evaluate", side_effect=ImportError("合成匯入失敗")):
            self.assertEqual(self.handle({"prompt": "Modify OAuth authentication permissions.", "model": "claude-sonnet-5-5"}), "")

    def test_known_system_tag_only(self):
        self.assertEqual(self.handle({"prompt": "<system-reminder>Modify OAuth authentication permissions.</system-reminder>", "model": "claude-sonnet-5-5"}), "")
        self.assertTrue(self.handle({"prompt": "<form></form> Modify OAuth authentication permissions.", "model": "claude-sonnet-5-5"}))
