"""
Pipeline 消息处理引擎
将消息处理拆为独立 Stage，每个 Stage 只改 Context，不关心其他 Stage。
"""
from __future__ import annotations

import time
from collections.abc import Callable, Coroutine
from dataclasses import dataclass, field
from typing import Any

from joha.config.logger import tprint

# ── Context ──────────────────────────────────────────────────────────────


@dataclass
class MessageContext:
    """
    一个消息的处理上下文，贯穿所有 Pipeline Stage。
    - Stage 读 ctx 字段做判断
    - Stage 写 ctx 字段供下游使用
    """

    # ── 原始输入（由 message_handler 设置）──
    user_id: str = ""
    group_id: str = ""
    message: str = ""             # 最终给 LLM 的消息文本
    images: list = field(default_factory=list)

    # ── 元数据（由 message_handler 设置）──
    is_at_bot: bool = False
    reply_to_bot: bool = False
    is_pure_sticker_or_image: bool = False

    # ── 消息队列合并结果 ──
    messages: list[str] = field(default_factory=list)   # 原始消息列表
    merged_text: str = ""                                # 合并后的文本（放行消息才设置）
    is_merged: bool = False                              # 是否为多条合并
    user_count: int = 1                                  # 涉及用户数
    users: list[str] = field(default_factory=list)        # 去重后的发言人
    message_authors: list[str] = field(default_factory=list)  # 与 messages 对齐

    # ── 路由结果 ──
    is_command: bool = False
    command_response: str | None = None

    # ── 决策结果 ──
    should_reply: bool = False
    action_level: str = "ignore"

    # ── LLM 上下文 / 响应 ──
    context_messages: list = field(default_factory=list)
    persona_name: str = ""        # 本轮生效人设 id（用于标记回复归属）
    response: str | None = None

    # ── 元数据 ──
    received_at: float = 0.0

    def __post_init__(self):
        if not self.received_at:
            self.received_at = time.time()
        # 默认用 message 填充
        if not self.messages and self.message:
            self.messages = [self.message]
            self.merged_text = self.message

    @property
    def log_tag(self) -> str:
        return f"群{self.group_id} 用户{self.user_id}"


# ── Stage 类型 ──────────────────────────────────────────────────────────

StageFn = Callable[
    [MessageContext, Any, Any],
    Coroutine[Any, Any, bool | None],
]
"""Stage 函数签名：(ctx, bot_api, app_ctx) -> bool(继续)/None(继续)/False(短路)"""


# ── Pipeline ─────────────────────────────────────────────────────────────


class Pipeline:
    """消息处理管道 —— 将 N 个 Stage 串成一条链"""

    def __init__(self):
        self._stages: list[tuple[str, StageFn, bool]] = []

    def add(self, name: str, fn: StageFn, *, continue_on_error: bool = False):
        """添加 Stage。

        安全相关阶段默认 fail-closed；只有学习、视觉、记录等旁路阶段应显式
        设置 ``continue_on_error=True``。
        """
        self._stages.append((name, fn, continue_on_error))

    async def run(
        self,
        ctx: MessageContext,
        bot_api: Any = None,
        app_ctx: Any = None,
    ) -> MessageContext:
        """执行整条链，ctx 会被沿途修改"""
        for name, fn, continue_on_error in self._stages:
            try:
                cont = await fn(ctx, bot_api, app_ctx)
                if cont is False:
                    tprint("debug", f"[Pipeline] {name} 短路，中止后续阶段")
                    break
            except Exception as e:
                tprint("error", f"[Pipeline] {name} 异常: {e}")
                if not continue_on_error:
                    ctx.response = None
                    tprint("warning", f"[Pipeline] {name} 失败，按安全策略中止")
                    break
        return ctx

    def describe(self) -> str:
        return " -> ".join(name for name, _, _ in self._stages)
