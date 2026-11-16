"""
消息队列数据模型
"""
from dataclasses import dataclass, field


@dataclass
class QueuedMessage:
    """队列中的单条消息"""
    user_id: str
    message: str
    timestamp: float
    images: list[str] = field(default_factory=list)
    is_at_bot: bool = False
    reply_to_bot: bool = False
    is_pure_sticker_or_image: bool = False
    priority: int = 0  # 0=普通, 1=回复机器人, 2=@机器人
    retry_count: int = 0


@dataclass
class MergedMessage:
    """合并后的消息（含上下文标记）"""
    user_id: str
    group_id: str
    messages: list[str]
    merged_text: str
    timestamp: float
    last_timestamp: float
    images: list[str] = field(default_factory=list)
    is_at_bot: bool = False
    reply_to_bot: bool = False
    is_pure_sticker_or_image: bool = False
    is_bulk: bool = False          # 是否多条消息合并
    user_count: int = 1            # 涉及的用户数
    users: list[str] = field(default_factory=list)  # 所有发言人
    message_authors: list[str] = field(default_factory=list)  # 与 messages 对齐
    retry_count: int = 0

    @property
    def duration(self) -> float:
        return self.last_timestamp - self.timestamp

    @property
    def count(self) -> int:
        return len(self.messages)
