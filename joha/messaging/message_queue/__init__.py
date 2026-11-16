"""消息队列包 — 数据模型、LLM 合并判断与队列管理器。"""
from .manager import MessageQueueManager
from .merger import LLMergeJudge
from .models import MergedMessage, QueuedMessage

# 全局实例
message_queue_manager = MessageQueueManager(merge_window=120.0)

__all__ = [
    "QueuedMessage",
    "MergedMessage",
    "LLMergeJudge",
    "MessageQueueManager",
    "message_queue_manager",
]
