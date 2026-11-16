"""
Transport Layer —— 传输层
负责底层连接管理、消息收发、API 调用
"""

from __future__ import annotations

from .api import BotAPI
from .api_methods import OneBotApi
from .client import OneBotClient
from .connection import OneBotConnection
from .segment import MessageSegment

__all__: list[str] = [
    "OneBotConnection",
    "OneBotClient",
    "MessageSegment",
    "OneBotApi",
    "BotAPI",
]
