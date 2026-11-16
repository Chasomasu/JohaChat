"""决策引擎纯逻辑测试。"""
from joha.decision.reply_decision import (
    DecisionResult,
    MessageContext,
    _match_any,
)


def test_decision_result_defaults():
    r = DecisionResult(
        should_reply=False,
        probability=0.0,
        threshold=0.5,
        intent="chat",
        intent_confidence=0.0,
    )
    assert r.action_level == "ignore"
    assert r.reasons == []
    assert r.short_reply == ""


def test_decision_message_context_defaults():
    ctx = MessageContext(text="hello", user_id="1")
    assert ctx.group_id == ""
    assert ctx.intent == "chat"
    assert ctx.group_msg_per_minute == 5.0


def test_match_any():
    assert _match_any("问号结尾？", [r"[?？]"])
    assert not _match_any("没有问号", [r"[?？]"])
