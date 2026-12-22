"""自動選檔的使用者設定。沒有設定檔時只用離線規則，不換模型。

設定檔只從使用者家目錄或 PMR_CONFIG 指定的位置讀取，不讀工作區內的檔案。
"""
from __future__ import annotations

from copy import deepcopy
from importlib import resources
import json
import os
from pathlib import Path
import sys


def path() -> Path:
    return Path(os.environ.get("PMR_CONFIG") or Path.home() / ".config/prompt-model-router/auto.json")


def defaults() -> dict:
    # 安裝版是單一壓縮檔，內附資料要用 resources 讀。
    file = resources.files("prompt_model_router").joinpath("data/auto.json")
    return json.loads(file.read_text(encoding="utf-8"))


def merge(base: dict, user: dict) -> dict:
    """models 依代理逐一覆蓋，其他欄位整個取代。型別不符的欄位忽略。"""
    result = deepcopy(base)
    for key, value in user.items():
        if key == "models" and isinstance(value, dict):
            for agent, table in value.items():
                if isinstance(table, dict):
                    result["models"][agent] = {**result["models"].get(agent, {}), **table}
        elif key not in result or isinstance(value, type(result[key])):
            result[key] = value
    return result


def _user() -> dict:
    file = path()
    try:
        user = json.loads(file.read_text(encoding="utf-8"))
        if not isinstance(user, dict):
            raise ValueError("最外層需為物件")
        return user
    except FileNotFoundError:
        return {}
    except (OSError, ValueError) as error:
        print(f"prompt-model-router：設定檔無法讀取，改用預設值。{file}: {error}", file=sys.stderr)
        return {}


def load() -> dict:
    return merge(defaults(), _user())


def load_own() -> dict:
    """給 pmr codex、pmr gemini 用。使用者沒有自己選分級器時，用聊天工具自己的小模型。"""
    user = _user()
    return merge(defaults(), {"classifier": {"type": "own"}, **user})
