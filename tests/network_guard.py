"""測試及其 Python 子行程一律禁止建立網路連線。"""
import os
from pathlib import Path
import socket

ATTEMPTS = []
_ORIGINAL_SOCKET = socket.socket

def deny_network(*args, **kwargs):
    ATTEMPTS.append((args, kwargs))
    raise RuntimeError('測試禁止網路連線')


class OfflineSocket(_ORIGINAL_SOCKET):
    """保留型別與繼承契約，同時拒絕建立任何 socket。"""

    def __new__(cls, *args, **kwargs):
        return deny_network(*args, **kwargs)


def install():
    # 一般測試只讀內建註冊表；覆寫行為測試仍可用 patch.dict(clear=True)
    # 或明確的 PMR_REGISTRY，自行建立需要驗證的設定環境。
    os.environ.setdefault('PMR_REGISTRY', str(Path(__file__).resolve().parent / 'empty_registry.json'))
    socket.socket = OfflineSocket
    socket.create_connection = deny_network
    folder = str(Path(__file__).resolve().parent/'offline')
    existing = os.environ.get('PYTHONPATH','')
    if folder not in existing.split(os.pathsep):
        os.environ['PYTHONPATH'] = folder+os.pathsep+existing
