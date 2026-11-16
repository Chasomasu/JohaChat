"""
群打卡核心逻辑 —— 调用 NapCat/OneBot 系统原生群签到（set_group_sign）

不自建任何打卡状态：打卡由 QQ 群原生签到系统维护，
机器人通过协议端 API 替群完成打卡 / 发送打卡卡片。
"""
from __future__ import annotations

from joha.tools.base import ToolResult

# 打卡动作 → OneBot action 映射
ACTIONS = {
    "sign": ("set_group_sign", "✅ 已在本群完成打卡（QQ 原生群签到）"),
    "card": ("send_group_sign", "✅ 已发送本群打卡卡片"),
}


async def do_group_sign(action: str = "sign", group_id: str = "") -> ToolResult:
    """执行系统群打卡（异步，运行在适配器事件循环内）。

    Args:
        action: sign=直接打卡；card=发送打卡卡片
        group_id: 目标群号（空则取当前上下文群）
    """
    action = (action or "sign").strip().lower()
    if action not in ACTIONS:
        return ToolResult(False, f"❌ 未知打卡方式：{action}（支持 sign / card）",
                          error_code="INVALID_ACTION")
    api_action, success_text = ACTIONS[action]

    if not group_id:
        return ToolResult(False, "❌ 群打卡只能在群聊中使用", error_code="NO_GROUP")

    from joha.runtime.runtime_context import get_bot_api

    api = get_bot_api()
    if api is None:
        return ToolResult(False, "❌ 协议端尚未就绪，稍后再试", error_code="NOT_READY")

    try:
        gid = int(group_id)
    except (TypeError, ValueError):
        return ToolResult(False, f"❌ 群号格式无效：{group_id}", error_code="BAD_GROUP")

    try:
        await api.call(api_action, {"group_id": gid})
        return ToolResult(True, f"{success_text}\n📅 群号：{gid}")
    except Exception as exc:  # noqa: BLE001
        # 群未开启原生签到等功能时协议端会返回业务错误
        return ToolResult(False, f"❌ 群打卡失败：{exc}", error_code="API_ERROR")
