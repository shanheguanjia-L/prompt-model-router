"""只在明確列出的工作區或子目錄內選檔，解析符號連結後再比對。"""

from pathlib import Path
import sys

LIMIT = 4 * 1024 * 1024
ROOT = Path(sys.argv[0]).resolve().parent


def in_scope(cwd, roots):
    try:
        path = Path(cwd)
        if not path.is_absolute() or not path.is_dir():
            return False
        real = path.resolve(strict=True)
        return any(real.is_relative_to(root) for root in roots)
    except (OSError, ValueError, RuntimeError, TypeError):
        return False


def paused():
    return (ROOT / "off").exists() or (
        Path.home() / ".config/prompt-model-router/off"
    ).exists()
