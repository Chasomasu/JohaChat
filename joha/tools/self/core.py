"""自写工具核心逻辑 —— 按定义生成标准工具文件并注册，以及只读自省工具"""
import ast
import json
import os
import shutil
import tempfile
import textwrap

from joha.runtime.runtime_info import get_runtime_info
from joha.runtime.tool_registry import get_tool_registry
from joha.tools.base import ToolPolicy, ToolResult

# 标准工具根目录：joha/tools/（本文件在 joha/tools/self/ 下，向上两级）
TOOLS_ROOT = os.path.normpath(os.path.join(os.path.dirname(__file__), "..", "..", "tools"))


def _safe_name(name: str) -> str:
    name = (name or "").strip()
    if not name:
        raise ValueError("工具名不能为空")
    if not all(ch.isalnum() or ch in {"-", "_"} for ch in name):
        raise ValueError("工具名仅支持英文、数字、下划线、横线")
    return name


def _validate_handler_syntax(handler_code: str) -> None:
    tree = ast.parse(handler_code)
    funcs = [n for n in tree.body if isinstance(n, ast.FunctionDef)]
    if len(funcs) != 1:
        raise ValueError("handler_code 必须只包含 1 个函数定义")
    if funcs[0].name != "execute":
        raise ValueError("handler_code 的函数名必须为 execute")


def _current_tools_root() -> str:
    """当前生效的工具根目录（默认 TOOLS_ROOT；测试可 monkeypatch）。"""
    return TOOLS_ROOT


def create_tool(arguments: dict) -> ToolResult:
    """根据给定定义生成一个新工具文件并注册。"""
    try:
        name = _safe_name(str(arguments.get("name", "")))
        description = str(arguments.get("description", "")).strip() or name
        parameters = arguments.get("parameters") or {"type": "object", "properties": {}}
        handler_code = str(arguments.get("handler_code", "")).strip()
        category = str(arguments.get("category", "general")).strip() or "general"
        aliases = arguments.get("aliases") or []
        enabled = bool(arguments.get("enabled", True))

        if not handler_code:
            return ToolResult(False, "缺少 handler_code", error_code="BAD_ARGS")
        _validate_handler_syntax(handler_code)
        if not isinstance(parameters, dict):
            raise ValueError("parameters 必须是 JSON 对象")
        if not isinstance(aliases, list) or not all(isinstance(alias, str) for alias in aliases):
            raise ValueError("aliases 必须是字符串数组")
    except (SyntaxError, ValueError) as exc:
        return ToolResult(False, f"工具定义非法: {exc}", error_code="BAD_ARGS")

    tools_root = _current_tools_root()
    tool_dir = os.path.join(tools_root, name)
    tool_file = os.path.join(tool_dir, "tool.py")

    if not os.path.isdir(tools_root):
        return ToolResult(False, f"tools 目录不存在: {tools_root}", error_code="NOT_FOUND")

    if os.path.exists(tool_dir):
        return ToolResult(False, f"工具已存在: {name}", error_code="ALREADY_EXISTS")

    # 先对静态骨架做 dedent，再插入 handler_code ——
    # 若直接把多行 handler_code 塞进模板，其行首缩进会破坏 dedent 的公共前缀计算
    content = textwrap.dedent(f"""\
        '''
        自写工具：{name}
        由 add_tool 自动生成
        '''
        import json
        from typing import Any

        from joha.tools.base import Tool, ToolPolicy, ToolResult


        @@HANDLER_CODE@@


        tool = Tool(
            name="{name}",
            description={description!r},
            parameters={parameters!r},
            handler=execute,
            policy=ToolPolicy(),
            category="{category}",
            aliases={aliases!r},
            enabled={enabled!r},
        )

        TOOLS = [tool]
    """).replace("@@HANDLER_CODE@@", handler_code)

    temp_dir = tempfile.mkdtemp(prefix=f".{name}-", dir=tools_root)
    temp_file = os.path.join(temp_dir, "tool.py")
    try:
        with open(temp_file, "w", encoding="utf-8") as f:
            f.write(content)
        # 写入前先编译，确保不会留下无法导入的工具目录。
        compile(content, temp_file, "exec")
        os.replace(temp_dir, tool_dir)
    except Exception as exc:
        shutil.rmtree(temp_dir, ignore_errors=True)
        return ToolResult(False, f"工具文件校验或写入失败: {exc}", error_code="WRITE_FAILED")

    try:
        from joha.runtime.tool_registry import get_tool_registry
        registry = get_tool_registry()
        if registry.get_tool(name):
            registry.unregister_tool(name)
        registry.auto_discover()
    except Exception as exc:  # pragma: no cover - 自动注册失败不阻断写入
        return ToolResult(
            True,
            f"已生成工具文件，但自动注册失败: {exc}",
            data={"name": name, "path": tool_file, "category": category, "register_error": str(exc)},
        )

    return ToolResult(
        True,
        f"已生成并注册工具：{name}",
        data={"name": name, "path": tool_file, "category": category},
    )


def query_runtime_info() -> ToolResult:
    """返回运行时信息快照（人格、工具、配置状态），只读。"""
    return ToolResult(True, json.dumps(get_runtime_info(), ensure_ascii=False, indent=2))


def query_tool_list() -> ToolResult:
    """返回当前已启用工具的名称列表，只读。

    与 ``get_tool_descriptions`` 保持一致，只暴露配置允许且已启用的工具，
    否则 AI 会去调用被禁用的工具而必然失败。
    """
    registry = get_tool_registry()
    tools = sorted(registry.get_all_tools())
    return ToolResult(True, json.dumps(tools, ensure_ascii=False, indent=2))


def query_tool_info(name: str) -> ToolResult:
    """返回指定工具的完整元数据（描述/参数/权限策略/别名），只读。"""
    registry = get_tool_registry()
    tool = registry.get_tool(name)
    if tool is None:
        tool = next(
            (t for t in registry.get_all_tools().values() if name in t.aliases),
            None,
        )
    if tool is None:
        return ToolResult(False, f"工具不存在：{name}", error_code="NOT_FOUND")
    policy = tool.policy or ToolPolicy()
    info = {
        "name": tool.name,
        "description": tool.description,
        "category": tool.category,
        "aliases": tool.aliases,
        "enabled": tool.enabled,
        "parameters": tool.parameters,
        "policy": {
            "requires_user_id": policy.requires_user_id,
            "filesystem_read": policy.filesystem_read,
            "filesystem_write": policy.filesystem_write,
            "network_access": policy.network_access,
            "browser_access": policy.browser_access,
            "ai_model_access": policy.ai_model_access,
            "side_effect": policy.side_effect,
        },
    }
    return ToolResult(True, json.dumps(info, ensure_ascii=False, indent=2))
