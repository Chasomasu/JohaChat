"""
OneBot 客户端 —— 模块组合入口

OneBotClient 通过组合 OneBotConnection（连接管理）与 OneBotApi（API 方法），
对外暴露统一接口。

拆分后：
  - segment.py       -> MessageSegment（消息段构建器，零依赖）
  - connection.py    -> OneBotConnection（WebSocket 连接/消息循环/事件分发）
  - api_methods.py   -> OneBotApi（所有 send/get/set API 薄封装）
  - client.py        -> OneBotClient（组合 facade，继承 OneBotApi）
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Any

from .api_methods import OneBotApi
from .connection import OneBotConnection


class OneBotClient(OneBotApi):
    """OneBot 客户端 —— 组合 OneBotConnection（连接管理）与 OneBotApi（API 封装）"""

    def __init__(
        self,
        ws_url: str | None = None,
        access_token: str | None = None,
    ) -> None:
        self._conn = OneBotConnection(ws_url, access_token)
        super().__init__(self._conn)

    @property
    def connected(self) -> bool:
        """是否已连接到服务端"""
        return self._conn.connected

    async def connect(self, max_retries: int | None = None) -> bool:
        """建立连接（支持重连）"""
        return await self._conn.connect(max_retries)

    async def disconnect(self, force: bool = False) -> None:
        """断开连接"""
        await self._conn.disconnect(force)

    async def switch_endpoint(self, ws_url: str, access_token: str = "") -> bool:
        """切换到另一个后端地址并重连（用于多实例切换）"""
        return await self._conn.switch_endpoint(ws_url, access_token)

    def set_message_callback(self, callback: Callable[[dict[str, Any]], Awaitable[None]]) -> None:
        """设置消息回调函数

        Args:
            callback: 异步回调函数，接收消息数据字典
        """
        self._conn.set_message_callback(callback)

    def add_connection_listener(self, listener) -> None:
        """添加连接事件监听器"""
        self._conn.add_connection_listener(listener)

    def remove_connection_listener(self, listener) -> None:
        """移除连接事件监听器"""
        self._conn.remove_connection_listener(listener)
