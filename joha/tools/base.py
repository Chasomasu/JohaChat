"""
工具基础模型
统一 Tool / ToolResult / ToolPolicy，避免各工具自行拼参数和返回值。
"""
from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any


@dataclass
class ToolResult:
    """工具统一返回结果"""

    ok: bool
    content: str
    data: Any = None
    error_code: str | None = None
    artifacts: list[str] = field(default_factory=list)

    def __str__(self) -> str:
        return self.content


@dataclass
class ToolPolicy:
    """工具策略元数据"""

    requires_user_id: bool = False
    requires_group_id: bool = False
    admin_only: bool = False
    cooldown_seconds: int | None = None
    side_effect: bool = False
    network_access: bool = False
    browser_access: bool = False
    subprocess_access: bool = False
    filesystem_read: bool = False
    filesystem_write: bool = False
    ai_model_access: bool = False


@dataclass
class Tool:
    """标准工具定义"""

    name: str
    description: str
    parameters: dict[str, Any]
    handler: Callable[..., ToolResult | Awaitable[ToolResult] | str | Awaitable[str]]
    policy: ToolPolicy | None = None
    category: str = "general"
    aliases: list[str] = field(default_factory=list)
    enabled: bool = True
