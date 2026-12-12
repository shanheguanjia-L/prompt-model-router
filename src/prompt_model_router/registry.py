"""以資料宣告模型能力與名稱邊界；此模組不呼叫任何服務。"""

from __future__ import annotations

from copy import deepcopy
from datetime import date
from functools import lru_cache
from importlib import resources
import json
import os
from pathlib import Path
import re
import sys
import unicodedata


def normalize_name(value):
    return unicodedata.normalize("NFKC", value or "").strip().lower()


def tokenize(value):
    return tuple(part for part in re.split(r"[-_:/\.\s()]+", normalize_name(value)) if part)


@lru_cache(maxsize=1)
def _builtin_document():
    return json.loads(resources.files("prompt_model_router").joinpath("data/models.json").read_text(encoding="utf-8"))


def _entries(document):
    if isinstance(document, dict):
        if "models" not in document:
            raise ValueError("registry_missing_models")
        return document["models"]
    return document


def validate_registry(entries):
    """檢查必要欄位與 token 規則衝突，避免覆寫檔造成不確定結果。"""
    if not isinstance(entries, list):
        raise ValueError("registry_not_array")
    ids, rules = set(), {}
    required = {"id", "vendor", "family", "tier", "match", "thinking", "local", "verified_at", "source"}
    for entry in entries:
        if not isinstance(entry, dict) or not required.issubset(entry):
            raise ValueError("registry_missing_field")
        if not isinstance(entry["id"], str) or not entry["id"] or entry["id"] in ids:
            raise ValueError("registry_duplicate_id")
        ids.add(entry["id"])
        if not all(isinstance(entry[key], str) and entry[key] for key in ("vendor", "family", "verified_at", "source")):
            raise ValueError("registry_invalid_text")
        if entry["source"] != "local" and not entry["source"].startswith("https://"):
            raise ValueError("registry_invalid_source")
        if type(entry["tier"]) is not int or entry["tier"] not in range(1, 5):
            raise ValueError("registry_invalid_tier")
        if type(entry["local"]) is not bool:
            raise ValueError("registry_invalid_local")
        if not isinstance(entry["match"], dict) or not isinstance(entry["thinking"], dict):
            raise ValueError("registry_invalid_mapping")
        for key in ("exact", "tokens"):
            values = entry["match"].get(key)
            if not isinstance(values, list) or not all(isinstance(item, str) for item in values):
                raise ValueError("registry_invalid_match")
        modes = entry["thinking"].get("modes")
        if not isinstance(modes, list) or not all(isinstance(mode, str) for mode in modes):
            raise ValueError("registry_invalid_thinking")
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", entry["verified_at"]):
            raise ValueError("registry_invalid_date")
        date.fromisoformat(entry["verified_at"])
        rule = tuple(normalize_name(item) for item in entry["match"]["tokens"])
        if rule and rule in rules and rules[rule] != entry["tier"]:
            raise ValueError("registry_conflicting_tokens")
        if rule:
            rules[rule] = entry["tier"]
    return entries


def load_registry(path=None):
    """指定路徑、環境變數、使用者設定依序擇一，再依 id 合併內建表。"""
    builtin = deepcopy(_builtin_document()["models"])
    selected = path or os.environ.get("PMR_REGISTRY")
    if selected is None:
        user_path = Path.home() / ".config" / "prompt-model-router" / "models.json"
        selected = user_path if user_path.is_file() else None
    if selected is None:
        return builtin
    try:
        overrides = _entries(json.loads(Path(selected).read_text(encoding="utf-8")))
        if not isinstance(overrides, list):
            raise ValueError("registry_not_array")
        merged = {entry["id"]: entry for entry in builtin}
        for change in overrides:
            if not isinstance(change, dict) or not isinstance(change.get("id"), str):
                raise ValueError("registry_missing_id")
            key = change["id"]
            if change.get("disabled") is True:
                merged.pop(key, None)
            else:
                merged[key] = {**merged.get(key, {}), **change}
        return validate_registry(list(merged.values()))
    except (OSError, ValueError, TypeError, KeyError):
        from .i18n import translate
        print("PMR: " + translate("en", "warning_registry"), file=sys.stderr)
        return builtin


def _coerce_registry(registry):
    if registry is None or isinstance(registry, (str, os.PathLike)):
        return load_registry(registry)
    return _entries(registry)


def _ordered_tokens(rule, tokens):
    if not rule:
        return False
    # 版本數字可插在家族與模式之間，其餘內容必須保持相鄰。
    cursor = 0
    for token in tokens:
        if token == rule[cursor]:
            cursor += 1
            if cursor == len(rule):
                return True
        elif re.fullmatch(r"v?\d+", token) and cursor:
            continue
        else:
            cursor = 1 if token == rule[0] else 0
    return False


def resolve_model(name, registry=None):
    normalized = normalize_name(name) if isinstance(name, str) else ""
    unknown = {"tier": None, "status": "unknown", "local": False, "model_id": None,
               "vendor": None, "matched_tokens": [], "rule": None}
    if not normalized:
        return unknown
    tokens = tokenize(normalized)
    size_match = re.fullmatch(r"[^\s:]+:([0-9]+(?:\.[0-9]+)?)b(?:-[a-z0-9_-]+)?", normalized)
    matches = []
    for entry in _coerce_registry(registry):
        if size_match and not entry["local"]:
            continue
        rule = tuple(normalize_name(item) for item in entry["match"]["tokens"])
        exact = normalized in {normalize_name(item) for item in entry["match"]["exact"]}
        if exact or (rule and _ordered_tokens(rule, tokens)):
            matches.append((len(rule), int(exact), entry, rule))
    if matches:
        _, exact, entry, rule = max(matches, key=lambda match: (match[0], match[1]))
        return {"tier": entry["tier"], "status": "known", "local": entry["local"],
                "model_id": entry["id"], "vendor": entry["vendor"],
                "matched_tokens": list(rule), "rule": "exact" if exact else "tokens"}
    if size_match:
        size = float(size_match.group(1))
        if size <= 0:
            return unknown
        return {"tier": 1 if size < 10 else 2 if size <= 40 else 3,
                "status": "known", "local": True, "model_id": normalized,
                "vendor": _builtin_document()["local_vendor"], "matched_tokens": [size_match.group(1) + "b"],
                "rule": "parameter_size"}
    return unknown


def recommendations(level, registry=None, vendors=None):
    if isinstance(level, str):
        level = int(level.removeprefix("L"))
    if isinstance(vendors, str):
        vendors = vendors.split(",")
    selected = {vendor.strip().lower() for vendor in vendors} if vendors else None
    output, seen = [], set()
    for entry in _coerce_registry(registry):
        vendor = entry["vendor"]
        if entry["tier"] != level or vendor in seen or (selected is not None and vendor not in selected):
            continue
        seen.add(vendor)
        output.append({"vendor": vendor, "model_id": entry["id"], "tier": level,
                       "thinking": entry["thinking"]["modes"], "local": entry["local"]})
    return output


def legacy_models(level, registry=None):
    if isinstance(level, str):
        level = int(level.removeprefix("L"))
    output = {key: "" for key in _builtin_document()["legacy_keys"]}
    for entry in _coerce_registry(registry):
        if entry["tier"] == level and entry.get("legacy_key"):
            key = entry["legacy_key"]
            if not output.get(key):
                output[key] = entry.get("display_name", entry["id"])
    return output


def subagent_tier(level):
    return _builtin_document()["subagent_tiers"][str(level).removeprefix("L")]
