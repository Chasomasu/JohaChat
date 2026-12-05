"""工作记忆注意力块测试。"""
from datetime import datetime

from joha.memory.working_memory import WorkingMemory


class FakeConversation:
    def __init__(self, records):
        self.records = records

    def get_recent_messages(self, group_id, limit=30):
        return self.records[-limit:]


def _now():
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def test_snapshot_counts_speakers_and_bot():
    conv = FakeConversation([
        {"role": "user", "user_id": "1", "message": "在吗", "timestamp": _now()},
        {"role": "user", "user_id": "2", "message": "今晚吃啥？", "timestamp": _now()},
        {"role": "assistant", "user_id": "bot", "message": "吃面", "persona": "joha",
         "timestamp": _now()},
        {"role": "user", "user_id": "1", "message": "推荐一下？", "timestamp": _now()},
    ])
    wm = WorkingMemory(conversation=conv)
    data = wm.snapshot("100", "1", persona="joha")

    assert data["window"] == 4
    assert data["speakers"] == {"1": 2, "2": 1}
    assert data["bot_count"] == 1
    assert data["last_bot_reply"] == "吃面"
    # 机器人回复之后，用户 1 的提问还未接住
    assert [q["user_id"] for q in data["pending_questions"]] == ["1"]
    assert data["current_user_recent"] == ["在吗", "推荐一下？"]


def test_snapshot_ignores_other_persona():
    conv = FakeConversation([
        {"role": "assistant", "user_id": "bot", "message": "别人设的话", "persona": "other",
         "timestamp": _now()},
        {"role": "user", "user_id": "1", "message": "你好", "timestamp": _now()},
    ])
    wm = WorkingMemory(conversation=conv)
    data = wm.snapshot("100", "1", persona="joha")

    assert data["bot_count"] == 0
    assert data["last_bot_reply"] == ""


def test_empty_window_returns_empty_block():
    wm = WorkingMemory(conversation=FakeConversation([]))
    assert wm.build_block("100", "1", persona="joha") == ""


def test_block_contains_attention_lines():
    conv = FakeConversation([
        {"role": "user", "user_id": "1", "message": "今天好累", "timestamp": _now()},
        {"role": "assistant", "user_id": "bot", "message": "早点睡", "persona": "joha",
         "timestamp": _now()},
        {"role": "user", "user_id": "2", "message": "明天有空吗？", "timestamp": _now()},
    ])
    block = WorkingMemory(conversation=conv).build_block("100", "2", persona="joha")

    assert "工作记忆" in block
    assert "你自己发言 1 条" in block
    assert "明天有空吗？" in block
    assert "只回应【当前用户主要请求】" in block
