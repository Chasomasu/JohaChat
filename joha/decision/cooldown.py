"""
冷却管理器 - JSON 持久化版
更平滑的冷却曲线，支持按群独立冷却和用户级别冷却
重启后恢复冷却状态
"""
import asyncio
import json
import math
import os
import threading
import time

from joha.config.logger import tprint
from joha.config.paths import COOLDOWN_FILE
from joha.utils.fileio import atomic_write_json


class CooldownManager:

    def __init__(self):
        self.last_reply_ts: dict[str, float] = {}
        self.reply_count: dict[str, int] = {}
        self.user_last_reply: dict[str, float] = {}
        self._lock = threading.RLock()
        self._save_lock = threading.Lock()
        self._save_task: asyncio.Task = None
        self._dirty = False
        self._load_from_file()

    def _load_from_file(self):
        """从文件加载冷却数据"""
        try:
            if os.path.exists(COOLDOWN_FILE):
                with open(COOLDOWN_FILE, encoding="utf-8") as f:
                    data = json.load(f)

                with self._lock:
                    # 加载群组冷却数据
                    for group_id, group_data in data.get("groups", {}).items():
                        self.last_reply_ts[group_id] = group_data.get("last_reply_ts", 0)
                        self.reply_count[group_id] = group_data.get("reply_count", 0)

                    # 加载用户冷却数据
                    for user_id, user_data in data.get("users", {}).items():
                        self.user_last_reply[user_id] = user_data.get("last_reply_ts", 0)

                total_records = len(self.last_reply_ts) + len(self.user_last_reply)
                if total_records > 0:
                    tprint("info", f"[Cooldown] 已恢复 {total_records} 条冷却记录")
        except Exception as e:
            tprint("error", f"[Cooldown] 加载冷却数据失败: {e}")

    def _save_to_file(self):
        """保存冷却数据到文件（线程安全）"""
        try:
            storage_dir = os.path.dirname(COOLDOWN_FILE)
            os.makedirs(storage_dir, exist_ok=True)

            data = {"groups": {}, "users": {}}

            with self._lock:
                # 保存群组冷却数据
                for group_id in self.last_reply_ts:
                    data["groups"][group_id] = {
                        "last_reply_ts": self.last_reply_ts[group_id],
                        "reply_count": self.reply_count.get(group_id, 0)
                    }

                # 保存用户冷却数据
                for user_id in self.user_last_reply:
                    data["users"][user_id] = {
                        "last_reply_ts": self.user_last_reply[user_id]
                    }

            with self._save_lock:
                atomic_write_json(COOLDOWN_FILE, data)
        except Exception as e:
            tprint("error", f"[Cooldown] 保存冷却数据失败: {e}")

    def get_cooldown_penalty(self, group_id: str, user_id: str = "") -> float:
        penalty = 0.0
        now = time.time()

        with self._lock:
            group_elapsed = now - self.last_reply_ts.get(group_id, 0)
            if group_elapsed < 5:
                penalty -= 3.0
            elif group_elapsed < 15:
                penalty -= 2.0
            elif group_elapsed < 60:
                penalty -= 2.0 * math.exp(-(group_elapsed - 15) / 15)
            elif group_elapsed < 180:
                penalty -= 0.8 * math.exp(-(group_elapsed - 60) / 40)

            if user_id:
                user_elapsed = now - self.user_last_reply.get(user_id, 0)
                if user_elapsed < 10:
                    penalty -= 2.0
                elif user_elapsed < 30:
                    penalty -= 1.5 * math.exp(-(user_elapsed - 10) / 8)
                elif user_elapsed < 120:
                    penalty -= 0.6 * math.exp(-(user_elapsed - 30) / 30)

        return penalty

    def record_reply(self, group_id: str, user_id: str = ""):
        now = time.time()
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            with self._lock:
                self.last_reply_ts[group_id] = now
                self.reply_count[group_id] = self.reply_count.get(group_id, 0) + 1
                if user_id:
                    self.user_last_reply[user_id] = now
                self._dirty = True
            self._save_to_file()
        else:
            with self._lock:
                self.last_reply_ts[group_id] = now
                self.reply_count[group_id] = self.reply_count.get(group_id, 0) + 1
                if user_id:
                    self.user_last_reply[user_id] = now
                self._dirty = True
            if self._save_task is None or self._save_task.done():
                self._save_task = loop.create_task(self._async_save())

    async def _async_save(self):
        """单写者合并保存，避免多个线程同时覆盖 JSON。"""
        while True:
            with self._lock:
                if not self._dirty:
                    break
                self._dirty = False
            await asyncio.to_thread(self._save_to_file)

    async def flush(self):
        """等待待处理保存并强制落盘。"""
        if self._save_task is not None and not self._save_task.done():
            await self._save_task
        await asyncio.to_thread(self._save_to_file)

    def can_reply(self, group_id: str, user_id: str = "", min_interval: float = 2.0) -> bool:
        now = time.time()
        with self._lock:
            if now - self.last_reply_ts.get(group_id, 0) < min_interval:
                return False
            if user_id and now - self.user_last_reply.get(user_id, 0) < min_interval:
                return False
        return True

    def get_group_stats(self, group_id: str) -> dict:
        with self._lock:
            return {
                "last_reply_seconds_ago": time.time() - self.last_reply_ts.get(group_id, 0),
                "total_replies": self.reply_count.get(group_id, 0),
            }


cooldown_manager = CooldownManager()
