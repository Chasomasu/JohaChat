"""
过期消息队列处理器
负责定时扫描并处理过期的合并消息队列，调用 message_engine 生成回复
"""
import asyncio

from joha.messaging.message_queue import message_queue_manager
from joha.engine.service import message_engine
from joha.decision.group_state import group_state_manager
from joha.utils.terminal import terminal


async def _get_poll_interval() -> float:
    """从配置读取轮询间隔（秒），默认 10 秒"""
    try:
        from joha.config.config_manager import config
        mq_config = config.get('message_queue', {})
        return float(mq_config.get('poll_interval_seconds', 10.0))
    except Exception:
        return 10.0


async def start_expired_queue_processor(bot_api):
    """
    启动过期队列处理循环

    Args:
        bot_api: Bot API 对象，用于发送群消息
    """
    async def _handle_one(merged_msg):
        try:
            responses = await asyncio.wait_for(
                message_engine.process_messages(
                    userid=merged_msg.user_id,
                    messages=merged_msg.messages,
                    group_id=merged_msg.group_id,
                    is_at_bot=merged_msg.is_at_bot,
                    reply_to_bot=merged_msg.reply_to_bot,
                    is_pure_sticker_or_image=merged_msg.is_pure_sticker_or_image,
                    images=merged_msg.images,
                    merged_text=merged_msg.merged_text,
                    users=merged_msg.users,
                    message_authors=merged_msg.message_authors,
                    raise_on_failure=True,
                ),
                timeout=60.0,
            )
            for response in responses:
                await bot_api.send_group_message(group_id=int(merged_msg.group_id), message=response)
                terminal.bot_reply(merged_msg.group_id, response[:100] + ('...' if len(response) > 100 else ''))
                group_state_manager.record_bot_reply(group_id=merged_msg.group_id, text=response)
        except asyncio.TimeoutError:
            await message_queue_manager.requeue_failed(merged_msg)
            terminal.warning(f"群{merged_msg.group_id} 消息处理超时，已重新入队", "定时任务")
        except Exception as e:
            await message_queue_manager.requeue_failed(merged_msg)
            terminal.error(f"群{merged_msg.group_id} 消息处理失败并已重新入队: {e}", "定时任务")

    while True:
        try:
            poll_interval = await _get_poll_interval()
            await asyncio.sleep(poll_interval)
            expired_messages = await message_queue_manager.process_expired()
            if expired_messages:
                await asyncio.gather(*[_handle_one(m) for m in expired_messages])
                terminal.info(f"处理了 {len(expired_messages)} 个过期消息队列", "定时任务")
        except Exception as e:
            terminal.error(f"处理过期队列失败: {e}", "定时任务")
