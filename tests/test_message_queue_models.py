"""消息队列数据模型测试。"""
from joha.messaging.message_queue.models import MergedMessage, QueuedMessage


def test_queued_message_defaults():
    q = QueuedMessage(user_id="1", message="hi", timestamp=0.0)
    assert q.priority == 0
    assert not q.is_at_bot
    assert not q.reply_to_bot
    assert q.images == []


def test_merged_message_derived_fields():
    m = MergedMessage(
        user_id="1",
        group_id="2",
        messages=["a", "b"],
        merged_text="a\nb",
        timestamp=1.0,
        last_timestamp=3.0,
    )
    assert m.count == 2
    assert m.duration == 2.0
