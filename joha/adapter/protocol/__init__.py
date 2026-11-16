"""
Protocol Layer —— 协议层
负责事件模型、事件分发、消息段定义等协议相关逻辑
"""

from __future__ import annotations

from .emoji_map import FACE_NAMES, get_face_name
from .event_bus import EventBus
from .event_dispatcher import EventDispatcher, PriorityEventDispatcher
from .events import (
    BaseEvent,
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
from .interfaces import (
    APIResponse,
    EventHandler,
    IBotAPI,
    IClient,
    IConnectionEventListener,
    IEventDispatcher,
    MessageSegmentType,
)

__all__: list[str] = [
    # 事件类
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
    # 事件总线/分发
    "EventBus",
    "EventDispatcher",
    "PriorityEventDispatcher",
    # 接口
    "IClient",
    "IBotAPI",
    "IConnectionEventListener",
    "IEventDispatcher",
    # 类型别名
    "APIResponse",
    "EventHandler",
    "MessageSegmentType",
    # 工具
    "FACE_NAMES",
    "get_face_name",
]
