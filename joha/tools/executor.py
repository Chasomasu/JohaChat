"""
统一工具执行器
负责参数校验、权限、超时、并发控制、结果截断和日志。
"""
from __future__ import annotations

import asyncio
import inspect
import time
from dataclasses import dataclass
from typing import Any

from joha.config.logger import tprint
from joha.tools.base import ToolPolicy, ToolResult

try:
    from jsonschema import ValidationError, validate
    _HAS_JSONSCHEMA = True
except ImportError:  # pragma: no cover
    _HAS_JSONSCHEMA = False


@dataclass
class ExecuteContext:
    tool_name: str
    arguments: dict[str, Any]
    tool_context: Any  # ToolContext
    timeout: float = 30.0
    idempotency_key: str | None = None
    command_arg: str | None = None


class ToolExecutor:
    """统一工具执行器。"""

    def __init__(self, tool_registry: Any):
        self._registry = tool_registry
        self._cooldowns: dict[str, float] = {}
        self._idempotency_results: dict[str, ToolResult] = {}
        self._idempotency_locks: dict[str, asyncio.Lock] = {}
        self._side_effect_locks: dict[str, asyncio.Lock] = {}

    async def execute(self, ctx: ExecuteContext) -> ToolResult:
        tool = self._registry.get_tool(ctx.tool_name)
        if tool is None:
            return ToolResult(False, "工具不存在", error_code="NOT_FOUND")

        policy = getattr(tool, "policy", None) or ToolPolicy()
        if not ctx.tool_context.can_use_tool(tool):
            return ToolResult(False, "当前会话无权使用该工具", error_code="FORBIDDEN")

        arguments = dict(ctx.arguments or {})
        try:
            if ctx.command_arg is None and _HAS_JSONSCHEMA and getattr(tool, "parameters", None):
                validate(instance=arguments, schema=tool.parameters)
        except ValidationError as e:
            return ToolResult(False, f"参数错误：{e.message}", error_code="BAD_ARGS")

        if ctx.idempotency_key:
            cached = self._idempotency_results.get(ctx.idempotency_key)
            if cached is not None:
                return cached
            lock = self._idempotency_locks.setdefault(ctx.idempotency_key, asyncio.Lock())
            async with lock:
                cached = self._idempotency_results.get(ctx.idempotency_key)
                if cached is not None:
                    return cached
                result = await self._execute_tool(ctx, tool, policy, arguments)
                self._idempotency_results[ctx.idempotency_key] = result
                return result

        return await self._execute_tool(ctx, tool, policy, arguments)

    async def _execute_tool(
        self,
        ctx: ExecuteContext,
        tool: Any,
        policy: ToolPolicy,
        arguments: dict[str, Any],
    ) -> ToolResult:
        if policy.side_effect:
            lock = self._side_effect_locks.setdefault(ctx.tool_name, asyncio.Lock())
            async with lock:
                return await self._invoke(ctx, tool, policy, arguments)
        return await self._invoke(ctx, tool, policy, arguments)

    async def _invoke(
        self,
        ctx: ExecuteContext,
        tool: Any,
        policy: ToolPolicy,
        arguments: dict[str, Any],
    ) -> ToolResult:
        cooldown_key = f"{ctx.tool_context.user_id}:{ctx.tool_name}"
        if policy.cooldown_seconds:
            last = self._cooldowns.get(cooldown_key, 0.0)
            remaining = policy.cooldown_seconds - (time.time() - last)
            if remaining > 0:
                return ToolResult(False, f"冷却中，请等待 {int(remaining)} 秒后再试", error_code="COOLDOWN")

        handler = getattr(tool, "handler", None)
        if handler is None:
            return ToolResult(False, "工具未实现", error_code="INTERNAL_ERROR")

        sig = _inspect_handler(handler)
        var_kw = _handler_accepts_var_kw(handler)
        call_kwargs = dict(arguments)
        # **kw 型 handler（如 lambda user_id="", **kw）约定通过 kw.get() 取
        # user_id/group_id/images，因此除显式形参外也要传给 **kw
        if ("user_id" in sig or var_kw) and ctx.tool_context.user_id and "user_id" not in arguments:
            call_kwargs["user_id"] = ctx.tool_context.user_id
        if ("group_id" in sig or var_kw) and ctx.tool_context.group_id is not None:
            call_kwargs["group_id"] = str(ctx.tool_context.group_id)
        if ("images" in sig or var_kw) and ctx.tool_context.images:
            call_kwargs["images"] = ctx.tool_context.images

        call_args = ()
        if ctx.command_arg is not None:
            try:
                params = list(inspect.signature(handler).parameters.values())
            except (TypeError, ValueError):
                params = []
            if params and params[0].name != "user_id" and params[0].kind in (
                inspect.Parameter.POSITIONAL_ONLY,
                inspect.Parameter.POSITIONAL_OR_KEYWORD,
            ):
                call_args = (ctx.command_arg.strip(),)

        try:
            if asyncio.iscoroutinefunction(handler):
                call = handler(*call_args, **call_kwargs)
            else:
                call = asyncio.to_thread(handler, *call_args, **call_kwargs)
            raw_result = await asyncio.wait_for(call, timeout=ctx.timeout)
        except asyncio.TimeoutError:
            tprint("warning", f"[ToolExecutor] {ctx.tool_name} 超时 ({ctx.timeout}s)")
            return ToolResult(False, f"工具执行超时（{ctx.timeout}秒）", error_code="TIMEOUT")
        except asyncio.CancelledError:
            tprint("warning", f"[ToolExecutor] {ctx.tool_name} 被取消")
            return ToolResult(False, "工具执行被中断", error_code="CANCELLED")
        except Exception as exc:  # noqa: BLE001
            tprint("error", f"[ToolExecutor] {ctx.tool_name} 失败: {exc}", exc_info=True)
            return ToolResult(False, "工具执行失败", error_code="INTERNAL_ERROR")

        result = _normalize_result(raw_result)
        if result.ok and policy.cooldown_seconds:
            self._cooldowns[cooldown_key] = time.time()
        return _truncate_result(result)


def _inspect_handler(handler: Any) -> list[str]:
    try:
        import inspect
        return list(inspect.signature(handler).parameters.keys())
    except Exception:  # pragma: no cover
        return []


def _handler_accepts_var_kw(handler: Any) -> bool:
    """handler 是否带 **kw"""
    try:
        import inspect
        return any(
            p.kind is inspect.Parameter.VAR_KEYWORD
            for p in inspect.signature(handler).parameters.values()
        )
    except Exception:  # pragma: no cover
        return False


def _normalize_result(result: Any) -> ToolResult:
    if isinstance(result, ToolResult):
        return result
    if isinstance(result, str):
        return ToolResult(True, result)
    return ToolResult(True, str(result))


def _truncate_result(result: ToolResult, limit: int = 4000) -> ToolResult:
    if len(result.content) > limit:
        result.content = result.content[: limit - 20] + "\n...[结果已截断]"
    return result
