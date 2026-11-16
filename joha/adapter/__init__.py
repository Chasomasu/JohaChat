"""
OneBot Adapter —— 主入口模块
仅暴露适配层：连接、事件、API、配置管理（支持 NapCat / SnowLuma 等后端）
"""

from __future__ import annotations

from joha import __version__ as _JOHA_VERSION
from joha.utils.terminal import Color, Icon, terminal, tprint

from .adapter_config import Config, config_manager, setup_logging
from .backends import BACKENDS, DEFAULT_BACKEND, BackendSpec, get_backend
from .onebot_adapter import OneBotAdapter, ensure_backend_ready
from .protocol import (
    BaseEvent,
    EventBus,
    FriendRecallNotice,
    FriendRequestEvent,
    GroupBanNotice,
    GroupDecreaseNotice,
    GroupIncreaseNotice,
    GroupMessageEvent,
    GroupRecallNotice,
    GroupRequestEvent,
    Message,
    NoticeEvent,
    PokeNotice,
    PrivateMessageEvent,
    RequestEvent,
)
from .transport import BotAPI, OneBotClient

__version__: str = _JOHA_VERSION  # 与主版本 joha.__version__ 保持一致，避免版本漂移

__all__: list[str] = [
    "OneBotClient",
    "BotAPI",
    "EventBus",
    "BaseEvent",
    "Message",
    "GroupMessageEvent",
    "PrivateMessageEvent",
    "NoticeEvent",
    "GroupIncreaseNotice",
    "GroupDecreaseNotice",
    "GroupBanNotice",
    "GroupRecallNotice",
    "FriendRecallNotice",
    "PokeNotice",
    "RequestEvent",
    "FriendRequestEvent",
    "GroupRequestEvent",
    "Config",
    "config_manager",
    "setup_logging",
    "BackendSpec",
    "BACKENDS",
    "DEFAULT_BACKEND",
    "get_backend",
    "OneBotAdapter",
    "terminal",
    "tprint",
    "Color",
    "Icon",
    "ensure_backend_ready",
    "__version__",
]
