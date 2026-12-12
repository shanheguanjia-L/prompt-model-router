"""模型名稱稽核回歸：版本、完全一致與歧義不能依資料順序猜測。"""

from copy import deepcopy
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import network_guard
network_guard.install()

from prompt_model_router.registry import (
    _builtin_document, _ordered_tokens, recommendations, resolve_model,
    validate_registry,
)


class RegistryAuditTests(unittest.TestCase):
    def setUp(self):
        # 直接使用內建資料，避免讀到開發者自己的模型覆寫檔。
        self.registry = deepcopy(_builtin_document()["models"])

    def entry(self, identifier, tier, tokens, exact=()):
        entry = deepcopy(self.registry[0])
        entry.update(id=identifier, tier=tier,
                     match={"tokens": list(tokens), "exact": list(exact)})
        return entry

    def test_exact_beats_a_longer_partial_rule(self):
        exact = self.entry("verified", 2, ["claude", "opus"], ["claude-opus-4-5"])
        partial = self.entry("generic", 4, ["claude", "opus", "4"])
        for entries in ([exact, partial], [partial, exact]):
            result = resolve_model("claude-opus-4-5", entries)
            self.assertEqual((result["tier"], result["model_id"], result["rule"]),
                             (2, "verified", "exact"))

    def test_versions_cannot_be_skipped(self):
        cases = {
            # 未登錄的舊版本沒有可查證的 tier，不能繼承新版家族政策。
            "claude-3-opus": None,
            "claude-3-5-sonnet": None,
            "gpt-4o-mini": 1,
            "gpt-5-mini": 1,
            "gemini-2.5-pro": 3,
            "gemini-3-pro": 3,
            "gemini-900-pro": None,
        }
        for name, tier in cases.items():
            with self.subTest(name=name):
                self.assertEqual(resolve_model(name, self.registry)["tier"], tier)
        self.assertFalse(_ordered_tokens(("gpt", "mini"), ("gpt", "5", "mini")))

    def test_explicit_old_version_declarations_are_respected(self):
        old = self.entry("verified-old", 2, ["claude", "3", "opus"])
        entries = [*self.registry, old]
        self.assertEqual(resolve_model("claude-3-opus", entries)["model_id"], "verified-old")
        self.assertIsNone(resolve_model("claude-3-5-opus", entries)["tier"])

    def test_declared_sonnet_versions_preserve_extended_thinking_tier(self):
        for version in ("4-5", "4-6", "5-5"):
            name = "claude-sonnet-" + version
            with self.subTest(version=version):
                self.assertEqual(resolve_model(name, self.registry)["tier"], 2)
                result = resolve_model(name + " (extended thinking)", self.registry)
                self.assertEqual((result["tier"], result["model_id"]), (3, "claude-sonnet-thinking"))
                self.assertEqual(result["matched_tokens"][-2:], ["extended", "thinking"])

    def test_repeated_prefix_checks_every_possible_start(self):
        self.assertTrue(_ordered_tokens(("a", "a", "b"), ("a", "a", "a", "b")))
        self.assertFalse(_ordered_tokens(("a", "a", "b"), ("a", "a", "9", "b")))

    def test_equal_length_different_tiers_are_unknown_in_both_orders(self):
        left = self.entry("left", 2, ["alpha", "beta"])
        right = self.entry("right", 4, ["beta", "gamma"])
        for entries in ([left, right], [right, left]):
            self.assertEqual(resolve_model("alpha-beta-gamma", entries)["status"], "unknown")

    def test_equal_tier_tie_is_stable_in_both_orders(self):
        left = self.entry("a-policy", 2, ["alpha", "beta"])
        right = self.entry("z-policy", 2, ["beta", "gamma"])
        for entries in ([left, right], [right, left]):
            self.assertEqual(resolve_model("alpha-beta-gamma", entries)["model_id"], "a-policy")

    def test_conflicting_alternative_or_exact_rules_are_rejected(self):
        first = self.entry("one", 1, ["one"], ["shared"])
        second = self.entry("two", 2, ["two"], ["SHARED"])
        with self.assertRaisesRegex(ValueError, "registry_conflicting_exact"):
            validate_registry([first, second])
        second["match"]["exact"] = ["two"]
        second["match"]["token_alternatives"] = [["one"]]
        with self.assertRaisesRegex(ValueError, "registry_conflicting_tokens"):
            validate_registry([first, second])
        second["match"]["token_alternatives"] = ["invalid"]
        with self.assertRaisesRegex(ValueError, "registry_invalid_match"):
            validate_registry([first, second])

    def test_vendor_filter_and_deduplication_ignore_case(self):
        first = self.entry("first", 2, ["first"])
        second = self.entry("second", 2, ["second"])
        first["vendor"], second["vendor"] = "AnThRoPiC", "anthropic"
        result = recommendations(2, [first, second], " ANTHROPIC ")
        self.assertEqual([item["model_id"] for item in result], ["first"])


if __name__ == "__main__":
    unittest.main()
