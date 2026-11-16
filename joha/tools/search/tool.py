"""
高级搜索工具 - 注册与分发层
逻辑实现见 joha.tools.search.core（SearchTool / summarize_with_ai）
"""
from joha.tools.base import Tool, ToolPolicy, ToolResult
from joha.tools.search.core import SearchTool

SEARCH_TOOL_META = {
    "name": "search",
    "description": "使用多种方式搜索实时信息并智能总结（API快速搜索/浏览器提取+AI总结）",
    "category": "web",
    "aliases": ["s", "sr", "search_real"],
    "parameters": {
        "type": "object",
        "properties": {
            "query": {
                "type": "string",
                "description": "搜索关键词",
            },
            "mode": {
                "type": "string",
                "description": "搜索模式：api(默认，快速)/browser(浏览器提取+AI总结)",
                "default": "api",
            },
        },
        "required": ["query"],
        "additionalProperties": False,
    },
}


def execute(query: str, mode: str = "api") -> ToolResult:
    """分发搜索请求到核心实现。"""
    query = query.strip()
    mode = mode.strip().lower()
    if not query:
        return ToolResult(False, "搜索关键词不能为空", error_code="BAD_ARGS")
    if mode not in {"api", "browser"}:
        return ToolResult(False, f"不支持的搜索模式: {mode}", error_code="BAD_ARGS")

    try:
        tool = SearchTool()
        if mode == "api":
            content = tool.api_search(query)
        else:
            content = tool.browser_search_with_ai_summary(query)
        return ToolResult(True, content)
    except Exception as exc:  # noqa: BLE001
        return ToolResult(False, f"搜索失败: {exc}", error_code="SEARCH_FAILED")


search_tool = Tool(
    name="search",
    description=SEARCH_TOOL_META["description"],
    parameters=SEARCH_TOOL_META["parameters"],
    handler=execute,
    policy=ToolPolicy(
        network_access=True,
        browser_access=True,
        ai_model_access=True,
        side_effect=False,
    ),
    category=SEARCH_TOOL_META["category"],
    aliases=SEARCH_TOOL_META["aliases"],
)

# 元数据导出（纯信息，注册统一走 search_tool 对象）
TOOL_META = SEARCH_TOOL_META
