"""
群聊对话记忆管理器

双层记忆架构的「第一层」：按群维度存储完整对话流
- 包含所有用户 + 机器人回复
- 上下文连贯，AI 能感知群聊氛围
- 按群分文件：conversations/group_{group_id}.json

第二层（用户画像/风格学习）保持不变，继续由 history_manager 和 style_learner 管理
"""
import json
import os
import threading
from datetime import datetime

from joha.config.logger import tprint
from joha.config.paths import CONVERSATIONS_DIR
from joha.utils.cache import LRUCache
from joha.utils.fileio import atomic_write_json

MAX_MESSAGES = 500
CACHE_TTL = 60


class GroupConversationManager:

    def __init__(self):
        os.makedirs(CONVERSATIONS_DIR, exist_ok=True)
        self._cache: LRUCache = LRUCache(capacity=30)
        self._locks: dict[str, threading.Lock] = {}
        self._lock_lock = threading.Lock()

    def _get_lock(self, group_id: str) -> threading.Lock:
        with self._lock_lock:
            if group_id not in self._locks:
                self._locks[group_id] = threading.Lock()
            return self._locks[group_id]

    def _path(self, group_id: str) -> str:
        safe = str(group_id).replace("/", "_").replace("\\", "_")
        return os.path.join(CONVERSATIONS_DIR, f"group_{safe}.json")

    def _load(self, group_id: str) -> list[dict]:
        path = self._path(group_id)
        if not os.path.exists(path):
            return []
        try:
            with open(path, encoding="utf-8") as f:
                data = json.load(f)
            return data.get("messages", [])
        except Exception as e:
            tprint("warning", f"[群对话] 读取失败 群{group_id}: {e}")
            return []

    def _save(self, group_id: str, messages: list[dict]):
        path = self._path(group_id)
        try:
            # 只保留最近 MAX_MESSAGES 条
            trimmed = messages[-MAX_MESSAGES:]
            atomic_write_json(path, {"group_id": group_id, "messages": trimmed})
        except Exception as e:
            tprint("warning", f"[群对话] 保存失败 群{group_id}: {e}")

    def add_message(self, group_id: str, user_id: str, message: str,
                    role: str = "user", message_id: str | None = None,
                    persona: str | None = None):
        """
        记录一条群消息（自带去重，同 message_id 不再重复写入）

        Args:
            group_id: 群号
            user_id: 发送者（用户QQ号 或 "bot"）
            message: 消息内容
            role: "user" 或 "assistant"
            message_id: 原始消息ID（去重用）
            persona: 生成该回复的人设 id（仅 assistant 消息使用）
        """
        lock = self._get_lock(group_id)
        with lock:
            messages = self._load(group_id)

            # 去重：同 message_id 且时间差 < 2 秒则不重复写入
            if message_id:
                for m in messages:
                    if m.get("message_id") == message_id:
                        return

            record = {
                "timestamp": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                "user_id": str(user_id),
                "role": role,
                "message": message,
                "message_id": message_id or "",
            }
            if role == "assistant" and persona:
                record["persona"] = persona
            messages.append(record)
            self._save(group_id, messages)
            # 清除缓存
            self._cache.delete(f"conv_{group_id}_all")
            if persona:
                self._cache.delete(f"conv_{group_id}_{persona}")

    def add_user_message(self, group_id: str, user_id: str, message: str, message_id: str | None = None):
        """记录用户消息"""
        self.add_message(group_id, user_id, message, role="user", message_id=message_id)

    def add_bot_reply(self, group_id: str, message: str, message_id: str | None = None,
                      persona: str | None = None):
        """记录机器人回复（persona 标记该回复由哪个人设生成）"""
        self.add_message(group_id, "bot", message, role="assistant",
                         message_id=message_id, persona=persona)

    def get_context(self, group_id: str, limit: int = 30,
                    persona: str | None = None) -> list[dict]:
        """
        获取群聊上下文（用于构建 AI 对话历史）

        Args:
            group_id: 群号
            limit: 最近N条消息
            persona: 生效人设 id。传入时只保留该人设生成的 assistant 回复，
                避免把其他人设说过的话当成自己的发言（未标记的旧回复一律排除）；
                不传则不做过滤，返回全部。

        Returns:
            格式化的消息列表，可直接作为 OpenAI messages 使用
            格式：[{"role": "user"/"assistant", "content": "..."}]
        """
        cache_key = f"conv_{group_id}_{persona or 'all'}"
        cached = self._cache.get(cache_key)
        if cached is not None:
            return cached[-limit:]

        lock = self._get_lock(group_id)
        with lock:
            messages = self._load(group_id)

        # 转为 OpenAI 消息格式
        context = []
        for msg in messages:
            role = msg.get("role", "user")
            text = msg.get("message", "")
            uid = msg.get("user_id", "")
            if not text:
                continue
            if role == "assistant":
                # 只保留当前人设自己的回复；其他人设或无标记的回复不属于“我说过的话”
                if persona is not None and msg.get("persona") != persona:
                    continue
                context.append({"role": "assistant", "content": text})
            else:
                # 用户消息带上用户标识
                context.append({"role": "user", "content": f"[用户{uid}] {text}"})

        self._cache.set(cache_key, context, ttl=CACHE_TTL)
        return context[-limit:]

    def get_recent_messages(self, group_id: str, limit: int = 30) -> list[dict]:
        """获取最近的原始消息列表（含 user_id/role/timestamp）"""
        lock = self._get_lock(group_id)
        with lock:
            messages = self._load(group_id)
        return messages[-limit:]


# 全局实例
group_conversation = GroupConversationManager()
