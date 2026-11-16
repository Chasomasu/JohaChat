"""
消息队列管理器 — 多用户子队列 + LLM智能合并

架构：
  群组队列（group_id）
    ├── 用户子队列 A（user_id）
    ├── 用户子队列 B（user_id）
    └── 用户子队列 C（user_id）

每个用户独立排队，使用LLM判断消息是否应该归类在一起处理。
"""
import asyncio
import time
from collections import OrderedDict, defaultdict

from joha.config.logger import johalog_logger, tprint
from .merger import (
    LLMergeJudge,
    inject_merge_context as _inject_merge_context,
    merge_messages as _merge_messages,
)
from .models import MergedMessage, QueuedMessage


class MessageQueueManager:
    """
    消息队列管理器

    改进点：
    - 多用户子队列：每个用户在群内有独立队列
    - 优先级插入：@bot 消息插到队列头部
    - LLM智能合并：使用LLM判断消息是否应该归类
    - 快速路径：@bot 消息跳过合并直接处理
    """

    def __init__(self, merge_window: float = None):
        # 从配置读取
        if merge_window is None:
            try:
                from joha.config.config_manager import config
                qc = config.get('message_queue', {})
                merge_window = qc.get('merge_window', 60.0)
                self.max_queue_size = qc.get('max_queue_size', 5)
                self.min_messages_to_merge = qc.get('min_messages_to_merge', 2)
                self.enabled = qc.get('enabled', True)
                self.skip_merge_on_at = qc.get('skip_merge_on_at', True)
                # 无新消息超时：队列中有消息但在此时间内没有新消息，立即处理
                self.idle_timeout = qc.get('idle_timeout', 10.0)
            except Exception:
                merge_window = 60.0
                self._defaults()
        else:
            self._defaults()

        self.merge_window = merge_window
        # 群队列: {group_id: OrderedDict{user_id: [QueuedMessage]}}
        self.message_queues: dict[str, OrderedDict] = defaultdict(OrderedDict)
        self.processing_locks: dict[str, asyncio.Lock] = {}
        # 每个群最后一次添加消息的时间
        self.last_message_times: dict[str, float] = {}

        # LLM合并判断器
        self.llm_judge = LLMergeJudge()

    def _defaults(self):
        self.max_queue_size = 5
        self.min_messages_to_merge = 2
        self.enabled = True
        self.skip_merge_on_at = True
        self.idle_timeout = 10.0

    def _get_lock(self, group_id: str) -> asyncio.Lock:
        if group_id not in self.processing_locks:
            self.processing_locks[group_id] = asyncio.Lock()
        return self.processing_locks[group_id]

    async def add_message(
        self,
        user_id: str,
        group_id: str,
        message: str,
        images: list[str] = None,
        is_at_bot: bool = False,
        reply_to_bot: bool = False,
        is_pure_sticker_or_image: bool = False,
    ) -> MergedMessage | None:
        """
        添加消息到队列，返回合并消息或 None

        触发条件：
        1. @机器人 / 回复机器人 → 快速路径直接返回（跳过合并）
        2. 队列满 → 立即合并处理
        3. LLM判断应该合并 → 合并处理
        4. 超时 + 达到最小合并数 → 合并处理
        5. 否则等待更多消息
        """
        async with self._get_lock(group_id):
            if not self.enabled:
                return self._single_merged(user_id, group_id, message, images,
                                           is_at_bot, reply_to_bot, is_pure_sticker_or_image)

            images = images or []
            msg_text = message.strip()
            now = time.time()

            # 计算优先级
            priority = 2 if is_at_bot else (1 if reply_to_bot else 0)

            # ── 快速路径：@bot 或回复机器人；先吸收该用户此前待处理消息 ──
            if self.skip_merge_on_at and priority >= 1:
                queue = self.message_queues[group_id]
                pending = list(queue.pop(user_id, []))
                if pending:
                    pending.append(QueuedMessage(
                        user_id=user_id, message=msg_text, timestamp=now, images=images,
                        is_at_bot=is_at_bot, reply_to_bot=reply_to_bot,
                        is_pure_sticker_or_image=is_pure_sticker_or_image, priority=priority,
                    ))
                    tprint("info", f"[消息队列] 快速路径合并待处理消息: 群{group_id} 用户{user_id}")
                    return self._merge_queued_messages(group_id, pending)
                tprint("info", f"[消息队列] 快速路径 @bot/回复: 群{group_id} 用户{user_id}")
                return self._single_merged(
                    user_id, group_id, msg_text, images,
                    is_at_bot, reply_to_bot, is_pure_sticker_or_image,
                )

            # ── 正常路径：入队 ──
            qmsg = QueuedMessage(
                user_id=user_id,
                message=msg_text,
                timestamp=now,
                images=images,
                is_at_bot=is_at_bot,
                reply_to_bot=reply_to_bot,
                is_pure_sticker_or_image=is_pure_sticker_or_image,
                priority=priority,
            )

            queue = self.message_queues[group_id]

            # 按用户子队列入队（优先级高的插头部）
            if user_id not in queue:
                queue[user_id] = []
            user_msgs = queue[user_id]

            if priority >= 1 and user_msgs:
                # 插到用户队列头部
                user_msgs.insert(0, qmsg)
            else:
                user_msgs.append(qmsg)

            # 不静默丢弃旧消息；达到用户队列上限时由下方群队列 flush。

            # 更新最后消息时间
            self.last_message_times[group_id] = now

            # 判断是否触发合并
            total_in_group = sum(len(v) for v in queue.values())

            # 队列满，立即处理
            if total_in_group >= self.max_queue_size:
                return await self._process_group_queue_unlocked(group_id)

            # 超时检查（回退机制）：队列头消息等待超过 merge_window，处理所有消息
            first_ts = self._first_timestamp(queue)
            if first_ts and (now - first_ts >= self.merge_window):
                return await self._process_group_queue_unlocked(group_id)

            # 收集所有消息用于锁外LLM判断（快照：消息数和消息列表）
            all_msgs = []
            for _uid, msgs in queue.items():
                all_msgs.extend(msgs)
            snapshot_signature = tuple(
                (m.user_id, m.message, m.timestamp, tuple(m.images or []), m.is_at_bot, m.reply_to_bot)
                for m in all_msgs
            )
            need_llm = self.llm_judge.enabled and len(all_msgs) >= self.min_messages_to_merge

        # ── 锁外：LLM智能判断（不阻塞群消息入队）──
        if need_llm:
            try:
                should_merge, reason = await asyncio.wait_for(
                    self.llm_judge.should_merge(all_msgs),
                    timeout=15.0
                )
                if should_merge:
                    async with self._get_lock(group_id):
                        queue = self.message_queues.get(group_id, OrderedDict())
                        current_msgs = []
                        for _uid, msgs in queue.items():
                            current_msgs.extend(msgs)
                        current_signature = tuple(
                            (m.user_id, m.message, m.timestamp, tuple(m.images or []), m.is_at_bot, m.reply_to_bot)
                            for m in current_msgs
                        )
                        # 防 TOCTOU：判断时快照必须与当前队列完全一致
                        if current_signature == snapshot_signature:
                            tprint("info", f"[消息队列] LLM判断合并: {reason}")
                            return await self._process_group_queue_unlocked(group_id)
                        else:
                            tprint("info", "[消息队列] 队列内容已变化，跳过本次LLM合并")
            except asyncio.TimeoutError:
                tprint("warning", "[消息队列] LLM合并判断超时，跳过")
            except Exception as e:
                tprint("warning", f"[消息队列] LLM合并判断失败: {e}")

        return None

    def _single_merged(self, user_id: str, group_id: str, message: str,
                       images: list, is_at_bot: bool, reply_to_bot: bool,
                       is_pure_sticker_or_image: bool) -> MergedMessage:
        """单条消息直接包装为 MergedMessage"""
        now = time.time()
        return MergedMessage(
            user_id=user_id,
            group_id=group_id,
            messages=[message] if message else [],
            merged_text=message,
            timestamp=now,
            last_timestamp=now,
            images=images,
            is_at_bot=is_at_bot,
            reply_to_bot=reply_to_bot,
            is_pure_sticker_or_image=is_pure_sticker_or_image,
            is_bulk=False,
            user_count=1,
            users=[user_id],
            message_authors=[user_id] if message else [],
        )

    def _first_timestamp(self, queue: OrderedDict) -> float | None:
        """获取队列中最早的消息时间"""
        earliest = None
        for user_msgs in queue.values():
            if user_msgs:
                ts = user_msgs[0].timestamp
                if earliest is None or ts < earliest:
                    earliest = ts
        return earliest

    # ==================== 合并处理 ====================

    async def _process_group_queue(self, group_id: str) -> MergedMessage | None:
        """处理整个群的消息队列（按用户分组合并）"""
        async with self._get_lock(group_id):
            return await self._process_group_queue_unlocked(group_id)

    def _merge_queued_messages(self, group_id: str, queued: list[QueuedMessage]) -> MergedMessage | None:
        """按真实时间顺序合并消息，并保留每条消息的作者。"""
        if not queued:
            return None
        queued = sorted(queued, key=lambda item: item.timestamp)
        all_images: list[str] = []
        messages: list[str] = []
        authors: list[str] = []
        users: list[str] = []
        for item in queued:
            if item.user_id not in users:
                users.append(item.user_id)
            all_images.extend(item.images)
            if item.message:
                messages.append(item.message)
                authors.append(item.user_id)
        if not messages and all_images:
            messages = ["[图片]"]
            authors = [queued[0].user_id]
        if not messages:
            return None

        if len(set(authors)) > 1:
            merged_body = "\n".join(f"用户{uid}: {text}" for uid, text in zip(authors, messages, strict=True))
        else:
            merged_body = self.merge_messages(messages)
        is_bulk = len(messages) > 1 or len(users) > 1
        merged_text = self.inject_merge_context(merged_body, len(messages), users) if is_bulk else merged_body
        return MergedMessage(
            user_id=queued[0].user_id,
            group_id=group_id,
            messages=messages,
            merged_text=merged_text,
            timestamp=queued[0].timestamp,
            last_timestamp=queued[-1].timestamp,
            images=all_images,
            is_at_bot=any(item.is_at_bot for item in queued),
            reply_to_bot=any(item.reply_to_bot for item in queued),
            is_pure_sticker_or_image=all(item.is_pure_sticker_or_image for item in queued),
            is_bulk=is_bulk,
            user_count=len(users),
            users=users,
            message_authors=authors,
            retry_count=max((item.retry_count for item in queued), default=0),
        )

    async def _process_group_queue_unlocked(self, group_id: str) -> MergedMessage | None:
        """处理整个群的消息队列（调用方需持有群锁）"""
        queue = self.message_queues.get(group_id, OrderedDict())
        if not queue:
            return None

        queued = [m for user_msgs in queue.values() for m in user_msgs]
        self.message_queues[group_id] = OrderedDict()
        merged = self._merge_queued_messages(group_id, queued)
        if merged is None:
            return None

        preview_text = merged.merged_text
        tprint("info",
            f"[消息合并] 群{merged.group_id} | "
            f"合并{merged.count}条/{merged.user_count}人 "
            f"({merged.duration:.1f}秒) | "
            f"{preview_text[:50]}{'...' if len(preview_text) > 50 else ''}"
        )
        johalog_logger.info(
            "消息合并",
            extra={
                "group_id": group_id,
                "user_count": merged.user_count,
                "message_count": merged.count,
                "duration": f"{merged.duration:.1f}",
            }
        )

        return merged

    def merge_messages(self, messages: list[str]) -> str:
        """智能合并多条消息（委托 merger.merge_messages）。"""
        return _merge_messages(messages)

    def inject_merge_context(self, merged_text: str, msg_count: int, users: list) -> str:
        """为合并消息注入上下文标记（委托 merger.inject_merge_context）。"""
        return _inject_merge_context(merged_text, msg_count, users)

    # ==================== 队列管理 ====================

    async def force_process(self, user_id: str, group_id: str) -> MergedMessage | None:
        """强制处理群队列"""
        return await self._process_group_queue(group_id)

    async def process_expired(self) -> list[MergedMessage]:
        """处理所有过期队列（被定时器调用）"""
        now = time.time()
        results = []
        expired = []

        for gid, queue in self.message_queues.items():
            if not queue:
                continue

            # 检查1：超过 merge_window 的队列（原有逻辑）
            first_ts = self._first_timestamp(queue)
            if first_ts and (now - first_ts >= self.merge_window):
                expired.append(gid)
                continue

            # 检查2：无新消息超时
            last_msg_time = self.last_message_times.get(gid)
            if last_msg_time and (now - last_msg_time >= self.idle_timeout):
                expired.append(gid)

        for gid in expired:
            merged = await self._process_group_queue(gid)
            if merged:
                results.append(merged)

        # 顺便清理僵尸队列
        self.cleanup_zombie_queues()

        if results:
            tprint("info", f"[定时任务] 处理了 {len(results)} 个过期消息队列")
        return results

    def get_queue_status(self) -> dict:
        """获取队列状态"""
        total_groups = len(self.message_queues)
        active_groups = sum(1 for q in self.message_queues.values() if q)
        total_msgs = sum(
            sum(len(msgs) for msgs in q.values())
            for q in self.message_queues.values()
        )
        total_users = sum(
            len(q) for q in self.message_queues.values()
        )
        return {
            "total_groups": total_groups,
            "active_groups": active_groups,
            "total_queued_messages": total_msgs,
            "total_queued_users": total_users,
            "merge_window": self.merge_window,
            "idle_timeout": self.idle_timeout,
            "llm_merge_enabled": self.llm_judge.enabled,
        }

    def clear_queue(self, user_id: str, group_id: str) -> int:
        """清空用户/群队列

        当 user_id 非空时，仅清空该用户在指定群中的队列；
        当 user_id 为空时，清空整个群的队列。
        """
        if user_id:
            queue = self.message_queues.get(group_id)
            if queue and user_id in queue:
                count = len(queue[user_id])
                del queue[user_id]
                return count
            return 0
        if group_id in self.message_queues:
            count = sum(len(v) for v in self.message_queues[group_id].values())
            self.message_queues[group_id] = OrderedDict()
            return count
        return 0

    async def requeue_failed(self, merged: MergedMessage, max_retries: int = 2) -> bool:
        """处理失败时按原顺序重新入队，达到上限后进入错误日志。"""
        if merged.retry_count >= max_retries:
            johalog_logger.error(
                "消息处理达到重试上限",
                extra={"group_id": merged.group_id, "message_count": merged.count},
            )
            return False
        now = time.time()
        async with self._get_lock(merged.group_id):
            queue = self.message_queues[merged.group_id]
            authors = merged.message_authors or [merged.user_id] * len(merged.messages)
            for index, (author, text) in enumerate(zip(authors, merged.messages, strict=True)):
                queue.setdefault(author, []).append(QueuedMessage(
                    user_id=author,
                    message=text,
                    timestamp=now + index * 0.000001,
                    images=merged.images if index == 0 else [],
                    is_at_bot=merged.is_at_bot,
                    reply_to_bot=merged.reply_to_bot,
                    is_pure_sticker_or_image=merged.is_pure_sticker_or_image,
                    retry_count=merged.retry_count + 1,
                ))
            self.last_message_times[merged.group_id] = now
        merged.retry_count += 1
        return True

    def shutdown(self) -> None:
        """关闭消息合并判断器持有的线程池。"""
        executor = getattr(self.llm_judge, "_executor", None)
        if executor is not None:
            executor.shutdown(wait=False)

    def clear_all(self) -> int:
        """清空所有队列"""
        total = sum(
            sum(len(msgs) for msgs in q.values())
            for q in self.message_queues.values()
        )
        self.message_queues.clear()
        return total

    def cleanup_zombie_queues(self, max_age: float = 300.0) -> int:
        """清理僵尸队列 — 超过 max_age 秒无活跃消息的空队列

        Args:
            max_age: 最大空闲时间（秒），默认 5 分钟

        Returns:
            清理的队列数
        """
        now = time.time()
        zombie_groups = []
        for gid, queue in self.message_queues.items():
            if queue:
                continue  # 非空队列跳过
            last_active = self.last_message_times.get(gid, 0)
            if now - last_active > max_age:
                zombie_groups.append(gid)

        for gid in zombie_groups:
            del self.message_queues[gid]
            self.last_message_times.pop(gid, None)
            self.processing_locks.pop(gid, None)

        if zombie_groups:
            tprint("info", f"[消息队列] 清理了 {len(zombie_groups)} 个僵尸队列")
        return len(zombie_groups)
