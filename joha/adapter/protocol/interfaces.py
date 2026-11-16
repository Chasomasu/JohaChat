"""
核心接口定义
提供抽象接口与 Protocol，降低模块间耦合度，所有接口均为强类型声明
"""

from __future__ import annotations

import logging
from abc import ABC, abstractmethod
from collections.abc import Awaitable, Callable
from typing import (
    Any,
    Protocol,
    TypeAlias,
    runtime_checkable,
)

# 消息段类型
MessageSegmentType = dict[str, Any]

logger = logging.getLogger(__name__)

# ---- 基础类型别名 ----
APIResponse: TypeAlias = dict[str, Any]
EventHandler: TypeAlias = Callable[[dict[str, Any]], Awaitable[None]]


# ==================== 客户端接口 ====================

@runtime_checkable
class IClient(Protocol):
    """客户端 Protocol —— 定义所有客户端必须实现的方法签名"""

    # ---- 连接状态 ----
    @property
    def connected(self) -> bool:
        """是否已连接到服务端"""
        ...

    async def connect(self, max_retries: int | None = None) -> bool:
        """建立连接（支持重试）

        Args:
            max_retries: 最大重试次数，None 使用默认值

        Returns:
            bool —— 是否连接成功
        """
        ...

    async def disconnect(self, force: bool = False) -> None:
        """断开连接

        Args:
            force: 是否强制断开
        """
        ...

    # ---- API 调用 ----
    async def call_api(
        self,
        action: str,
        params: dict[str, Any] | None = None,
        max_retries: int = 3,
        retry_delay: float = 1.0,
    ) -> APIResponse:
        """调用底层 API（带重试）

        Args:
            action: API 动作名称
            params: 参数
            max_retries: 最大重试次数
            retry_delay: 重试间隔（秒）

        Returns:
            APIResponse —— API 返回的 data 字段

        Raises:
            ConnectionError: 未连接到服务端
            TimeoutError: 调用超时
        """
        ...

    # ---- 消息发送 ----
    async def send_private_message(
        self,
        user_id: int,
        message: str = "",
        image_path: str | None = None,
        reply_message_id: int | None = None,
    ) -> APIResponse:
        """发送私聊消息

        Args:
            user_id: 用户 ID
            message: 文字内容
            image_path: 图片路径（可选）
            reply_message_id: 回复的消息 ID（可选）

        Returns:
            APIResponse
        """
        ...

    async def send_group_message(
        self,
        group_id: int,
        message: str = "",
        image_path: str | None = None,
        at_user_id: int | None = None,
        reply_message_id: int | None = None,
    ) -> APIResponse:
        """发送群聊消息

        Args:
            group_id: 群 ID
            message: 文字内容
            image_path: 图片路径（可选）
            at_user_id: @ 的用户 ID（可选）
            reply_message_id: 回复的消息 ID（可选）

        Returns:
            APIResponse
        """
        ...

    # ---- 事件注册 ----
    def on_message(self, message_type: str) -> Callable[[EventHandler], EventHandler]:
        """装饰器 —— 注册消息处理器

        Args:
            message_type: 消息类型（'group' / 'private' / 'notice' / 'request'）

        Returns:
            装饰器函数，接收 EventHandler 并返回 EventHandler
        """
        ...


# ==================== 事件分发器接口 ====================

class IEventDispatcher(ABC):
    """事件分发器抽象基类 —— 负责事件的注册、管理与分发"""

    def __init__(self) -> None:
        self._handlers: dict[str, list[dict[str, Any]]] = {
            "group": [],
            "private": [],
            "notice": [],
            "request": [],
        }
        self._event_types: dict[str, Any] = {}

    @abstractmethod
    def register_handler(
        self,
        event_type: str,
        handler: Callable[..., Any],
        priority: int = 0,
        name: str | None = None,
    ) -> None:
        """注册事件处理器

        Args:
            event_type: 事件类型
            handler: 处理器函数（同步 / 异步均可）
            priority: 优先级，越大越高
            name: 处理器名称（调试用）
        """
        ...

    @abstractmethod
    def unregister_handler(self, event_type: str, handler: Callable[..., Any]) -> bool:
        """注销事件处理器

        Args:
            event_type: 事件类型
            handler: 处理器函数

        Returns:
            是否成功注销
        """
        ...

    @abstractmethod
    async def dispatch(self, event_type: str, data: dict[str, Any]) -> None:
        """分发事件

        Args:
            event_type: 事件类型
            data: 事件数据

        Raises:
            ValueError: 未知事件类型
        """
        ...

    @abstractmethod
    def get_handler_count(self, event_type: str | None = None) -> int:
        """获取已注册处理器数量

        Args:
            event_type: 事件类型，None 表示全部

        Returns:
            处理器数量
        """
        ...


# ==================== 连接事件监听器接口 ====================

class IConnectionEventListener(ABC):
    """连接事件监听器接口 —— 观察 WebSocket 连接状态变化"""

    @abstractmethod
    async def on_connected(self) -> None:
        """连接建立回调"""
        ...

    @abstractmethod
    async def on_disconnected(self) -> None:
        """连接断开回调"""
        ...

    @abstractmethod
    async def on_reconnecting(self, attempt: int) -> None:
        """开始重连回调

        Args:
            attempt: 当前重连尝试次数
        """
        ...

    @abstractmethod
    async def on_reconnect_success(self) -> None:
        """重连成功回调"""
        ...

    @abstractmethod
    async def on_reconnect_failed(self, error: Exception) -> None:
        """重连失败回调（已达最大次数）

        Args:
            error: 失败原因
        """
        ...


# ==================== API 接口 ====================

class IBotAPI(Protocol):
    """BotAPI Protocol —— 插件只依赖此接口，不依赖具体 BotAPI 类"""

    async def call(self, action: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        ...

    async def send_group_message(
        self,
        group_id: int,
        message: str = "",
        image_path: str | None = None,
        at_user_id: int | None = None,
        reply_message_id: int | None = None,
    ) -> dict[str, Any]:
        ...

    async def send_private_message(
        self,
        user_id: int,
        message: str = "",
        image_path: str | None = None,
        reply_message_id: int | None = None,
    ) -> dict[str, Any]:
        ...

    async def send_group_message_segments(
        self,
        group_id: int,
        segments: list[MessageSegmentType],
        reply_message_id: int | None = None,
    ) -> dict[str, Any]:
        ...

    async def send_private_message_segments(
        self,
        user_id: int,
        segments: list[MessageSegmentType],
        reply_message_id: int | None = None,
    ) -> dict[str, Any]:
        ...

    async def delete_message(self, message_id: int) -> dict[str, Any]:
        ...

    async def get_message(self, message_id: int) -> dict[str, Any]:
        ...

    async def group_poke(self, group_id: int, user_id: int) -> dict[str, Any]:
        ...

    async def friend_poke(self, user_id: int) -> dict[str, Any]:
        ...

    async def get_group_list(self) -> dict[str, Any]:
        ...

    async def get_group_member_list(self, group_id: int) -> dict[str, Any]:
        ...

    async def get_group_member_info(self, group_id: int, user_id: int) -> dict[str, Any]:
        ...

    async def set_group_ban(self, group_id: int, user_id: int, duration: int = 1800) -> dict[str, Any]:
        ...

    async def set_group_kick(self, group_id: int, user_id: int, reject_add_request: bool = False) -> dict[str, Any]:
        ...

    async def set_group_card(self, group_id: int, user_id: int, card: str = "") -> dict[str, Any]:
        ...

    async def get_friend_list(self) -> dict[str, Any]:
        ...

    async def get_login_info(self) -> dict[str, Any]:
        ...

    async def get_stranger_info(self, user_id: int) -> dict[str, Any]:
        ...

    async def set_friend_add_request(self, flag: str, approve: bool = True, remark: str = "") -> dict[str, Any]:
        ...

    async def set_group_add_request(self, flag: str, sub_type: str, approve: bool = True, reason: str = "") -> dict[str, Any]:
        ...

    async def send_like(self, user_id: int, times: int = 1) -> dict[str, Any]:
        ...

    async def get_version_info(self) -> dict[str, Any]:
        ...
