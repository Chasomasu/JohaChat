"""
Tool Registry - 工具注册中心
统一管理 joha/tools/ 目录下的所有工具
支持自动发现、注册、调用和元信息管理
"""
import importlib
import json
import os
import re
from collections.abc import Callable
from pathlib import Path
from typing import Any

from joha.config.logger import tprint
from joha.utils.terminal import terminal


def _truncate(text: str, limit: int = 80) -> str:
    text = (text or "").replace("\n", " ").strip()
    return text if len(text) <= limit else text[:limit] + "..."


def _format_caller(user_id: str | None, group_id: str | None) -> str:
    who = f"用户{user_id}" if user_id else "未知用户"
    if group_id:
        who += f" 群{group_id}"
    return who

try:
    from joha.tools.base import Tool
except ImportError:  # pragma: no cover - 兼容缺少统一工具模型的旧版本
    Tool = None  # type: ignore


class ToolRegistry:
    """
    工具注册中心

    功能：
    1. 自动扫描 tools/ 目录
    2. 注册工具及其元信息
    3. 提供统一的调用接口
    4. 支持命令别名和分类管理
    """

    def __init__(self, tools_dir: str = None):
        self.tools_dir = tools_dir or self._get_default_tools_dir()
        self._tools: dict[str, Tool] = {}
        self._command_map: dict[str, str] = {}  # 命令 -> 工具名映射
        self._executor = None

    def _get_executor(self):
        """延迟创建统一执行器，避免模块导入环。"""
        if self._executor is None:
            from joha.tools.executor import ToolExecutor
            self._executor = ToolExecutor(self)
        return self._executor

    @staticmethod
    def _build_tool_context(user_id=None, group_id=None, images=None):
        from joha.runtime.tool_context import ToolContext
        from joha.managers.admin import admin_manager

        uid = str(user_id or "")
        try:
            admin = bool(uid and admin_manager.is_admin(int(uid)))
        except (TypeError, ValueError):
            admin = False
        return ToolContext(
            user_id=uid,
            group_id=str(group_id) if group_id is not None else None,
            message_id="",
            is_private=group_id is None,
            is_owner=False,
            trace_id="",
            is_admin=admin,
            images=list(images or []),
        )

    def _get_default_tools_dir(self) -> str:
        """获取默认 tools 目录路径"""
        return os.path.join(
            os.path.dirname(os.path.dirname(__file__)),
            "tools"
        )

    def register_tool(
        self,
        name: str,
        handler: Callable,
        description: str,
        parameters: dict[str, Any] = None,
        category: str = "general",
        aliases: list[str] = None,
        enabled: bool = True,
        policy: Any = None,
    ):
        """
        注册一个工具

        Args:
            name: 工具名称（唯一标识）
            handler: 处理函数
            description: 工具描述（给 AI 看）
            parameters: 参数 Schema
            category: 工具分类
            aliases: 命令别名列表
            enabled: 是否启用
            policy: 可选策略对象
        """
        tool = Tool(
            name=name,
            description=description,
            handler=handler,
            parameters=parameters or {},
            category=category,
            enabled=enabled,
            aliases=aliases or [],
            policy=policy,
        )
        self._register(tool)

    def register_unified_tool(self, tool: Any):
        """注册标准 Tool 对象。"""
        if Tool is None or not isinstance(tool, Tool):
            raise TypeError("register_unified_tool 需要 Tool 实例")
        self._register(tool)

    def _register(self, tool: Tool) -> None:
        """写入工具并建立命令映射（Tool 为唯一内部存储模型）。"""
        self._validate_tool_name(tool.name)
        for alias in tool.aliases:
            self._validate_tool_name(alias)
        self._tools[tool.name] = tool
        # 主命令 + 小写键
        self._command_map[f"/{tool.name}"] = tool.name
        self._command_map[f"/{tool.name}".lower()] = tool.name
        # 中文工具名也注册不带 / 的版本
        if re.fullmatch(r"[\u4e00-\u9fff\u3400-\u4dbf]+", tool.name):
            self._command_map[tool.name] = tool.name
        for alias in tool.aliases:
            self._command_map[f"/{alias}"] = tool.name
            self._command_map[f"/{alias}".lower()] = tool.name
            # 中文别名也注册不带 / 的版本
            if re.fullmatch(r"[\u4e00-\u9fff\u3400-\u4dbf]+", alias):
                self._command_map[alias] = tool.name
        tprint("info", f"[ToolRegistry] 已注册工具: {tool.name} (类别: {tool.category})")

    @staticmethod
    def _validate_tool_name(name: str) -> None:
        # 允许英文标识符或中文关键词
        if not re.fullmatch(r"[a-zA-Z0-9_-]+", name or ""):
            # 检查是否为纯中文/中文+字母数字
            if not re.fullmatch(r"[\u4e00-\u9fff\u3400-\u4dbf]+[a-zA-Z0-9_-]*", name or ""):
                raise ValueError(f"工具名和别名必须是英文标识符或中文关键词: {name!r}")

    def unregister_tool(self, name: str):
        """注销工具"""
        if name not in self._tools:
            return
        tool = self._tools.pop(name)
        # 清理命令映射：主命令/小写键/中文裸词 + 别名同理，与 _register 对称
        keys = [f"/{tool.name}", f"/{tool.name}".lower(), tool.name]
        for alias in tool.aliases:
            keys += [f"/{alias}", f"/{alias}".lower(), alias]
        for key in keys:
            self._command_map.pop(key, None)
        tprint("info", f"[ToolRegistry] 已注销工具: {name}")

    def get_tool(self, name: str) -> Tool | None:
        """获取工具元信息"""
        return self._tools.get(name)

    def get_all_tools(self) -> dict[str, Tool]:
        """获取配置允许且已启用的工具。"""
        from joha.config.config_manager import config
        enabled = config.get_tool_config("enabled_tools", None)
        disabled_categories = set(config.get_tool_config("disabled_categories", []))
        return {
            name: meta for name, meta in self._tools.items()
            if meta.enabled
            and meta.category not in disabled_categories
            and (enabled is None or name in enabled)
        }

    def get_tool_names(self) -> list[str]:
        """获取所有工具名称列表"""
        return list(self._tools.keys())

    async def dispatch(
        self,
        command: str,
        args: str = "",
        user_id: str = None,
        images: list = None,
        group_id: str = None,
    ) -> str | None:
        """
        调度工具调用。
        同步工具会在线程池执行，避免阻塞事件循环。
        """
        cmd = command.lower().strip()
        tool_name = self._command_map.get(cmd)
        if not tool_name:
            # 中文命令不受 lower 影响，再试一次原样键（兼容大小写混用）
            tool_name = self._command_map.get(command.strip())

        if not tool_name:
            return None

        meta = self._tools.get(tool_name)
        if not meta or not meta.enabled:
            return None
        from joha.config.config_manager import config
        if meta.category in set(config.get_tool_config("disabled_categories", [])):
            return None

        terminal.tool_call(
            tool_name,
            f"[命令] {_format_caller(user_id, group_id)} | {command} {_truncate(args)}".rstrip(),
        )
        try:
            from joha.tools.executor import ExecuteContext
            tool_context = self._build_tool_context(user_id, group_id, images)
            result = await self._get_executor().execute(ExecuteContext(
                tool_name=tool_name,
                arguments={},
                tool_context=tool_context,
                command_arg=args,
            ))
            terminal.tool_result(tool_name, success=result.ok, result_preview=result.content)
            return result.content
        except Exception as e:
            terminal.tool_result(tool_name, success=False)
            tprint("error", f"[ToolRegistry] 工具 {tool_name} 执行失败: {e}")
            return f"❌ 工具执行失败: {str(e)}"

    async def dispatch_tool(
        self,
        name: str,
        arguments: dict[str, Any],
        user_id: str = None,
        images: list = None,
        group_id: str = None,
    ) -> str:
        """
        按名称执行工具（支持 dict 参数）。
        供 LLM function calling 使用。
        """
        meta = self._tools.get(name)
        if not meta or not meta.enabled:
            return f"工具不可用: {name}"
        from joha.config.config_manager import config
        if meta.category in set(config.get_tool_config("disabled_categories", [])):
            return f"工具不可用: {name}"

        terminal.tool_call(
            name,
            f"[模型] {_format_caller(user_id, group_id)} | {_truncate(json.dumps(arguments, ensure_ascii=False))}",
        )
        try:
            from joha.tools.executor import ExecuteContext
            tool_context = self._build_tool_context(user_id, group_id, images)
            result = await self._get_executor().execute(ExecuteContext(
                tool_name=name,
                arguments=arguments,
                tool_context=tool_context,
            ))
            terminal.tool_result(name, success=result.ok, result_preview=result.content)
            return result.content
        except Exception as e:
            terminal.tool_result(name, success=False)
            tprint("error", f"[ToolRegistry] 工具 {name} 执行失败: {e}")
            return f"❌ 工具执行失败: {str(e)}"

    def auto_discover(self):
        """
        自动扫描 tools/ 目录并注册工具

        约定：
        - 每个工具在 tools/<tool_name>/ 子目录中
        - 子目录下需有 tool.py 模块
        - 支持 TOOLS 列表（多工具）或 TOOL_META + execute()（单工具）
        - 也兼容顶层 *_tool.py 文件（旧格式，逐步迁移）
        """
        tools_path = Path(self.tools_dir)
        if not tools_path.exists():
            tprint("warning", f"[ToolRegistry] tools 目录不存在: {self.tools_dir}")
            return

        # 1. 扫描子目录：tools/<name>/tool.py（新格式）
        for subdir in sorted(tools_path.iterdir()):
            if not subdir.is_dir() or subdir.name.startswith("_"):
                continue
            tool_file = subdir / "tool.py"
            if not tool_file.exists():
                continue
            try:
                module_name = f"joha.tools.{subdir.name}.tool"
                self._load_tool_from_module(module_name, subdir.name)
            except Exception as e:
                tprint("error", f"[ToolRegistry] 加载工具 {subdir.name} 失败: {e}")

        # 2. 兼容：扫描顶层 *_tool.py 文件（旧格式）
        for py_file in tools_path.glob("*_tool.py"):
            if py_file.name.startswith("_"):
                continue
            try:
                module_name = f"joha.tools.{py_file.stem}"
                self._load_tool_from_module(module_name, py_file.stem)
            except Exception as e:
                tprint("error", f"[ToolRegistry] 加载工具 {py_file.name} 失败: {e}")

    def _register_from_meta(self, tool_meta: dict[str, Any], handler: Callable, fallback_name: str):
        """根据 meta + handler 注册单个工具"""
        if not callable(handler):
            tprint("warning", f"[ToolRegistry] {fallback_name} handler 不可调用，跳过")
            return
        self.register_tool(
            name=tool_meta.get("name", fallback_name),
            handler=handler,
            description=tool_meta.get("description", ""),
            parameters=tool_meta.get("parameters", {}),
            category=tool_meta.get("category", "general"),
            aliases=tool_meta.get("aliases", []),
            enabled=tool_meta.get("enabled", True),
        )

    def _load_tool_from_module(self, module_name: str, fallback_name: str):
        """从模块加载并注册工具（支持标准 Tool 与旧格式）。"""
        module = importlib.import_module(module_name)
        registered = set()

        def register_unified(candidate: Any):
            if candidate is None or not all(hasattr(candidate, attr) for attr in (
                "name", "description", "parameters", "handler", "policy",
                "category", "aliases", "enabled",
            )) or candidate.name in registered:
                return
            self.register_unified_tool(candidate)
            registered.add(candidate.name)

        # 标准导出优先：tool、任意 *_tool、TOOLS 中的 Tool。
        register_unified(getattr(module, "tool", None))
        for attr_name, candidate in vars(module).items():
            if attr_name.endswith("_tool"):
                register_unified(candidate)

        tools_list = getattr(module, "TOOLS", None)
        if isinstance(tools_list, (list, tuple)):
            for i, item in enumerate(tools_list):
                if not isinstance(item, dict):
                    register_unified(item)
                    continue
                meta = item.get("meta") or item.get("TOOL_META") or {}
                name = meta.get("name") or f"{fallback_name}_{i}"
                if name in registered:
                    continue
                handler = item.get("execute") or item.get("handler")
                self._register_from_meta(meta, handler, name)
                registered.add(name)

        # 最后兼容 TOOL_META + execute；同名标准工具不重复注册。
        tool_meta = getattr(module, "TOOL_META", None)
        handler = getattr(module, "execute", None)
        if isinstance(tool_meta, dict) and callable(handler):
            name = tool_meta.get("name", fallback_name)
            if name not in registered:
                self._register_from_meta(tool_meta, handler, fallback_name)
            return

        if not registered:
            tprint("debug", f"[ToolRegistry] {module_name} 没有可注册工具，跳过")

    def get_tool_descriptions(self) -> str:
        """
        生成工具描述文本（用于注入到 system prompt）

        Returns:
            格式化的工具描述字符串
        """
        lines = ["🔧 可用工具：", "━━━━━━━━━━━━━━"]

        for name, meta in self._tools.items():
            if not meta.enabled:
                continue

            # 构建参数说明，兼容标准 JSON Schema 与旧参数字典。
            params_str = ""
            if meta.parameters:
                schema = meta.parameters
                properties = schema.get("properties") if schema.get("type") == "object" else schema
                required_names = set(schema.get("required", [])) if properties is not schema else set()
                param_parts = []
                for param_name, param_info in properties.items():
                    if not isinstance(param_info, dict):
                        continue
                    is_required = param_name in required_names or param_info.get("required", False)
                    required = "必填" if is_required else "可选"
                    param_type = param_info.get("type", "str")
                    default = f", 默认={param_info.get('default')}" if "default" in param_info else ""
                    param_parts.append(f"{param_name}({param_type}, {required}{default})")
                if param_parts:
                    params_str = f"({', '.join(param_parts)})"

            # 添加主命令和别名
            commands = [f"/{name}"] + [f"/{alias}" for alias in meta.aliases]
            cmd_str = ", ".join(commands)

            lines.append(f"- {cmd_str} {params_str}: {meta.description}")

        lines.append("━━━━━━━━━━━━━━")
        return "\n".join(lines)


def _normalize_result(result: Any) -> str:
    if result is None:
        return ""
    if isinstance(result, str):
        return result
    try:
        from joha.tools.base import ToolResult
        if isinstance(result, ToolResult):
            return result.content
    except Exception:  # pragma: no cover
        pass
    return str(result)


# 全局单例
tool_registry = ToolRegistry()


def get_tool_registry() -> ToolRegistry:
    """获取工具注册中心实例"""
    return tool_registry
