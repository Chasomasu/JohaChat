"""
消息处理服务 —— 对外 API 不变，内部使用 Pipeline 引擎

原有 _handle_active_mode 等内部逻辑已移入 stages。
MessageEngine 只做两件事：
  1. 把 MergedMessage / 单条消息 转成 MessageContext
  2. 丢给 Pipeline.run()
  3. 返回 response
"""
from __future__ import annotations

import asyncio
import time
from typing import Any

from joha.config.logger import johalog_logger, tprint
from joha.messaging.pipeline import MessageContext
from joha.messaging.stages.stages import build_pipeline
from joha.runtime.runtime_context import register_message_engine


class MessageEngine:
    """消息处理引擎 —— 封装 Pipeline，对外保持熟悉接口"""

    def __init__(self, ctx=None):
        self.ctx = ctx
        if ctx:
            self.ctx.message_engine = self
        self.mode = "passive"
        self.started_at = time.time()
        self.total_messages = 0
        self.learned_messages = 0
        self.reply_decisions = 0
        self.skipped_replies = 0
        self.generated_replies = 0
        self.failed_replies = 0

        self._pipeline = build_pipeline()
        self._background_tasks: set[asyncio.Task] = set()

        if ctx:
            self.group_modes = ctx.group_mode_config.get_all_modes()
            tprint("info", f"[引擎] Pipeline: {self._pipeline.describe()}")
        else:
            self.group_modes = {}

    # ── 核心入口 ──────────────────────────────────────────────────────

    async def process_message(
        self,
        userid: str,
        message: str,
        group_id: str | None = None,
        force_reply: bool = False,
        is_at_bot: bool = False,
        reply_to_bot: bool = False,
        is_pure_sticker_or_image: bool = False,
        images: list = None,
    ) -> str | None:
        """
        处理单条消息 —— 本质是构造 MessageContext → Pipeline.run()

        旧接口每个参数都是独立字段，这里直接映射到 ctx。
        """
        self.total_messages += 1
        images = images or []

        ctx = MessageContext(
            user_id=str(userid),
            group_id=str(group_id) if group_id else "",
            message=message.strip(),
            images=images,
            is_at_bot=is_at_bot,
            reply_to_bot=reply_to_bot,
            is_pure_sticker_or_image=is_pure_sticker_or_image,
        )

        if force_reply:
            ctx.is_at_bot = True

        await self._run_pipeline(ctx)

        if ctx.response:
            self.generated_replies += 1
        elif ctx.should_reply or ctx.action_level in ("llm", "short", "confirm"):
            self.skipped_replies += 1

        return ctx.response

    async def process_messages(
        self,
        userid: str,
        messages: list[str],
        group_id: str | None = None,
        force_reply: bool = False,
        is_at_bot: bool = False,
        reply_to_bot: bool = False,
        is_pure_sticker_or_image: bool = False,
        images: list = None,
        merged_text: str = "",
        users: list[str] = None,
        message_authors: list[str] = None,
        raise_on_failure: bool = False,
    ) -> list[str]:
        """
        处理合并消息 —— 关键改进：把 merged messages 的语义传给 LLM。

        当消息数 > 1 时，构造 merged_text 并仅请求一次 LLM。
        单条消息走 process_message。
        """
        images = images or []
        users = [str(u) for u in (users or [userid])]
        message_authors = [str(u) for u in (message_authors or [])]
        cleaned = [m for m in (messages or []) if m and m.strip()]

        if not cleaned and not images:
            return []

        # 单条消息走原有单条路径
        if len(cleaned) <= 1 and not images:
            resp = await self.process_message(
                userid=userid,
                message=cleaned[0] if cleaned else "",
                group_id=group_id,
                force_reply=force_reply,
                is_at_bot=is_at_bot,
                reply_to_bot=reply_to_bot,
                is_pure_sticker_or_image=is_pure_sticker_or_image,
            )
            return [resp] if resp else []

        # 多条合并消息：构造合并文本，只调一次 LLM
        self.total_messages += 1
        from joha.messaging.message_queue import message_queue_manager
        if not merged_text:
            if len(set(message_authors)) > 1 and len(message_authors) == len(cleaned):
                body = "\n".join(f"用户{uid}: {text}" for uid, text in zip(message_authors, cleaned, strict=True))
            else:
                body = message_queue_manager.merge_messages(cleaned)
            merged_text = message_queue_manager.inject_merge_context(body, len(cleaned), users)

        ctx = MessageContext(
            user_id=str(userid),
            group_id=str(group_id) if group_id else "",
            message=merged_text,
            messages=cleaned,
            merged_text=merged_text,
            images=images,
            is_at_bot=is_at_bot,
            reply_to_bot=reply_to_bot,
            is_pure_sticker_or_image=is_pure_sticker_or_image,
            is_merged=True,
            user_count=len(set(users)),
            users=list(dict.fromkeys(users)),
            message_authors=message_authors,
        )

        if force_reply:
            ctx.is_at_bot = True

        await self._run_pipeline(ctx)

        if ctx.response:
            self.generated_replies += 1
            return [ctx.response]
        if raise_on_failure and ctx.should_reply and ctx.action_level in ("llm", "short", "confirm"):
            raise RuntimeError("消息已决定回复，但回复生成失败")
        self.skipped_replies += 1
        return []

    def create_background_task(self, coro) -> asyncio.Task:
        """创建并追踪后台任务，确保退出时可以完整排空。"""
        task = asyncio.create_task(coro)
        self._background_tasks.add(task)
        task.add_done_callback(self._background_tasks.discard)
        return task

    async def drain_learning_tasks(self):
        """等待仍在执行的学习等后台任务。"""
        pending = list(self._background_tasks)
        if pending:
            await asyncio.gather(*pending, return_exceptions=True)

    async def _run_pipeline(self, ctx: MessageContext) -> None:
        """内部：跑管道（含异常保护）"""
        try:
            await self._pipeline.run(ctx, app_ctx=self.ctx)
        except Exception as e:
            tprint("error", f"[引擎] Pipeline 异常: {e}")
            johalog_logger.exception("Pipeline 异常")

    # ── 模式管理 ──────────────────────────────────────────────────────

    def get_global_mode(self) -> str:
        if self.ctx is None:
            return self.mode
        self.ctx.config.load()
        mode = self.ctx.config.get("bot.mode", self.mode)
        if mode not in ("active", "passive", "unrestricted"):
            return self.mode
        self.mode = mode
        return mode

    def set_global_mode(self, mode: str):
        if mode not in ("active", "passive", "unrestricted"):
            raise ValueError(f"无效模式: {mode}")
        if self.ctx is None:
            self.mode = mode
            return
        self.ctx.config.load()
        self.ctx.config.set("bot.mode", mode)
        self.ctx.config.save()
        self.mode = mode

    def get_group_mode(self, group_id: str) -> str:
        if self.ctx is None:
            return self.mode
        return self.ctx.group_mode_config.get_mode(group_id, self.get_global_mode())

    def set_group_mode(self, group_id: str, mode: str):
        if mode not in ("active", "passive", "unrestricted"):
            raise ValueError(f"无效模式: {mode}")
        if self.ctx is None:
            return
        self.ctx.group_mode_config.set_mode(group_id, mode)
        self.group_modes = self.ctx.group_mode_config.get_all_modes()

    # ── 统计 ──────────────────────────────────────────────────────────

    def get_stats(self) -> dict[str, Any]:
        from joha.decision.group_state import group_state_manager
        gs = group_state_manager.get_stats()
        return {
            "uptime": int(time.time() - self.started_at),
            "total_messages": self.total_messages,
            "learned_messages": getattr(self.ctx.learning_service, "learned_messages", 0) if self.ctx else 0,
            "reply_decisions": self.ctx.decision_pipeline.get_stats()["total_calls"] if self.ctx else 0,
            "skipped_replies": self.skipped_replies,
            "generated_replies": self.generated_replies,
            "failed_replies": getattr(self.ctx.generator, "_error_count", 0) if self.ctx else 0,
            "active_groups": len([g for g, m in self.group_modes.items() if m == "active"]),
            "passive_groups": len([g for g, m in self.group_modes.items() if m == "passive"]),
            "tracked_groups": gs["total_groups"],
            "group_total_messages": gs["total_messages"],
            "group_bot_replies": gs["total_bot_replies"],
            "avg_msg_per_min": round(gs["avg_msg_per_min"], 1),
        }

    def get_stats_str(self) -> str:
        s = self.get_stats()
        return (
            f"=== Joha 服务统计 ===\n"
            f"运行时间: {s['uptime']} 秒\n"
            f"收到消息: {s['total_messages']}\n"
            f"学习消息: {s['learned_messages']}\n"
            f"回复决策: {s['reply_decisions']}\n"
            f"生成回复: {s['generated_replies']}\n"
            f"跳过回复: {s['skipped_replies']}\n"
            f"失败回复: {s['failed_replies']}\n"
            f"活跃群组: {s['active_groups']}\n"
            f"被动群组: {s['passive_groups']}\n"
            f"追踪群组: {s['tracked_groups']}\n"
            f"群总消息: {s['group_total_messages']}\n"
            f"=================="
        )


# 全局实例
message_engine = MessageEngine()
message_service = message_engine

# 注册到运行时访问器：供下层（commands 等）免于反向导入本模块
register_message_engine(message_engine)
