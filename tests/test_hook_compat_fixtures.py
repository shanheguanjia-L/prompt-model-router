"""以隔離環境錄下的 v1 輸出驗證兩平台的相容結構與靜默。"""
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
import network_guard
network_guard.install()

from prompt_model_router import hook


def structure(value):
    if isinstance(value, dict):
        return {key: structure(item) for key, item in value.items()}
    if isinstance(value, list):
        return [structure(item) for item in value]
    return type(value).__name__


class HookCompatibilityFixtures(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.recording = json.loads((ROOT / "tests/fixtures/hook_v1.json").read_text(encoding="utf-8"))

    def handle(self, fixture, directory):
        clean_environment = {key: value for key, value in os.environ.items() if key not in ("PMR_REGISTRY", "PMR_CURRENT_MODEL", "ANTHROPIC_MODEL")}
        with patch.dict(os.environ, clean_environment, clear=True), patch.object(Path, "home", return_value=directory), patch.object(hook, "STATUSLINE_FILE", directory / "statusline.json"):
            return hook.handle_payload(fixture["payload"], state_dir=directory / ("state-" + fixture["id"]), off_file=directory / "off")

    def test_source_and_balanced_platform_coverage(self):
        self.assertEqual(self.recording["baseline"]["commit"], "e77a98f6b637e67c254645e4d2eb22fd240c725a")
        self.assertEqual(set(self.recording["baseline"]["files"]), {"scripts/classify.py", "scripts/hook.py"})
        for metadata in self.recording["baseline"]["files"].values():
            self.assertRegex(metadata["sha256"], r"^[0-9a-f]{64}$")
        for platform in ("claude", "antigravity"):
            for expectation in ("inject", "matched_silent"):
                fixtures = [row for row in self.recording["fixtures"] if row["platform"] == platform and row["expectation"] == expectation]
                self.assertGreaterEqual(len(fixtures), 2)
                for row in fixtures:
                    self.assertEqual(row["source"], "synthetic")
                    self.assertEqual(row["v1_model_fit"], "matched" if expectation == "matched_silent" else "underpowered")

    def test_injection_shapes_match_v1(self):
        with tempfile.TemporaryDirectory() as temp:
            directory = Path(temp)
            for row in self.recording["fixtures"]:
                if row["expectation"] != "inject":
                    continue
                with self.subTest(id=row["id"]):
                    self.assertEqual(structure(json.loads(row["v1_stdout"])), row["v1_shape"])
                    current = self.handle(row, directory)
                    self.assertNotIn(current, ("", "{}"))
                    self.assertEqual(structure(json.loads(current)), row["v1_shape"])

    def test_all_v1_matched_cases_stay_silent(self):
        with tempfile.TemporaryDirectory() as temp:
            directory = Path(temp)
            for row in self.recording["fixtures"]:
                if row["expectation"] != "matched_silent":
                    continue
                with self.subTest(id=row["id"]):
                    self.assertIn(row["v1_stdout"], ("", "{}"))
                    self.assertEqual(self.handle(row, directory), row["v1_stdout"])
