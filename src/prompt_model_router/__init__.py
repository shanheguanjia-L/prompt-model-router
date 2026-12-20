"""離線提示詞路由 SDK。"""
__version__ = "2.1.0rc1"

__all__ = ["choose_effort", "evaluate", "resolve_model", "__version__"]


def __getattr__(name):
    # 延遲載入，讓 Hook 的錯誤邊界能接住核心或註冊表載入失敗。
    if name == "choose_effort":
        from .effort import choose_effort
        return choose_effort
    if name == "evaluate":
        from .core import evaluate
        return evaluate
    if name == "resolve_model":
        from .registry import resolve_model
        return resolve_model
    raise AttributeError(name)
