"""Joha 启动入口"""
import asyncio
import sys

from joha.adapter import OneBotAdapter, ensure_backend_ready
from joha.adapter.adapter_config import config_manager
from joha.adapter.protocol.events import GroupMessageEvent, PrivateMessageEvent
from joha.config.paths import INSTANCE_NAME, ensure_dirs, migrate_legacy_data_layout
from joha.runtime.hot_reload import hot_reloader
from joha.engine.message_handler import message_handler
from joha.engine.private_chat import private_chat
from joha.engine.queue_processor import start_expired_queue_processor
from joha.runtime.runtime_context import runtime_context, create_app_context, register_bot_api
from joha.engine.service import message_engine
from joha.runtime.startup_check import run_startup_check, format_startup_check
from joha.utils.terminal import terminal

IS_FROZEN = getattr(sys, "frozen", False)


def main() -> None:
    # 多实例首次启动：把 data/ 根下的业务数据迁入当前实例目录（幂等、只移动不删除）
    migrated = migrate_legacy_data_layout()

    # 建好当前实例的分区目录（system、config、state、logs、output 等）
    ensure_dirs()

    if INSTANCE_NAME:
        terminal.info(f"数据作用域: {INSTANCE_NAME}（业务数据目录 data/instances/{INSTANCE_NAME}/）", "启动")
        if migrated:
            terminal.info(f"已迁入业务数据: {'、'.join(migrated)}（logs/system/output 仍共享）", "启动")

    bot_uin = config_manager.get_instance_bt_uin() or config_manager.get("bt_uin")
    if not bot_uin:
        raise RuntimeError("connection.yaml 缺少 bt_uin")
    runtime_context.bot_uin = int(bot_uin)

    # 人设按账号分组：告知 PersonaManager 当前 OneBot 实例，并恢复该实例人设
    from joha.managers.persona_manager import persona_manager
    instance_name = config_manager.get_active_instance_name()
    persona_manager.set_active_instance(instance_name)
    target_persona = (
        persona_manager.get_instance_persona(instance_name)
        or config_manager.get_instance_persona_default()
    )
    if target_persona:
        persona_manager.switch_persona(target_persona)

    terminal.info("\n" + format_startup_check(run_startup_check(strict=False)), "自检")
    ensure_backend_ready()

    bot = OneBotAdapter(
        ws_url=config_manager.get_ws_uri(),
        access_token=config_manager.get_ws_token(),
    )
    # 注册协议端 API，供工具层调用（如群打卡 set_group_sign）
    register_bot_api(bot.api)
    # AI 层统一由 AIBot（大脑）承载；ctx.generator 为兼容入口，内部委托给同一个实例
    message_engine.ctx = create_app_context()
    message_engine.ctx.message_engine = message_engine

    queue_started = False

    @bot.on_group_message()
    async def on_group_message(event: GroupMessageEvent):
        nonlocal queue_started
        if not queue_started:
            queue_started = True
            asyncio.create_task(start_expired_queue_processor(bot.api))
        await message_handler.process_group_message(event, bot.api)

    @bot.on_private_message()
    async def on_private_message(event: PrivateMessageEvent):
        # 白名单私聊：与群聊上下文隔离，仅白名单用户可用
        await private_chat.handle(event, bot.api)

    if not IS_FROZEN:
        hot_reloader.start()
    try:
        bot.start(debug=True)
    finally:
        if not IS_FROZEN:
            hot_reloader.stop()
        from joha.messaging.message_queue import message_queue_manager
        from joha.managers.style_learner import style_learner
        from joha.managers.user_profile import user_profile_manager

        async def _cleanup_async():
            await message_engine.drain_learning_tasks()
            if message_engine.ctx:
                await message_engine.ctx.cooldown_manager.flush()

        try:
            asyncio.run(_cleanup_async())
        except RuntimeError as exc:
            terminal.warning(f"异步资源清理未完整执行: {exc}", "Shutdown")
        message_queue_manager.shutdown()
        if message_engine.ctx:
            message_engine.ctx.shutdown()
        style_learner.save_all()
        user_profile_manager.save_all()
        terminal.success("已保存所有状态", "Shutdown")


if __name__ == "__main__":
    main()
