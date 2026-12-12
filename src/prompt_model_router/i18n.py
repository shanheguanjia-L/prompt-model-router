"""以資源檔提供完整介面文字。"""
import json
from functools import lru_cache
from importlib.resources import files


@lru_cache(maxsize=None)
def catalog(lang: str) -> dict:
    return json.loads(files("prompt_model_router").joinpath("i18n", lang + ".json").read_text(encoding="utf-8"))


def translate(lang: str, key: str, **values) -> str:
    return catalog(lang)[key].format(**values)
