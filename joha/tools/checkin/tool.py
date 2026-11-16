"""
checkin —— 注册与路由层
逻辑实现见 joha.tools.checkin.core（调用 OneBot 原生群签到 set_group_sign）
"""
from joha.tools.base import Tool, ToolPolicy, ToolResult
from joha.tools.checkin.core import do_group_sign

TOOL_META = {
    "name": "checkin",
    "description": (
        "QQ 群原生打卡（系统群签到，非机器人自建统计）。"
        "action=sign 由机器人账号在本群完成打卡；action=card 在本群发送打卡卡片。"
        "打卡状态由 QQ 群签到系统维护，需要群已开启群签到功能。"
    ),
    "category": "general",
    "aliases": ["打卡", "签到", "qiandao", "groupsign"],
    "parameters": {
        "type": "object",
        "properties": {
            "action": {
                "type": "string",
                "enum": ["sign", "card"],
                "description": "打卡方式：sign 直接打卡（默认）、card 发送打卡卡片",
                "default": "sign",
            },
        },
        "additionalProperties": False,
    },
}


async def execute(action: str = "sign", args: str = "",
                  group_id: str = "", **_kw) -> ToolResult:
    """分发请求到核心实现。"""
    raw = (args or "").strip().lower()
    if raw and not action:
        action = raw
    # 兼容中文动作词 / 卡片
    action = {"打卡": "sign", "签到": "sign", "卡片": "card"}.get(action, action)
    return await do_group_sign(action=action or "sign", group_id=group_id)


checkin_tool = Tool(
    name=TOOL_META["name"],
    description=TOOL_META["description"],
    parameters=TOOL_META["parameters"],
    handler=execute,
    policy=ToolPolicy(
        requires_group_id=True,
        side_effect=True,
    ),
    category=TOOL_META["category"],
    aliases=TOOL_META["aliases"],
)

TOOLS = [checkin_tool]
TOOL_META = TOOL_META
