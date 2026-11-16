"""群分析工具 — 注册与路由层（逻辑见 core.py）"""
from joha.tools.base import Tool, ToolPolicy, ToolResult

from .core import run_group_summary, run_wordcloud


def execute_wordcloud(args: str = "", group_id: str = None, user_id: str = None, limit: int = None) -> ToolResult:
    """生成群词云图片（路由到 core）"""
    return run_wordcloud(args=args, group_id=group_id, limit=limit)


def execute_group_summary(args: str = "", group_id: str = None, user_id: str = None, limit: int = None) -> ToolResult:
    """AI 生成群聊总结（路由到 core）"""
    return run_group_summary(args=args, group_id=group_id, limit=limit)


wordcloud_tool = Tool(
    name="wordcloud",
    description="根据本群历史消息生成词云图片，可选参数为消息条数上限",
    parameters={
        "type": "object",
        "properties": {
            "limit": {
                "type": "integer",
                "description": "参与统计的最近消息条数，0 表示全部",
                "default": 0,
            }
        },
        "additionalProperties": False,
    },
    handler=execute_wordcloud,
    policy=ToolPolicy(requires_group_id=True, filesystem_write=True, ai_model_access=True),
    category="analysis",
    aliases=["wc"],
)
summary_tool = Tool(
    name="group_summary",
    description="用 AI 总结本群近期聊天话题与氛围，可选参数为消息条数上限",
    parameters={
        "type": "object",
        "properties": {
            "limit": {
                "type": "integer",
                "description": "参与总结的最近消息条数",
                "default": 200,
            }
        },
        "additionalProperties": False,
    },
    handler=execute_group_summary,
    policy=ToolPolicy(requires_group_id=True, filesystem_read=True, ai_model_access=True),
    category="analysis",
    aliases=["summary"],
)

# 兼容旧 TOOLS 列表与单工具约定
TOOLS = [wordcloud_tool, summary_tool]
TOOL_META = {
    "name": "wordcloud",
    "description": "根据本群历史消息生成词云图片，可选参数为消息条数上限",
    "category": "analysis",
    "aliases": ["wc"],
    "parameters": {},
}


def _legacy(fn):
    def _runner(*args, **kwargs):
        result = fn(*args, **kwargs)
        return result.content if isinstance(result, ToolResult) else str(result)
    return _runner


execute_wordcloud = _legacy(execute_wordcloud)
execute_group_summary = _legacy(execute_group_summary)
execute = _legacy(execute_wordcloud)
