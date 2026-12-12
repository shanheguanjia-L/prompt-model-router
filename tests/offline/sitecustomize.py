"""測試子行程的網路閘門與模型設定隔離。"""
import os
from pathlib import Path
import socket

ATTEMPTS = []
_ORIGINAL_SOCKET = socket.socket

def deny(*args, **kwargs):
    ATTEMPTS.append((args, kwargs))
    raise RuntimeError('測試禁止網路連線')


class OfflineSocket(_ORIGINAL_SOCKET):
    """保留標準庫可繼承的 socket 型別，建立實例時封鎖。"""

    def __new__(cls, *args, **kwargs):
        return deny(*args, **kwargs)


socket.socket = OfflineSocket
socket.create_connection = deny
os.environ.setdefault('PMR_REGISTRY', str(Path(__file__).resolve().parents[1] / 'empty_registry.json'))
