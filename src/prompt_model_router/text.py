"""將指示與引用素材分離，所有語意詞彙均由資料檔載入。"""
from __future__ import annotations

import json
import re
import unicodedata
from functools import lru_cache
from importlib.resources import files


@lru_cache(maxsize=None)
def lexicon(name: str) -> dict:
    return json.loads(files("prompt_model_router").joinpath("data", "lexicon", name + ".json").read_text(encoding="utf-8"))


def normalize(text: str) -> str:
    return unicodedata.normalize("NFKC", text).lower().translate(str.maketrans(lexicon("normalization")["to_traditional"]))


@lru_cache(maxsize=None)
def pattern(key: str) -> re.Pattern:
    return re.compile(normalize(lexicon("signals")[key]), re.I)


def matches(key: str, text: str) -> bool:
    return pattern(key).search(text) is not None


def split_material(text: str) -> tuple[str, str]:
    """線性掃描 fenced code、引用及素材標頭，保留區塊前後的指示。"""
    instructions, material = [], []
    fenced = False
    tail_material = False
    for line in text.splitlines():
        if re.match(r"^\s*(```|~~~)", line):
            fenced = not fenced
            material.append(line)
            continue
        if fenced or re.match(r"^\s*(>|#|//)", line):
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
            material.append(parts[1])
            tail_material = True
            continue
        def quoted(match: re.Match) -> str:
            material.append(match.group(0))
            return " "
        line = re.sub(r'"[^"\n]*"|「[^」\n]*」|『[^』\n]*』|“[^”\n]*”', quoted, line)
        if re.match(r"^\s*(?:[A-Z_]{3,}\s*=|(?:import|from|def|class)\s)", line):
            material.append(line)
        else:
            instructions.append(line)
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
        traditional_chars = set(mapping.values())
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
