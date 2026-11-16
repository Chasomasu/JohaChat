"""
OneBot 连接管理 —— WebSocket 连接、消息收发循环、重连机制

职责：
- WebSocket 连接/断开/重连
- 消息接收与处理队列
- echo 回调映射（供 OneBotApi 共享）
- 消息回调（供上层适配器使用）
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import time
from collections.abc import Awaitable, Callable
from typing import Any, Final

import websockets
from websockets.exceptions import ConnectionClosed

from joha.adapter.adapter_config import Config
from joha.utils.terminal import terminal

from ..protocol.interfaces import IConnectionEventListener

logger = logging.getLogger(__name__)

MessageCallback = Callable[[dict[str, Any]], Awaitable[None]]


class OneBotConnection:
    """OneBot 连接管理 —— WebSocket 连接、消息循环、事件分发"""

    MAX_RECONNECT_ATTEMPTS: Final[int] = 5
    RECONNECT_DELAY: Final[float] = 3.0
    PING_INTERVAL: Final[float] = 25.0
    PING_TIMEOUT: Final[float] = 10.0
    CLOSE_TIMEOUT: Final[float] = 5.0

    def __init__(
        self,
        ws_url: str | None = None,
        access_token: str | None = None,
    ) -> None:
        self.ws_url: str = ws_url or Config.NAPCAT_WS_URL
        self.access_token: str = access_token or Config.NAPCAT_ACCESS_TOKEN
        self.ws: websockets.asyncio.client.ClientConnection | None = None
        self._connected: bool = False
        self.echo_map: dict[str, asyncio.Future[Any]] = {}

        # 消息处理队列
        self.msg_queue: asyncio.Queue[str] | None = None
        self._processing_task: asyncio.Task[None] | None = None
        self._listen_task: asyncio.Task[None] | None = None

        # 性能监控
        self._perf_stats: dict[str, int | float] = {
            "total_messages": 0,
            "total_processing_time": 0.0,
            "avg_latency": 0.0,
        }

        # 重连控制
        self._reconnect_attempts: int = 0
        self._reconnect_event: asyncio.Event = asyncio.Event()
        self._reconnect_event.set()

        # 连接事件监听器
        self._connection_listeners: list[IConnectionEventListener] = []

        # 消息回调
        self._message_callback: Callable[[dict[str, Any]], Awaitable[None]] | None = None

    @property
    def connected(self) -> bool:
        """是否已连接"""
        return self._connected

    async def connect(self, max_retries: int | None = None) -> bool:
        """建立连接（支持重连）

        Args:
            max_retries: 最大重试次数，None 使用默认配置

        Returns:
            是否连接成功
        """
        # 重连前取消旧任务，避免重复消费者
        if self._processing_task and not self._processing_task.done():
            self._processing_task.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await self._processing_task
            self._processing_task = None
        if self._listen_task and not self._listen_task.done():
            self._listen_task.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await self._listen_task
            self._listen_task = None
        if self.ws:
            with contextlib.suppress(Exception):
                await self.ws.close()
            self.ws = None

        retries = 0
        max_retries = self.MAX_RECONNECT_ATTEMPTS if max_retries is None else max_retries

        while retries < max_retries:
            try:
                if retries > 0:
                    self._reconnect_attempts = retries
                    terminal.reconnecting(retries, max_retries)
                    for listener in self._connection_listeners:
                        try:
                            await listener.on_reconnecting(retries)
                        except Exception as e:
                            logger.error(f"重连监听器执行失败: {e}")

                headers = {}
                if self.access_token:
                    headers["Authorization"] = f"Bearer {self.access_token}"
                    headers["access_token"] = self.access_token

                connect_kwargs = {
                    "ping_interval": self.PING_INTERVAL,
                    "ping_timeout": self.PING_TIMEOUT,
                    "close_timeout": self.CLOSE_TIMEOUT,
                    "additional_headers": headers if headers else {},
                    "open_timeout": 15.0,  # 连接超时，防止网络异常时无限挂起
                    "proxy": None,  # 后端在本机，禁用 websockets>=15 的系统代理自动探测
                }

                self.ws = await websockets.connect(self.ws_url, **connect_kwargs)

                # 初始化消息队列
                self.msg_queue = asyncio.Queue(maxsize=1000)

                self._connected = True

                # 启动接收任务
                self._listen_task = asyncio.create_task(self._listen_messages())
                # 启动处理任务
                self._processing_task = asyncio.create_task(self._process_messages())

                was_reconnect = self._reconnect_attempts > 0
                self._reconnect_attempts = 0

                terminal.connected(self.ws_url)

                # 通知连接成功
                for listener in self._connection_listeners:
                    try:
                        if was_reconnect and hasattr(listener, 'on_reconnect_success'):
                            await listener.on_reconnect_success()
                        else:
                            await listener.on_connected()
                    except Exception as e:
                        terminal.error(f"连接监听器执行失败: {e}")

                return True

            except Exception as e:
                retries += 1
                terminal.error(f"连接失败 ({retries}/{max_retries}): {e}")

                if retries < max_retries:
                    wait_time = self.RECONNECT_DELAY * retries
                    terminal.info(f"{wait_time}秒后重试...")
                    await asyncio.sleep(wait_time)

        terminal.reconnect_failed(max_retries)

        for listener in self._connection_listeners:
            try:
                await listener.on_reconnect_failed(
                    Exception(f"连接失败，已达到最大重试次数 ({max_retries})")
                )
            except Exception as e:
                logger.error(f"重连失败监听器执行失败: {e}")

        return False

    async def disconnect(self, force: bool = False) -> None:
        """断开连接

        Args:
            force: 是否强制断开
        """
        if not self._connected and not force:
            return

        self._connected = False
        self._fail_pending_requests(ConnectionError("WebSocket disconnected"))

        # 关闭消息队列处理
        if self._processing_task:
            self._processing_task.cancel()
            try:
                await self._processing_task
            except asyncio.CancelledError:
                pass
            except Exception as e:
                logger.error(f"关闭处理任务时出错: {e}")
            finally:
                self._processing_task = None

        # 关闭监听任务
        if self._listen_task:
            self._listen_task.cancel()
            try:
                await self._listen_task
            except asyncio.CancelledError:
                pass
            except Exception as e:
                logger.error(f"关闭监听任务时出错: {e}")
            finally:
                self._listen_task = None

        # 关闭 WebSocket 连接
        if self.ws:
            try:
                await self.ws.close()
            except Exception as e:
                terminal.error(f"关闭WebSocket连接时出错: {e}")
            finally:
                self.ws = None

        terminal.disconnected()

        for listener in self._connection_listeners:
            try:
                await listener.on_disconnected()
            except Exception as e:
                terminal.error(f"断开连接监听器执行失败: {e}")

    async def switch_endpoint(self, ws_url: str, access_token: str = "") -> bool:
        """切换到另一个后端地址并重连（同一时刻只保持一个连接）。

        复用 connect() 的重连/重试逻辑：它会先取消旧的监听/处理任务并关闭旧连接，
        再按新地址建立连接。
        """
        if ws_url:
            self.ws_url = ws_url
        self.access_token = access_token or ""
        self._reconnect_attempts = 0
        return await self.connect()

    def add_connection_listener(self, listener: IConnectionEventListener) -> None:
        """添加连接事件监听器"""
        if listener not in self._connection_listeners:
            self._connection_listeners.append(listener)

    def remove_connection_listener(self, listener: IConnectionEventListener) -> None:
        """移除连接事件监听器"""
        if listener in self._connection_listeners:
            self._connection_listeners.remove(listener)

    def set_message_callback(self, callback: Callable[[dict[str, Any]], Awaitable[None]]) -> None:
        """设置消息回调函数

        Args:
            callback: 异步回调函数，接收消息数据字典
        """
        self._message_callback = callback

    async def _listen_messages(self) -> None:
        """监听消息 —— 接收循环（非阻塞入队）"""
        try:
            async for message in self.ws:
                try:
                    if self.msg_queue:
                        self.msg_queue.put_nowait(message)
                except asyncio.QueueFull:
                    logger.warning("消息队列已满，丢弃消息")
                except Exception as e:
                    logger.error(f"消息入队失败: {e}")
        except ConnectionClosed:
            logger.warning("WebSocket连接已关闭")
            self._connected = False
            self._fail_pending_requests(ConnectionError("WebSocket connection closed"))
        except Exception as e:
            logger.error(f"监听消息时发生错误: {e}")
            self._connected = False
            self._fail_pending_requests(ConnectionError(f"WebSocket listener failed: {e}"))

    async def _process_messages(self) -> None:
        """消息处理循环 —— 与接收分离"""
        while self._connected:
            try:
                if not self.msg_queue:
                    await asyncio.sleep(0.1)
                    continue

                message = await self.msg_queue.get()

                # 性能监控 - 开始
                start_time = time.perf_counter()

                try:
                    data = json.loads(message)
                    await self._handle_message(data)
                except json.JSONDecodeError as e:
                    logger.error(f"消息解析失败: {e}")
                except Exception as e:
                    logger.error(f"处理消息时发生错误: {e}")
                finally:
                    processing_time = time.perf_counter() - start_time
                    self._perf_stats["total_messages"] += 1
                    self._perf_stats["total_processing_time"] += processing_time
                    self._perf_stats["avg_latency"] = (
                        self._perf_stats["total_processing_time"]
                        / self._perf_stats["total_messages"]
                    )

            except asyncio.CancelledError:
                break
            except Exception as e:
                logger.error(f"处理循环错误: {e}")

    def _fail_pending_requests(self, error: Exception) -> None:
        """断线时立即失败所有挂起 API 请求。"""
        pending = list(self.echo_map.values())
        self.echo_map.clear()
        for future in pending:
            if not future.done():
                future.set_exception(error)

    async def _handle_message(self, data: dict[str, Any]) -> None:
        """处理消息 —— echo 回调或消息回调"""
        if "echo" in data:
            echo_id = data["echo"]
            if echo_id in self.echo_map:
                future = self.echo_map.pop(echo_id)
                if not future.done():
                    future.set_result(data)
                return

        if self._message_callback:
            try:
                await self._message_callback(data)
            except Exception as e:
                logger.error(f"消息回调执行失败: {e}", exc_info=True)
