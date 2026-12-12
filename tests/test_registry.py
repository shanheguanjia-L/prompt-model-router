import contextlib
from copy import deepcopy
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
import network_guard
network_guard.install()

from prompt_model_router.registry import load_registry, resolve_model, recommendations, legacy_models, validate_registry


class RegistryTests(unittest.TestCase):
    def test_model_boundaries(self):
        cases = {
            "gemini-2.5-pro": 3, "gemini-3-pro": 3, "gemini-2.5-flash": 2,
            "gemini-2.5-flash-lite": 1, "Gemini Pro (Boost)": 4,
            "gpt-4o-mini": 1, "gpt-4o": 2, "o4-mini": 2,
            "claude-sonnet-5-5": 2, "claude-sonnet-5-5 (extended thinking)": 3,
            "claude-opus-5-5": 4, "deepseek-reasoner": 3,
            "qwen2.5-coder:32b": 2, "llama3.1:8b": 1, "deepseek-r1:70b": 3,
            "my-company-finetune-v7": None, "prompt-pro-max": None,
            "": None, None: None, "   ": None, "mini": None, "pro": None,
            "reasoner": None, "flashlight": None, "notgemini-pro": None,
            "some-opus-copy": None, "claude-wrong-sonnet": None,
            "ＧＥＭＩＮＩ－２．５－ＰＲＯ": 3, "Gemini_2_5_Flash_Lite": 1,
            "models/gemini-2.5-pro": 3, "claude:sonnet:5:5": 2,
            "local-v1:9.9b": 1, "local-v1:10b": 2, "local-v1:40b": 2,
            "local-v1:40.1b": 3, "local-v1:405b": 3, "local-v1:0b": None,
            "local-v1:32b-q4": 2, "local-v1:large": None,
            "grok-reasoning": 3, "grok-heavy": 4, "qwen-max-thinking": 4,
            "glm-thinking-max": 4, "kimi-k2-thinking": 3,
            "mistral-small": 1, "llama-405b-thinking": 4,
            "o3-pro": 4, "o3": 3, "gpt-4.1-mini": 1, "gpt-5-mini": 1,
        }
        self.assertGreaterEqual(len(cases), 40)
        for name, tier in cases.items():
            with self.subTest(name=name):
                result = resolve_model(name, load_registry())
                self.assertEqual(result["tier"], tier)
                self.assertEqual(result["status"], "unknown" if tier is None else "known")

    def test_registry_schema_and_coverage(self):
        entries = load_registry()
        self.assertEqual(validate_registry(entries), entries)
        self.assertGreaterEqual(len({entry["vendor"] for entry in entries}), 10)
        for level in range(1, 5):
            recommended = recommendations(level, entries)
            self.assertGreaterEqual(len(recommended), 6)
            self.assertEqual(set(legacy_models(level, entries)), {"claude", "gemini", "openai"})
            self.assertTrue(any(entry["local"] for entry in recommended))
        self.assertEqual({entry["vendor"] for entry in recommendations(2, entries, "anthropic,ollama")}, {"anthropic", "ollama"})

    def test_override_priority_add_change_disable_and_corruption(self):
        with tempfile.TemporaryDirectory() as temp:
            home = Path(temp)
            default = home / ".config" / "prompt-model-router" / "models.json"
            default.parent.mkdir(parents=True)
            baseline = load_registry()
            target = baseline[0]["id"]
            addition = deepcopy(baseline[0])
            addition.update(id="synthetic-v2", vendor="synthetic", family="synthetic", tier=4,
                            match={"exact": ["synthetic-v2"], "tokens": ["synthetic", "v2"]})
            default.write_text(json.dumps([{"id": target, "tier": 2}, addition]))
            env = home / "environment.json"
            env.write_text(json.dumps([{"id": target, "tier": 3}]))
            explicit = home / "explicit.json"
            explicit.write_text(json.dumps([{"id": target, "disabled": True}]))
            with patch("pathlib.Path.home", return_value=home), patch.dict(os.environ, {}, clear=True):
                self.assertEqual(resolve_model("claude-haiku")["tier"], 2)
                self.assertEqual(resolve_model("synthetic-v2")["tier"], 4)
                with patch.dict(os.environ, {"PMR_REGISTRY": str(env)}):
                    self.assertEqual(resolve_model("claude-haiku")["tier"], 3)
                    self.assertIsNone(resolve_model("claude-haiku", explicit)["tier"])
                    self.assertEqual(set(legacy_models(1, load_registry(explicit))), {"claude", "gemini", "openai"})
                    self.assertEqual(legacy_models(1, load_registry(explicit))["claude"], "")
                explicit.write_text("{broken")
                warning = io.StringIO()
                with contextlib.redirect_stderr(warning):
                    self.assertEqual(resolve_model("claude-haiku", explicit)["tier"], 1)
                self.assertEqual(len(warning.getvalue().splitlines()), 1)

    def test_local_override_can_grant_four(self):
        entry = deepcopy(load_registry()[0])
        entry.update(id="synthetic:100b", tier=4, local=True,
                     match={"exact": ["synthetic:100b"], "tokens": ["synthetic", "100b"]})
        self.assertEqual(resolve_model("synthetic:100b", [entry])["tier"], 4)
        self.assertTrue(resolve_model("llama3.1:8b")["local"])

    def test_malformed_override_structures_fall_back_with_one_warning(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "broken.json"
            target = load_registry()[0]["id"]
            cases = [{}, 1, "text", [None], [{"id": []}],
                     [{"id": target, "match": []}], [{"id": target, "thinking": []}],
                     [{"id": target, "verified_at": "2026-99-99"}],
                     [{"id": target, "tier": True}], [{"id": target, "source": 1}]]
            for value in cases:
                with self.subTest(value=value):
                    path.write_text(json.dumps(value))
                    warning = io.StringIO()
                    with contextlib.redirect_stderr(warning):
                        entries = load_registry(path)
                    self.assertEqual(len(warning.getvalue().splitlines()), 1)
                    self.assertEqual(resolve_model("claude-haiku", entries)["tier"], 1)


if __name__ == "__main__":
    unittest.main()
