"""測試設定必須與執行者 HOME 分離，覆寫測試仍能自行控制環境。"""

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import network_guard

network_guard.install()
ROOT = Path(__file__).resolve().parents[1]
EMPTY_REGISTRY = ROOT / "tests" / "empty_registry.json"


class EnvironmentIsolationTests(unittest.TestCase):
    def test_standalone_registry_suite_ignores_hostile_home_override(self):
        with tempfile.TemporaryDirectory() as temporary:
            home = Path(temporary)
            override = home / ".config" / "prompt-model-router" / "models.json"
            override.parent.mkdir(parents=True)
            override.write_text(json.dumps([{"id": "claude-haiku", "tier": 4}]), encoding="utf-8")
            env = dict(os.environ, HOME=str(home), PYTHONPATH="")
            env.pop("PMR_REGISTRY", None)
            result = subprocess.run(
                [sys.executable, "-m", "unittest", "discover", "-s", "tests", "-p", "test_registry.py", "-v"],
                cwd=ROOT, env=env, capture_output=True, text=True, timeout=30,
            )
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertIn("test_model_boundaries", result.stderr)
            self.assertIn("test_override_priority_add_change_disable_and_corruption", result.stderr)

    def test_subprocess_sitecustomize_sets_the_same_registry_default(self):
        env = dict(os.environ, PYTHONPATH=str(ROOT / "tests" / "offline"))
        env.pop("PMR_REGISTRY", None)
        result = subprocess.run(
            [sys.executable, "-c", "import os; print(os.environ['PMR_REGISTRY'])"],
            cwd=ROOT, env=env, capture_output=True, text=True, timeout=10,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(Path(result.stdout.strip()), EMPTY_REGISTRY)

    def test_install_preserves_an_explicit_registry(self):
        with patch.dict(os.environ, {"PMR_REGISTRY": "/explicit/test-registry.json"}):
            network_guard.install()
            self.assertEqual(os.environ["PMR_REGISTRY"], "/explicit/test-registry.json")


if __name__ == "__main__":
    unittest.main()
