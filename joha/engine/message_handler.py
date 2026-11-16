"""
消息处理器 —— 职责收窄为：

1. 从 GroupMessageEvent 提取文本和图片
2. 记录群组状态
3. 处理斜杠命令（系统命令 + 工具调度）
4. 提取 @/回复/纯图片等元信息
5. 加入消息队列（智能合并）
6. 队列结果交给 Pipeline 处理
7. 发送回复 + 随机表情包
"""
from __future__ import annotations

import asyncio
import os
import random
import re

from joha.config.logger import tprint
from joha.config.paths import PICTURES_DIR
from joha.commands import command_handler, is_admin, normalize_fallback_command
from joha.messaging.image_utils import extract_images_from_message
from joha.messaging.message_queue import message_queue_manager
from joha.runtime.runtime_context import runtime_context
from joha.engine.service import message_engine
from joha.runtime.tool_registry import get_tool_registry
from joha.decision.group_state import group_state_manager
from joha.utils.terminal import terminal


def _get_random_tupi() -> str | None:
    """从统一资源目录动态选择图片，支持运行时新增资源。"""
    if not os.path.isdir(PICTURES_DIR):
        return None
    images = [
        f for f in os.listdir(PICTURES_DIR)
        if f.lower().endswith((".jpg", ".jpeg", ".png", ".gif", ".webp"))
    ]
    if not images:
        return None
    return os.path.join(PICTURES_DIR, random.choice(images))


def _should_quote_reply(text: str, is_at_bot: bool, reply_to_bot: bool, group_id: str) -> bool:
    """发群消息时是否使用「引用回复」。

    只在这条消息本来就是冲机器人来的（@、引用、命令、句首叫名字），
    或机器人刚说完、用户在说「继续」时才引用；其它情况正常发消息。
    """
    from joha.decision.reply_decision import is_addressed_to_bot, is_continuation_text

    if is_addressed_to_bot(
        text, is_at_bot=is_at_bot, reply_to_bot=reply_to_bot, group_id=group_id,
    ):
        return True
    try:
        if group_state_manager.get(group_id).last_msg_from_bot and is_continuation_text(text):
            return True
    except Exception as e:  # noqa: BLE001 - 状态缺失时按不引用处理
        tprint("debug", f"[消息处理] 判断引用失败: {e}")
    return False


class MessageHandler:
    """
    消息处理器 —— 提取 → 路由 → 队列 → Pipeline → 发送
    """

    @staticmethod
    async def process_group_message(event, bot_api):
        """处理群消息"""

        # ── 1. 提取消息内容 ──
        actual_message = event.message.plain_text
        userid = event.user_id
        group_id = str(event.group_id)
        image_urls = await extract_images_from_message(event, bot_api)
        terminal.debug(f"提取图片: 用户{userid} 群{group_id} 图片数={len(image_urls)}", "vl-llm")

        if not actual_message and not image_urls:
            return

        # ── 2. 记录群消息到状态追踪器 ──
        terminal.group_message(group_id, "用户", userid, actual_message or "[图片]")
        group_state_manager.record_message(
            group_id=group_id, user_id=str(userid),
            text=actual_message or "[图片]", is_bot=False,
        )

        # ── 3. 处理斜杠命令（短路，不入队列 / Pipeline）──
        fallback_command = normalize_fallback_command(actual_message)
        if fallback_command:
            handled = await command_handler.handle_command(
                fallback_command, str(userid), event.group_id, bot_api,
                reply_message_id=event.message_id,
            )
            if handled is not None:
                return  # 系统命令已发送回复

            # 未处理 + 归一化为 / 命令 → 工具调度
            # 覆盖：/wordcloud，以及「词云」「群总结」等自然语言入口
            if fallback_command.startswith("/"):
                parts = fallback_command.split(" ", 1)
                cmd = parts[0].lower()
                args = parts[1].strip() if len(parts) > 1 else ""
                tool_response = await get_tool_registry().dispatch(
                    cmd, args, user_id=str(userid), images=image_urls or [],
                    group_id=str(event.group_id),
                )
                if tool_response:
                    await _send_tool_response(bot_api, event, tool_response)
                    return
                # 仅对显式 / 命令提示未知；无斜杠别名失败则静默
                if actual_message.startswith("/") and is_admin(str(userid)):
                    await bot_api.send_group_message(
                        group_id=int(event.group_id),
                        message=f"❌ 未知命令: {cmd}\n使用 /帮助 查看可用命令",
                        reply_message_id=event.message_id,
                    )
                return

        # ── 3.5 中文关键词匹配（工具别名） ──
        if actual_message and not actual_message.startswith("/"):
            text = actual_message.strip()
            tool_response = await get_tool_registry().dispatch(
                text, "", user_id=str(userid), images=image_urls or [],
                group_id=str(event.group_id),
            )
            if tool_response:
                await _send_tool_response(bot_api, event, tool_response)
                return

        # ── 4. 提取元数据 ──
        is_at_bot = (event.at_user_ids and runtime_context.bot_uin in event.at_user_ids) or False
        reply_to_bot = False
        if event.reply_message_id is not None:
            if event.reply_sender_user_id:
                reply_to_bot = event.reply_sender_user_id == runtime_context.bot_uin
            else:
                try:
                    reply_msg = await bot_api.get_message(event.reply_message_id)
                    if isinstance(reply_msg, dict):
                        sender_id = reply_msg.get("sender", {}).get("user_id", 0)
                        reply_to_bot = int(sender_id) == runtime_context.bot_uin
                except Exception as e:
                    tprint("debug", f"[消息处理] 获取被回复消息失败，按非回复机器人处理: {e}")

        is_pure_sticker_or_image = len(image_urls) > 0 and not actual_message

        # ── 5. 加入消息队列 ──
        merged_msg = await message_queue_manager.add_message(
            user_id=str(userid),
            group_id=group_id,
            message=actual_message,
            images=image_urls,
            is_at_bot=is_at_bot,
            reply_to_bot=reply_to_bot,
            is_pure_sticker_or_image=is_pure_sticker_or_image,
        )
        if not merged_msg:
            return  # 等待更多消息

        # ── 6. Pipeline 处理合并消息 ──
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
                ),
                timeout=90.0,
            )
        except asyncio.TimeoutError:
            tprint("warning", f"[消息处理] 超时: 群{group_id} 用户{merged_msg.user_id}")
            return
        except Exception as e:
            tprint("error", f"[消息处理] 异常: {e}")
            return

        # ── 7. 并发发送回复（带 return_exceptions）──
        # 只有「专门回这条消息」时才引用；正常插话不引用
        quote_id = None
        if _should_quote_reply(actual_message, is_at_bot, reply_to_bot, group_id):
            quote_id = event.message_id

        async def _send_one(response: str) -> None:
            await bot_api.send_group_message(
                group_id=int(event.group_id),
                message=response,
                reply_message_id=quote_id,
            )
            terminal.bot_reply(group_id, response[:100])
            group_state_manager.record_bot_reply(group_id=group_id, text=response)

            tupi_img = _get_random_tupi()
            if tupi_img:
                await bot_api.send_group_message(
                    group_id=int(event.group_id), image_path=tupi_img,
                )

        if responses:
            results = await asyncio.gather(
                *[_send_one(r) for r in responses],
                return_exceptions=True,
            )
            for i, r in enumerate(results):
                if isinstance(r, Exception):
                    tprint("error", f"发送第{i}条回复失败: {r}")


async def _send_tool_response(bot_api, event, tool_response: str):
    """发送工具回复（可能含截图路径或文件）"""
    # 文件发送标记：📎FILE:绝对路径
    file_match = re.search(r"📎FILE:(.+)", tool_response)
    if file_match:
        file_path = file_match.group(1).strip()
        # 先发送文本部分（去掉标记行）
        text_part = tool_response.replace(file_match.group(0), "").strip()
        if text_part:
            await bot_api.send_group_message(
                group_id=int(event.group_id),
                message=text_part,
                reply_message_id=event.message_id,
            )
        # 发送文件
        from joha.adapter.transport.segment import MessageSegment
        await bot_api.send_group_message_segments(
            group_id=int(event.group_id),
            segments=[MessageSegment.file(file_path)],
            reply_message_id=event.message_id,
        )
        return

    screenshot_match = re.search(r"📁(?:\s*文件路径:)?\s*(.+\.png)", tool_response)
    if screenshot_match:
        screenshot_path = screenshot_match.group(1).strip()
        await bot_api.send_group_message(
            group_id=int(event.group_id),
            message=tool_response,
            image_path=screenshot_path,
            reply_message_id=event.message_id,
        )
    else:
        await bot_api.send_group_message(
            group_id=int(event.group_id),
            message=tool_response,
            reply_message_id=event.message_id,
        )


message_handler = MessageHandler()
