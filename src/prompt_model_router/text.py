"""將指示與引用素材分離，所有語意詞彙均由資料檔載入。"""
from __future__ import annotations

import json
import re
import unicodedata
from functools import lru_cache
from importlib.resources import files


@lru_cache(maxsize=None)
def lexicon(name: str) -> dict:
    return json.loads(files("prompt_model_router").joinpath("data").joinpath("lexicon").joinpath(name + ".json").read_text(encoding="utf-8"))


@lru_cache(maxsize=1)
def _trans_table() -> dict[int, str]:
    return str.maketrans(lexicon("normalization")["to_traditional"])


@lru_cache(maxsize=1)
def _traditional_chars() -> frozenset[str]:
    return frozenset(lexicon("normalization")["to_traditional"].values())


def normalize(text: str) -> str:
    return unicodedata.normalize("NFKC", text).lower().translate(_trans_table())


@lru_cache(maxsize=None)
def pattern(key: str) -> re.Pattern:
    return re.compile(normalize(lexicon("signals")[key]))


def matches(key: str, text: str) -> bool:
    return pattern(key).search(text) is not None


_QUOTED_SPAN = r'"[^"\n]*"|「[^」\n]*」|『[^』\n]*』|“[^”\n]*”'


def mask_quotes(text: str) -> str:
    """只供辨識獨立操作子句；風險證據仍使用未遮罩的指示。"""
    return re.sub(_QUOTED_SPAN, " ", text)


def split_material(text: str) -> tuple[str, str]:
    """只隔離有明確邊界的素材；不完整圍欄保守退回整段指示。"""
    instructions, material = [], []
    fence = None
    tail_material = False
    for line in text.splitlines():
        marker = re.match(r"^\s*(`{3,}|~{3,})(.*)$", line)
        if fence is not None:
            material.append(line)
            # 開關字元必須相同，結尾至少與開頭等長，且不可帶語言名稱。
            if marker and marker[1][0] == fence[0] and len(marker[1]) >= len(fence) and not marker[2].strip():
                fence = None
            continue
        if marker:
            fence = marker[1]
            material.append(line)
            continue
        if re.match(r"^\s*(>|//)", line):
            material.append(line)
            continue
        if tail_material:
            if matches("resume_instruction", normalize(line)):
                tail_material = False
            else:
                material.append(line)
                continue
        # 冒號只在明確標示待處理素材時才形成邊界；檔名及一般子句不切斷。
        parts = re.split(r"[：:]", line, maxsplit=1)
        if len(parts) == 2 and matches("material_header", normalize(parts[0])):
            instructions.append(parts[0])
            quoted = re.match(r"\s*(" + _QUOTED_SPAN + r")(.*)$", parts[1])
            if quoted:
                # 明確閉合引文後可接新的操作；不得把後續指示一起吞入素材。
                material.append(quoted[1])
                instructions.append(quoted[2])
                tail_material = False
            else:
                material.append(parts[1])
                tail_material = True
            continue
        # 引號也可能是指示中的強調或識別名稱；只有上面的素材標頭可切開它。
        if re.match(r"^\s*(?:[A-Z_]{3,}\s*=|(?:import|from|def|class)\s)", line):
            material.append(line)
        else:
            instructions.append(line)
    if fence is not None:
        return text, ""
    return "\n".join(instructions).strip(), "\n".join(material)


def detect_language(text: str) -> str:
    if re.search(r"[\u3040-\u30ff]", text):
        return "ja"
    han = len(re.findall(r"[\u3400-\u9fff]", text))
    latin = len(re.findall(r"[a-zA-Z]", text))
    if han:
        mapping = lexicon("normalization")["to_traditional"]
        if latin > han * 3 and matches("english_instruction", normalize(text)):
            return "en"
        simple = sum(c in mapping for c in text)
        traditional_chars = _traditional_chars()
        traditional = sum(c in traditional_chars for c in text)
        if simple > traditional:
            return "zh-CN"
        if traditional or han >= 2:
            return "zh-TW"
    return "en" if latin >= 4 else "und"


def estimate_tokens(text: str) -> dict[str, int]:
    east = len(re.findall(r"[\u3040-\u30ff\u3400-\u9fff]", text))
    words = len(re.findall(r"[A-Za-z0-9_]+", text))
    return {"estimated_tokens": max(1, round(east * .85 + words * 1.3)), "code_blocks": text.count("```") // 2,
            "cjk_chars": east, "latin_words": words}
