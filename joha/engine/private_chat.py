"""
私聊通道 —— 白名单用户与 AI 层大脑（AIBot）的独立多轮对话

- 白名单外：静默忽略（不回复、不建会话）
- 白名单内：全量工具，会话键 `private:<uid>`，与群聊上下文完全隔离
- `/重置`：清空当前用户的会话历史
"""
from __future__ import annotations

import json
import os
from typing import Any

from joha.ai.bot import get_ai_bot
from joha.config.logger import tprint

WHITELIST_FILE = os.path.join(
    os.path.dirname(os.path.dirname(__file__)), "config", "private_chat.json"
)
RESET_COMMANDS = {"/重置", "/清除", "/新会话", "/reset"}


class PrivateChatService:
    """白名单私聊服务"""

    def __init__(self, whitelist_file: str = WHITELIST_FILE):
        self.whitelist_file = whitelist_file
        self._mtime: float = 0.0
        self._enabled: bool = False
        self._users: set[str] = set()
        self._reload()

    # ==================== 白名单 ====================

    def _reload(self) -> None:
        """按 mtime 热加载白名单，改文件即生效"""
        try:
            mtime = os.path.getmtime(self.whitelist_file)
        except OSError:
            self._enabled = False
            self._users = set()
            return
        if mtime <= self._mtime:
            return
        try:
            with open(self.whitelist_file, encoding="utf-8") as f:
                data = json.load(f)
            self._enabled = bool(data.get("enabled", True))
            self._users = {str(uid) for uid in data.get("users", [])}
            self._mtime = mtime
        except Exception as e:  # noqa: BLE001 - 白名单异常不应影响主链路
            tprint("error", f"[私聊] 白名单读取失败: {e}")

    def is_allowed(self, user_id: Any) -> bool:
        self._reload()
        return self._enabled and str(user_id) in self._users

    # ==================== 消息处理 ====================

    async def handle(self, event, api) -> None:
        """处理一条私聊消息"""
        user_id = str(event.user_id)
        if not self.is_allowed(user_id):
            return

        text = (event.message.plain_text or "").strip()
        if not text:
            return

        session_key = f"private:{user_id}"
        bot = get_ai_bot()

        if text in RESET_COMMANDS:
            bot.clear_history(session_key=session_key)
            await api.send_private_message(user_id=event.user_id, message="已开启新会话")
            return

        try:
            tprint("info", f"[私聊] 用户{user_id}: {text[:60]}")
            reply = await bot.chat(text, session_key=session_key, user_id=user_id)
            await api.send_private_message(user_id=event.user_id, message=reply)
            tprint("info", f"[私聊] 回复: {reply[:60]}")
        except Exception as e:  # noqa: BLE001 - 私聊异常不影响群聊
            tprint("error", f"[私聊] 处理失败: {e}", exc_info=True)
            await api.send_private_message(
                user_id=event.user_id,
                message="这边出了点问题，稍后再试试",
            )


private_chat = PrivateChatService()
