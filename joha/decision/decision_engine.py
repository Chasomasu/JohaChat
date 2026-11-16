"""
决策流水线
统一编排决策流水线：模式检查 → 回复概率 → 动作分级
各子模块保持专注单一职责，由本流水线串联整合
"""
from dataclasses import dataclass, field

from joha.config.logger import decision_logger, tprint
from joha.runtime.runtime_context import AppContext
from joha.decision.cooldown import CooldownManager, cooldown_manager
from joha.decision.reply_decision import MessageContext, build_context, evaluate_reply
from joha.utils.terminal import terminal

_VALID_GROUP_MODES = {"active", "passive", "unrestricted"}
_VALID_ACTION_LEVELS = {"llm", "short", "confirm", "ignore", "silent"}


@dataclass
class PipelineResult:
    """决策流水线输出结果"""
    should_reply: bool = False
    action_level: str = "ignore"       # llm / short / confirm / ignore / silent
    short_reply: str = ""
    reply_text: str = ""               # 工具发现的直接回复（如 /统计）

    probability: float = 0.0
    threshold: float = 0.0
    intent: str = "chat"
    intent_confidence: float = 0.0
    reasons: list = field(default_factory=list)

    # 内部上下文
    _ctx: MessageContext | None = None
    _mode: str = "passive"


class DecisionPipeline:
    """决策流水线

    对外仅暴露 process() 入口，内部编排完整的决策流水线。
    """

    def __init__(
        self,
        ctx: AppContext | None = None,
    ):
        self.ctx = ctx
        self.cooldown: CooldownManager = self.ctx.cooldown_manager if self.ctx else CooldownManager()
        self._stats = {"total_calls": 0, "replied": 0, "skipped": 0}

    # ==================== 主入口 ====================

    def process(
        self,
        text: str,
        user_id: str,
        group_id: str = "",
        is_at_bot: bool = False,
        reply_to_bot: bool = False,
        is_pure_media: bool = False,
        is_private: bool = False,
        group_mode: str = "passive",
        force_reply: bool = False,
        **kwargs,
    ) -> PipelineResult:
        """
        完整决策流水线

        Args:
            text: 消息内容
            user_id: 用户 ID
            group_id: 群 ID
            is_at_bot: 是否 @机器人
            reply_to_bot: 是否回复机器人
            is_pure_media: 纯媒体消息
            is_private: 私聊
            group_mode: 群模式（active / passive）
            force_reply: 强制回复

        Returns:
            EngineResult 包含全部决策信息
        """
        self._stats["total_calls"] += 1
        text = "" if text is None else str(text).strip()
        user_id = "" if user_id is None else str(user_id)
        group_id = "" if group_id is None else str(group_id)
        group_mode = group_mode if group_mode in _VALID_GROUP_MODES else "passive"
        result = PipelineResult(_mode=group_mode)

        if not text and not is_pure_media:
            result.reasons = ["空消息：跳过"]
            self._stats["skipped"] += 1
            return result

        # ── Step 0: 无判定模式 - 跳过所有决策直接回复 ──
        if group_mode == "unrestricted":
            result.should_reply = True
            result.action_level = "llm"
            result.probability = 1.0
            result.threshold = 0.0
            result.reasons = ["无判定模式：所有消息均回复"]
            self._stats["replied"] += 1
            tprint("info", "[决策] 无判定模式，直接回复")
            terminal.decision(probability=1.0, threshold=0.0, action="llm")
            return result

        # ── Step 1: 模式检查 ──
        if (
            group_mode != "active"
            and not force_reply
            and not is_at_bot
            and not reply_to_bot
            and not is_private
        ):
            self._stats["skipped"] += 1
            return result  # 被动群中仅显式呼叫机器人时继续决策

        try:
            # ── Step 2: 构建上下文（含群状态） ──
            ctx = build_context(
                text=text,
                user_id=user_id,
                group_id=group_id,
                is_at_bot=is_at_bot,
                reply_to_bot=reply_to_bot,
                is_pure_media=is_pure_media,
                is_private=is_private,
            )
            result._ctx = ctx

            # ── Step 3: 回复决策（概率 + 阈值 + 动作分级） ──
            reply_result = evaluate_reply(ctx, self.cooldown)
        except Exception as exc:
            result.reasons = [f"决策异常：{exc.__class__.__name__}"]
            self._stats["skipped"] += 1
            decision_logger.exception(
                "决策流水线异常",
                extra={"group_id": group_id or "private", "user_id": user_id, "msg_content": text[:120]},
            )
            return result

        self._apply_reply_result(result, reply_result)

        # ── 记录日志 ──
        self._log_decision(result, ctx)
        if result.should_reply:
            self._stats["replied"] += 1
        else:
            self._stats["skipped"] += 1

        return result

    def _apply_reply_result(self, result: PipelineResult, reply_result) -> None:
        """拷贝并规范化子决策结果"""
        result.probability = self._clamp01(getattr(reply_result, "probability", 0.0))
        result.threshold = self._clamp01(getattr(reply_result, "threshold", 0.0))
        result.intent = str(getattr(reply_result, "intent", None) or "chat")
        result.intent_confidence = self._clamp01(getattr(reply_result, "intent_confidence", 0.0))
        result.reasons = list(getattr(reply_result, "reasons", None) or [])
        action_level = getattr(reply_result, "action_level", "ignore")
        result.action_level = action_level if action_level in _VALID_ACTION_LEVELS else "ignore"
        result.short_reply = str(getattr(reply_result, "short_reply", None) or "")
        result.should_reply = bool(getattr(reply_result, "should_reply", False) and result.action_level in {"llm", "short", "confirm"})

    @staticmethod
    def _clamp01(value) -> float:
        try:
            return max(0.0, min(1.0, float(value)))
        except (TypeError, ValueError):
            return 0.0

    # ==================== 日志 ====================

    def _log_decision(self, result: PipelineResult, ctx: MessageContext):
        """记录决策日志"""
        reason_text = ", ".join(result.reasons[-8:])
        tprint("info",
            f"[决策] 概率={result.probability:.3f} | 阈值={result.threshold:.3f} | "
            f"动作={result.action_level} | 意图={result.intent}({result.intent_confidence:.2f}) | "
            f"{'✅ 回复' if result.should_reply else '❌ 跳过'}"
        )

        # 使用终端模块输出彩色决策信息
        terminal.decision(
            probability=result.probability,
            threshold=result.threshold,
            action=result.action_level
        )

        decision_logger.info(
            "回复决策",
            extra={
                "group_id": ctx.group_id or "private",
                "user_id": ctx.user_id,
                "probability": f"{result.probability:.3f}",
                "threshold": f"{result.threshold:.3f}",
                "intent": result.intent,
                "confidence": f"{result.intent_confidence:.2f}",
                "action": result.action_level,
                "reply": result.should_reply,
                "reasons": reason_text,
                "msg_content": ctx.text[:120],
            }
        )

    # ==================== 辅助 ====================

    def get_stats(self) -> dict:
        """获取引擎统计"""
        return {
            "total_calls": self._stats["total_calls"],
            "replied": self._stats["replied"],
            "skipped": self._stats["skipped"],
            "reply_rate": round(
                self._stats["replied"] / max(self._stats["total_calls"], 1), 3
            ),
        }

    def refresh(self):
        """刷新各子模块状态"""
        self.cooldown = cooldown_manager


# 全局流水线实例
_pipeline_instance: DecisionPipeline | None = None


def get_decision_pipeline(ctx: AppContext | None = None) -> DecisionPipeline:
    """获取决策流水线（单例）

    Args:
        ctx: 可选的应用上下文，首次创建时使用
    """
    global _pipeline_instance
    if _pipeline_instance is None:
        _pipeline_instance = DecisionPipeline(ctx=ctx)
    elif ctx is not None and _pipeline_instance.ctx is None:
        _pipeline_instance.ctx = ctx
    return _pipeline_instance


# 向后兼容别名
DecisionEngine = DecisionPipeline
EngineResult = PipelineResult
get_decision_engine = get_decision_pipeline
