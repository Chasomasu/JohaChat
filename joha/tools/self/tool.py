"""
自写工具入口 —— add_tool（注册与路由层，逻辑见 core.py）

允许马苏按给定定义，现场生成一个新工具并注册到工具系统。
约定：
- 只写入一个标准工具文件：joha/tools/<name>/tool.py
- handler 必须是单个函数代码字符串
- 仅具备文件写入权限时可用
"""
from __future__ import annotations

from typing import Any

from joha.tools.base import Tool, ToolPolicy, ToolResult

from .core import create_tool, query_runtime_info, query_tool_info, query_tool_list


def execute_add_tool(args: str = "", **kwargs: Any) -> ToolResult:
    """根据给定定义生成一个新工具文件并注册。"""
    arguments = kwargs.get("arguments") or {}
    if isinstance(arguments, str):
        try:
            arguments = __import__("json").loads(arguments)
        except Exception:
            arguments = {}
    if not arguments:
        # LLM function calling 路径：参数平铺在 kwargs 里（dispatch_tool 展开 arguments 传入）
        arguments = {
            k: kwargs[k]
            for k in ("name", "description", "parameters", "handler_code",
                      "category", "aliases", "enabled")
            if k in kwargs
        }
    return create_tool(arguments)


add_tool_tool = Tool(
    name="add_tool",
    description=(
        "按给定定义生成一个标准工具文件并注册。"
        "必须提供 name/description/parameters/handler_code，其中 handler_code 必须只包含名为 execute 的单个函数。"
    ),
    parameters={
        "type": "object",
        "properties": {
            "name": {"type": "string", "description": "英文工具名"},
            "description": {"type": "string", "description": "工具说明"},
            "parameters": {"type": "object", "description": "JSON Schema 参数定义"},
            "handler_code": {"type": "string", "description": "单个 execute 函数的代码字符串"},
            "category": {"type": "string", "description": "分类"},
            "aliases": {"type": "array", "items": {"type": "string"}},
            "enabled": {"type": "boolean"},
        },
        "required": ["name", "handler_code"],
        "additionalProperties": False,
    },
    handler=execute_add_tool,
    policy=ToolPolicy(
        admin_only=True,
        filesystem_write=True,
        side_effect=True,
    ),
    category="system",
    aliases=["create_tool", "new_tool"],
)

TOOLS = [
    add_tool_tool,
    Tool(
        name="runtime_info",
        description="查询运行时信息快照（当前人格、已启用工具、配置状态等）",
        parameters={"type": "object", "properties": {}, "additionalProperties": False},
        handler=lambda **kw: query_runtime_info(),
        policy=ToolPolicy(),
        category="system",
        aliases=["运行状态", "状态"],
    ),
    Tool(
        name="list_tools",
        description="列出当前已启用的工具名称",
        parameters={"type": "object", "properties": {}, "additionalProperties": False},
        handler=lambda **kw: query_tool_list(),
        policy=ToolPolicy(),
        category="system",
        aliases=["工具列表"],
    ),
    Tool(
        name="tool_info",
        description="查询指定工具的详细元数据（描述/参数/权限策略/别名）",
        parameters={
            "type": "object",
            "properties": {"name": {"type": "string", "description": "工具名称或别名"}},
            "required": ["name"],
            "additionalProperties": False,
        },
        handler=lambda name, **kw: query_tool_info(name),
        policy=ToolPolicy(),
        category="system",
        aliases=["工具详情"],
    ),
]
