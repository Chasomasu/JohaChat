"""消息处理 Pipeline 结构测试。"""
from joha.messaging.pipeline import MessageContext, Pipeline
from joha.messaging.stages.stages import build_pipeline


def test_pipeline_has_expected_stage_order():
    p = build_pipeline()
    assert p.describe() == "学习 -> 决策 -> 视觉 -> 上下文 -> 生成 -> 记录"


def test_message_context_defaults():
    ctx = MessageContext(user_id="1", group_id="2", message="hello")
    assert ctx.user_id == "1"
    assert ctx.group_id == "2"
    assert ctx.messages == ["hello"]
    assert ctx.merged_text == "hello"
    assert ctx.response is None
    assert ctx.log_tag == "群2 用户1"


def test_pipeline_short_circuit_on_false():
    calls = []

    async def stop(ctx, bot_api, app_ctx):
        calls.append("stop")
        return False

    async def never(ctx, bot_api, app_ctx):
        calls.append("never")
        return True

    p = Pipeline()
    p.add("stop", stop)
    p.add("never", never)

    import asyncio

    ctx = asyncio.run(p.run(MessageContext(message="x")))
    assert calls == ["stop"]
