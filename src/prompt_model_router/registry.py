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


def _token_rules(entry):
    """版本與模式的位置差異必須由註冊表逐條宣告，不跳過任何 token。"""
    match = entry["match"]
    return [tuple(normalize_name(item) for item in rule)
            for rule in [match["tokens"], *match.get("token_alternatives", [])]]


def validate_registry(entries):
    """檢查必要欄位與 token 規則衝突，避免覆寫檔造成不確定結果。"""
    if not isinstance(entries, list):
        raise ValueError("registry_not_array")
    ids, rules, aliases = set(), {}, {}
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
        alternatives = entry["match"].get("token_alternatives", [])
        if not isinstance(alternatives, list) or not all(
                isinstance(rule, list) and rule and all(isinstance(item, str) and item.strip() for item in rule)
                for rule in alternatives):
            raise ValueError("registry_invalid_match")
        modes = entry["thinking"].get("modes")
        if not isinstance(modes, list) or not all(isinstance(mode, str) for mode in modes):
            raise ValueError("registry_invalid_thinking")
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", entry["verified_at"]):
            raise ValueError("registry_invalid_date")
        date.fromisoformat(entry["verified_at"])
        for rule in _token_rules(entry):
            if rule and rule in rules and rules[rule] != entry["tier"]:
                raise ValueError("registry_conflicting_tokens")
            if rule:
                rules[rule] = entry["tier"]
        for alias in entry["match"]["exact"]:
            normalized = normalize_name(alias)
            if normalized in aliases and aliases[normalized] != entry["tier"]:
                raise ValueError("registry_conflicting_exact")
            aliases[normalized] = entry["tier"]
    return entries


@lru_cache(maxsize=8)
def _load_merged_readonly(selected_str: str | None, mtime_ns: int, size: int):
    builtin = _builtin_document()["models"]
    if selected_str is None:
        return builtin
    overrides = _entries(json.loads(Path(selected_str).read_text(encoding="utf-8")))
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


def _load_registry_fast(path=None):
    """唯讀快取版：依檔案路徑與 mtime/size 快取，避免高頻 evaluate 重複 deepcopy 與驗證。"""
    selected = path or os.environ.get("PMR_REGISTRY")
    if selected is None:
        user_path = Path.home() / ".config" / "prompt-model-router" / "models.json"
        selected = user_path if user_path.is_file() else None
    if selected is None:
        return _load_merged_readonly(None, 0, 0)
    try:
        p = Path(selected)
        st = p.stat()
        return _load_merged_readonly(str(p.resolve()), st.st_mtime_ns, st.st_size)
    except (OSError, ValueError, TypeError, KeyError):
        from .i18n import translate
        print("PMR: " + translate("en", "warning_registry"), file=sys.stderr)
        return _builtin_document()["models"]


def load_registry(path=None):
    """指定路徑、環境變數、使用者設定依序擇一，再依 id 合併內建表。"""
    return deepcopy(_load_registry_fast(path))


def _coerce_registry(registry):
    if registry is None or isinstance(registry, (str, os.PathLike)):
        return load_registry(registry)
    return _entries(registry)


def _ordered_tokens(rule, tokens):
    # 完整相鄰比對包含版本數字；每個起點都檢查，重複前綴也不漏比。
    # 舊版本不可略過數字，套用未明確登錄的新版家族能力政策。
    return bool(rule) and any(tokens[start:start + len(rule)] == rule
                              for start in range(len(tokens) - len(rule) + 1))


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
        exact = normalized in {normalize_name(item) for item in entry["match"]["exact"]}
        if exact:
            # exact 的證據是完整名稱本身，不借用未命中的替代版本規則。
            matches.append((len(tokens), 1, entry, tokens))
            continue
        for rule in _token_rules(entry):
            if _ordered_tokens(rule, tokens):
                matches.append((len(rule), 0, entry, rule))
    if matches:
        # 完全一致優先，其次比規則 token 數。同等優先級卻宣告不同 tier
        # 時保守回 unknown，不能靠 JSON 排列順序擅自挑能力等級。
        priority = max((match[1], match[0]) for match in matches)
        finalists = [match for match in matches if (match[1], match[0]) == priority]
        if len({match[2]["tier"] for match in finalists}) != 1:
            return unknown
        # 相同 tier 以 id 決勝，使結果不受註冊表順序影響。
        _, exact, entry, rule = min(finalists, key=lambda match: (normalize_name(match[2]["id"]), match[3]))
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
        vendor_key = normalize_name(vendor)
        if entry["tier"] != level or vendor_key in seen or (selected is not None and vendor_key not in selected):
            continue
        seen.add(vendor_key)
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
