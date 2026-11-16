"""
Pipeline Stage 实现

约定：
  - 每个 stage 是一个 async def，签名 (ctx, bot_api, app_ctx) -> Optional[bool]
  - return False 短路管道
  - return None/True 继续下一个 stage
  - 异常不会中断管道（日志 + 继续）
"""
from __future__ import annotations

import asyncio

from joha.config.logger import tprint
from joha.messaging.pipeline import MessageContext, StageFn
from joha.utils.terminal import terminal

# ═══════════════════════════════════════════════════════════════════════
# Stage 1：LearnStage —— 后台学习
# ═══════════════════════════════════════════════════════════════════════


def learn_stage() -> StageFn:
    """后台学习，不阻塞后续链路"""
    async def _run(ctx: MessageContext, bot_api, app_ctx) -> bool | None:
        msg = ctx.message if ctx.message else "[图片]"
        if not msg.strip():
            return True
        engine = getattr(app_ctx, "message_engine", None) if app_ctx else None
        if engine and hasattr(engine, "create_background_task"):
            engine.create_background_task(_do_learn(app_ctx, ctx.user_id, msg, ctx.group_id))
        else:
            asyncio.create_task(_do_learn(app_ctx, ctx.user_id, msg, ctx.group_id))
        return True
    return _run


async def _do_learn(app_ctx, user_id: str, message: str, group_id: str | None) -> None:
    try:
        if app_ctx and app_ctx.learning_service:
            app_ctx.learning_service.learn_message(user_id, message, group_id)
    except Exception as e:
        tprint("debug", f"[学习] 失败: {e}")


# ═══════════════════════════════════════════════════════════════════════
# Stage 2：DecideStage —— 群模式 + 决策流水线
# ═══════════════════════════════════════════════════════════════════════


def decide_stage() -> StageFn:
    """检查群模式，运行决策流水线"""
    async def _run(ctx: MessageContext, bot_api, app_ctx) -> bool | None:
        if not ctx.group_id:
            ctx.should_reply = True
            ctx.action_level = "llm"
            return True

        group_mode = app_ctx.group_mode_config.get_mode(ctx.group_id, "passive")

        if group_mode == "unrestricted":
            ctx.should_reply = True
            ctx.action_level = "llm"
            return True

        # 主动模式交给决策流水线按相关度判断；被动模式仅响应显式呼叫
        if group_mode != "active" and not (ctx.is_at_bot or ctx.reply_to_bot):
            ctx.should_reply = False
            return False

        pipeline = app_ctx.decision_pipeline
        msg_for_decision = ctx.merged_text or ctx.message
        result = pipeline.process(
            text=msg_for_decision,
            user_id=ctx.user_id,
            group_id=ctx.group_id,
            is_at_bot=ctx.is_at_bot,
            reply_to_bot=ctx.reply_to_bot,
            is_pure_media=ctx.is_pure_sticker_or_image,
            group_mode=group_mode,
            force_reply=ctx.is_at_bot or ctx.reply_to_bot,
        )

        ctx.should_reply = result.should_reply
        ctx.action_level = result.action_level

        if result.short_reply:
            ctx.response = result.short_reply
            return False
        if result.reply_text:
            ctx.response = result.reply_text
            return False

        if not ctx.should_reply:
            return False

        return True
    return _run


# ═══════════════════════════════════════════════════════════════════════
# Stage 3：VisionStage —— 图片转文字
# ═══════════════════════════════════════════════════════════════════════


def vision_stage() -> StageFn:
    """vl-llm 图片转文字描述，结果回填到 ctx.message"""
    async def _run(ctx: MessageContext, bot_api, app_ctx) -> bool | None:
        if not ctx.images:
            terminal.debug("跳过视觉阶段：ctx.images 为空", "vl-llm")
            return True

        vs = app_ctx.vision_service
        vx = app_ctx.vision_executor
        terminal.info(f"读取 {len(ctx.images)} 张图片...", "vl-llm")
        try:
            description = await vs.describe_images(ctx.images, ctx.message, executor=vx)
            if description and description != ctx.message:
                if ctx.message:
                    ctx.message = f"{ctx.message}\n\n[图片内容描述]: {description}"
                else:
                    ctx.message = f"[用户发送了一张图片，描述: {description}]"
                # 同步 merged_text，避免 context_stage 优先取 merged_text 导致描述丢失
                ctx.merged_text = ctx.message
                ctx.images = []
                terminal.success("图片已转为文本描述", "vl-llm")
                terminal.debug(f"图片描述已回填: {description[:100]}", "vl-llm")
        except Exception as e:
            tprint("warning", f"[vl-llm] 调用失败: {e}")

        return True
    return _run


# ═══════════════════════════════════════════════════════════════════════
# Stage 4：ContextStage —— 构建 LLM Messages
# ═══════════════════════════════════════════════════════════════════════


def context_stage() -> StageFn:
    """构造 LLM 上下文（人设 + 群记忆 + 群对话 + 风格 + 当前消息）"""
    async def _run(ctx: MessageContext, bot_api, app_ctx) -> bool | None:
        from joha.managers.persona_manager import resolve_persona

        builder = app_ctx.message_builder
        llm_message = ctx.merged_text or ctx.message
        # 记录本轮生效人设，供 RecordStage 标记回复归属
        ctx.persona_name = resolve_persona(ctx.group_id or None).get("name", "")
        ctx.context_messages = builder.build(
            user_id=ctx.user_id,
            message=llm_message,
            images=ctx.images,
            group_id=ctx.group_id or None,
            history_limit=30,
        )
        return True
    return _run


# ═══════════════════════════════════════════════════════════════════════
# Stage 5：GenerateStage —— LLM 生成回复
# ═══════════════════════════════════════════════════════════════════════


def generate_stage() -> StageFn:
    """调用 LLM 生成回复"""
    async def _run(ctx: MessageContext, bot_api, app_ctx) -> bool | None:
        gen = app_ctx.generator

        if not ctx.context_messages:
            return True

        log_msg = (ctx.merged_text or ctx.message)[:30]
        terminal.info(f"请求中... 用户{ctx.user_id} | {log_msg}", "AI")
        terminal.ai_request(gen.current_provider, gen.current_model)

        try:
            # 异步生成：重试退避用 asyncio.sleep，不占用 llm_executor 线程池
            response = await asyncio.wait_for(
                gen.chat_async(
                    messages=ctx.context_messages,
                    temperature=0.7,
                    max_tokens=1024,
                    user_id=ctx.user_id,
                    group_id=ctx.group_id,
                    images=ctx.images,
                ),
                timeout=60.0,
            )
        except asyncio.TimeoutError:
            tprint("warning", f"[AI] 生成超时 群{ctx.group_id}")
            terminal.warning("生成超时", "AI")
            return False
        except Exception as e:
            tprint("error", f"[AI] 生成失败: {e}")
            terminal.error(f"生成失败: {e}", "AI")
            return False

        if not response:
            tprint("warning", f"[AI] 未生成回复 用户{ctx.user_id}")
            terminal.warning("未生成回复", "AI")
            return False

        ctx.response = response
        terminal.info(f"回复: {response[:80]}", "AI")
        return True
    return _run


# ═══════════════════════════════════════════════════════════════════════
# Stage 6：RecordStage —— 记录存储
# ═══════════════════════════════════════════════════════════════════════


def record_stage() -> StageFn:
    """记录回复到 history + conversations + 用户画像，并按需刷新群记忆"""
    async def _run(ctx: MessageContext, bot_api, app_ctx) -> bool | None:
        if not ctx.response:
            return True

        hm = app_ctx.history_manager
        gc = app_ctx.group_conversation
        up = app_ctx.user_profile_manager

        msg_text = ctx.merged_text or ctx.message or "[图片]"

        try:
            hm.add_message(ctx.user_id, msg_text, group_id=ctx.group_id or None, response=ctx.response)
        except Exception as e:
            tprint("debug", f"[Record] history 写入失败: {e}")

        if ctx.group_id:
            try:
                gc.add_bot_reply(str(ctx.group_id), ctx.response,
                                 persona=ctx.persona_name or None)
            except Exception as e:
                tprint("debug", f"[Record] conversation 写入失败: {e}")

            # 后台刷新群长期记忆（内部有节流与消息量门槛）
            try:
                from joha.managers.group_memory import memory_refresher
                engine = getattr(app_ctx, "message_engine", None)
                coro = memory_refresher.maybe_refresh(ctx.group_id, app_ctx)
                if engine and hasattr(engine, "create_background_task"):
                    engine.create_background_task(coro)
                else:
                    asyncio.create_task(coro)
            except Exception as e:
                tprint("debug", f"[Record] 群记忆刷新调度失败: {e}")

        try:
            up.add_reply_received(ctx.user_id)
        except Exception as e:
            tprint("debug", f"[Record] profile 写入失败: {e}")

        return True
    return _run


# ═══════════════════════════════════════════════════════════════════════
# 预置管道工厂
# ═══════════════════════════════════════════════════════════════════════


def build_pipeline():
    """构建标准消息处理管道"""
    from joha.messaging.pipeline import Pipeline
    p = Pipeline()
    p.add("学习", learn_stage(), continue_on_error=True)
    p.add("决策", decide_stage())
    p.add("视觉", vision_stage(), continue_on_error=True)
    p.add("上下文", context_stage())
    p.add("生成", generate_stage())
    p.add("记录", record_stage(), continue_on_error=True)
    return p
