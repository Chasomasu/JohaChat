"""
OneBot API 方法封装 —— OneBot 11 协议的全部 send/get/set API

从原 client.py 中提取的 API 方法层，OneBotApi 类持有 OneBotConnection 引用，
通过 self._conn 访问 ws、echo_map、connected 等连接状态。
"""

from __future__ import annotations

import asyncio
import json
import logging
import uuid
from typing import Any

from websockets.exceptions import ConnectionClosed

from ..protocol.interfaces import MessageSegmentType
from .segment import MessageSegment

logger = logging.getLogger(__name__)


class OneBotApi:
    """OneBot API 方法封装 —— 所有 send/get/set API 的薄封装"""

    def __init__(self, connection):
        self._conn = connection

    async def call_api(self, action: str, params: dict[str, Any] | None = None,
                       max_retries: int = 3, retry_delay: float = 1.0) -> dict[str, Any]:
        """
        调用API（支持重试）

        Args:
            action: API动作名称
            params: 参数字典
            max_retries: 最大重试次数
            retry_delay: 重试延迟（秒）

        Returns:
            API响应数据

        Raises:
            ConnectionError: 未连接
            TimeoutError: API调用超时
            Exception: 其他错误
        """
        if not self._conn.connected or not self._conn.ws:
            raise ConnectionError("未连接到 OneBot 服务器")

        last_error = None

        for attempt in range(max_retries):
            echo_id = f"rqhbot-{uuid.uuid4().hex}"
            message = {
                "action": action,
                "params": params or {},
                "echo": echo_id
            }

            future = asyncio.Future()
            self._conn.echo_map[echo_id] = future

            try:
                await self._conn.ws.send(json.dumps(message))
                result = await asyncio.wait_for(future, timeout=30)

                if result.get("status") == "ok":
                    return result.get("data", {})
                else:
                    last_error = Exception(f"API调用失败: {result.get('msg', '未知错误')}")

            except asyncio.TimeoutError:
                last_error = TimeoutError(f"API调用超时 (尝试 {attempt + 1}/{max_retries})")
            except ConnectionClosed as e:
                # WebSocket 已关闭或发生 keepalive 超时 — 尝试重连然后继续重试
                last_error = e
                logger.warning(f"检测到 WebSocket 连接已关闭，尝试重连: {e}")
                try:
                    # 尝试快速重连一次
                    reconnected = await self._conn.connect(max_retries=1)
                    if reconnected:
                        logger.info("WebSocket 重连成功，稍后重试 API 调用")
                        # 清理旧的 future，下一轮会重新创建
                        self._conn.echo_map.pop(echo_id, None)
                        await asyncio.sleep(retry_delay)
                        continue
                except Exception as _e:
                    logger.error(f"重连尝试失败: {_e}")
            except Exception as e:
                last_error = e
            finally:
                self._conn.echo_map.pop(echo_id, None)

            if attempt < max_retries - 1:
                logger.warning(f"API调用失败，{retry_delay}秒后重试 ({attempt + 1}/{max_retries}): {last_error}")
                await asyncio.sleep(retry_delay)

        if last_error:
            raise last_error
        raise Exception(f"API调用失败: 未知错误 (action={action})")

    # ======================== 消息发送 ========================

    async def send_private_message(
        self,
        user_id: int,
        message: str = "",
        image_path: str | None = None,
        reply_message_id: int | None = None
    ) -> dict[str, Any]:
        """发送私聊消息（数组格式）"""
        segments: list[MessageSegmentType] = []
        if reply_message_id is not None:
            segments.append(MessageSegment.reply(reply_message_id))
        if message:
            segments.append(MessageSegment.text(message))
        if image_path:
            segments.append(MessageSegment.image(image_path))
        return await self.call_api("send_private_msg", {
            "user_id": user_id,
            "message": segments
        })

    async def send_group_message(
        self,
        group_id: int,
        message: str = "",
        image_path: str | None = None,
        at_user_id: int | None = None,
        reply_message_id: int | None = None
    ) -> dict[str, Any]:
        """发送群聊消息（数组格式）"""
        segments: list[MessageSegmentType] = []
        if reply_message_id is not None:
            segments.append(MessageSegment.reply(reply_message_id))
        if at_user_id is not None:
            segments.append(MessageSegment.at(at_user_id))
        if message:
            segments.append(MessageSegment.text(message))
        if image_path:
            segments.append(MessageSegment.image(image_path))
        return await self.call_api("send_group_msg", {
            "group_id": group_id,
            "message": segments
        })

    async def send_group_message_segments(
        self,
        group_id: int,
        segments: list[MessageSegmentType],
        reply_message_id: int | None = None,
    ) -> dict[str, Any]:
        """发送图文混排群消息（数组格式，推荐）"""
        msg_segments = list(segments)
        if reply_message_id is not None:
            msg_segments.insert(0, MessageSegment.reply(reply_message_id))
        return await self.call_api("send_group_msg", {
            "group_id": group_id,
            "message": msg_segments,
        })

    async def send_private_message_segments(
        self,
        user_id: int,
        segments: list[MessageSegmentType],
        reply_message_id: int | None = None,
    ) -> dict[str, Any]:
        """发送图文混排私聊消息（数组格式，推荐）"""
        msg_segments = list(segments)
        if reply_message_id is not None:
            msg_segments.insert(0, MessageSegment.reply(reply_message_id))
        return await self.call_api("send_private_msg", {
            "user_id": user_id,
            "message": msg_segments,
        })

    # ======================== 消息管理 ========================

    async def delete_message(self, message_id: int) -> dict[str, Any]:
        """撤回/删除消息"""
        return await self.call_api("delete_msg", {"message_id": message_id})

    async def group_poke(self, group_id: int, user_id: int) -> dict[str, Any]:
        """群内戳一戳"""
        return await self.call_api("group_poke", {
            "group_id": group_id,
            "user_id": user_id
        })

    async def set_group_sign(self, group_id: int) -> dict[str, Any]:
        """群打卡（QQ 原生群签到，机器人账号替当前群打卡）"""
        return await self.call_api("set_group_sign", {"group_id": group_id})

    async def send_group_sign(self, group_id: int) -> dict[str, Any]:
        """发送群打卡卡片（在群内发起打卡入口）"""
        return await self.call_api("send_group_sign", {"group_id": group_id})

    async def friend_poke(self, user_id: int) -> dict[str, Any]:
        """好友戳一戳"""
        return await self.call_api("friend_poke", {"user_id": user_id})

    async def send_group_dice(self, group_id: int) -> dict[str, Any]:
        """发送群骰子消息（数组格式）"""
        return await self.call_api("send_group_msg", {
            "group_id": group_id,
            "message": [MessageSegment.dice()]
        })

    async def send_group_rps(self, group_id: int) -> dict[str, Any]:
        """发送群猜拳消息（数组格式）"""
        return await self.call_api("send_group_msg", {
            "group_id": group_id,
            "message": [MessageSegment.rps()]
        })

    async def send_private_dice(self, user_id: int) -> dict[str, Any]:
        """发送私聊骰子消息（数组格式）"""
        return await self.call_api("send_private_msg", {
            "user_id": user_id,
            "message": [MessageSegment.dice()]
        })

    async def send_private_rps(self, user_id: int) -> dict[str, Any]:
        """发送私聊猜拳消息（数组格式）"""
        return await self.call_api("send_private_msg", {
            "user_id": user_id,
            "message": [MessageSegment.rps()]
        })

    async def get_group_message_history(
        self,
        group_id: int,
        message_seq: int | None = None,
        count: int = 20,
        reverse_order: bool = False
    ) -> dict[str, Any]:
        """获取群消息历史记录"""
        params: dict[str, Any] = {
            "group_id": group_id,
            "count": count,
            "reverseOrder": reverse_order
        }
        if message_seq is not None:
            params["message_seq"] = message_seq
        return await self.call_api("get_group_msg_history", params)

    async def get_private_message_history(
        self,
        user_id: int,
        message_seq: int,
        count: int = 20,
        reverse_order: bool = False
    ) -> dict[str, Any]:
        """获取私聊消息历史记录"""
        return await self.call_api("get_friend_msg_history", {
            "user_id": user_id,
            "message_seq": message_seq,
            "count": count,
            "reverseOrder": reverse_order
        })

    async def get_message(self, message_id: int) -> dict[str, Any]:
        """获取指定消息"""
        return await self.call_api("get_msg", {"message_id": message_id})

    # ======================== 群组管理 ========================

    async def get_group_list(self) -> dict[str, Any]:
        """获取群列表"""
        return await self.call_api("get_group_list")

    async def get_group_member_list(self, group_id: int) -> dict[str, Any]:
        """获取群成员列表"""
        return await self.call_api("get_group_member_list", {"group_id": group_id})

    async def get_group_member_info(self, group_id: int, user_id: int) -> dict[str, Any]:
        """获取群成员信息"""
        return await self.call_api("get_group_member_info", {
            "group_id": group_id,
            "user_id": user_id
        })

    async def set_group_ban(self, group_id: int, user_id: int, duration: int = 1800) -> dict[str, Any]:
        """设置群禁言"""
        return await self.call_api("set_group_ban", {
            "group_id": group_id,
            "user_id": user_id,
            "duration": duration
        })

    async def set_group_kick(self, group_id: int, user_id: int, reject_add_request: bool = False) -> dict[str, Any]:
        """踢出群成员"""
        return await self.call_api("set_group_kick", {
            "group_id": group_id,
            "user_id": user_id,
            "reject_add_request": reject_add_request
        })

    async def set_group_card(self, group_id: int, user_id: int, card: str = "") -> dict[str, Any]:
        """设置群成员名片"""
        return await self.call_api("set_group_card", {
            "group_id": group_id,
            "user_id": user_id,
            "card": card
        })

    # ======================== 好友管理 ========================

    async def get_friend_list(self) -> dict[str, Any]:
        """获取好友列表"""
        return await self.call_api("get_friend_list")

    async def get_login_info(self) -> dict[str, Any]:
        """获取登录信息"""
        return await self.call_api("get_login_info")

    async def get_stranger_info(self, user_id: int) -> dict[str, Any]:
        """获取陌生人信息"""
        return await self.call_api("get_stranger_info", {"user_id": user_id})

    # ======================== 请求处理 ========================

    async def set_friend_add_request(self, flag: str, approve: bool = True, remark: str = "") -> dict[str, Any]:
        """处理好友请求"""
        return await self.call_api("set_friend_add_request", {
            "flag": flag,
            "approve": approve,
            "remark": remark
        })

    async def set_group_add_request(self, flag: str, sub_type: str, approve: bool = True, reason: str = "") -> dict[str, Any]:
        """处理群请求"""
        return await self.call_api("set_group_add_request", {
            "flag": flag,
            "sub_type": sub_type,
            "approve": approve,
            "reason": reason
        })

    async def send_like(self, user_id: int, times: int = 1) -> dict[str, Any]:
        """发送赞"""
        return await self.call_api("send_like", {
            "user_id": user_id,
            "times": times
        })

    async def get_version_info(self) -> dict[str, Any]:
        """获取版本信息"""
        return await self.call_api("get_version_info")

    def get_performance_stats(self) -> dict[str, int | float | bool]:
        """获取性能统计信息"""
        stats: dict[str, int | float | bool] = dict(self._conn._perf_stats.copy())
        stats["reconnect_attempts"] = self._conn._reconnect_attempts
        stats["is_connected"] = self._conn._connected
        return stats
