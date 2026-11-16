"""Token 用量统计工具 - 注册与路由层（逻辑见 core.py）"""
from joha.tools.base import Tool, ToolPolicy, ToolResult
from joha.tools.token_stats.core import MAX_DAYS, run_token_stats

TOKEN_STATS_TOOL_META = {
    "name": "token_stats",
    "description": (
        "统计 Joha 本体的 LLM token 用量（来自本地网关账本）：调用次数、"
        "输入/输出/合计 token、按模型分布。可选参数为统计天数（默认 1 天即今天），"
        "填 all 表示统计全部留存数据。"
    ),
    "category": "analysis",
    "aliases": ["tokenstat", "tokens", "用量"],
    "parameters": {
        "type": "object",
        "properties": {
            "days": {
                "type": "integer",
                "description": "统计最近多少天的用量，0 表示全部留存数据",
                "minimum": 0,
                "maximum": MAX_DAYS,
                "default": 1,
            }
        },
        "additionalProperties": False,
    },
}


def execute(args: str = "", days: int = None, **_kw) -> ToolResult:
    """查询 Joha 的 token 用量统计。

    Args:
        args: 命令路径传入的文本参数（天数或 all）
        days: 模型路径传入的结构化参数，优先于 args
    """
    arg = (args or "").strip()
    if days is not None:
        days = int(days)
        arg = "all" if days <= 0 else str(min(days, MAX_DAYS))
    return run_token_stats(args=arg)


token_stats_tool = Tool(
    name=TOKEN_STATS_TOOL_META["name"],
    description=TOKEN_STATS_TOOL_META["description"],
    parameters=TOKEN_STATS_TOOL_META["parameters"],
    handler=execute,
    policy=ToolPolicy(filesystem_read=True),
    category=TOKEN_STATS_TOOL_META["category"],
    aliases=TOKEN_STATS_TOOL_META["aliases"],
)

TOOLS = [token_stats_tool]
TOOL_META = TOKEN_STATS_TOOL_META
