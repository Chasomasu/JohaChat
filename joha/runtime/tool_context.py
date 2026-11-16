"""
ToolContext - 受控上下文
将 QQ Event 适配为框架无关的工具调用上下文，避免工具直接依赖 NapCat/OneBot。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from joha.tools.base import ToolPolicy


@dataclass
class ToolContext:
    user_id: str
    group_id: str | None
    message_id: str
    is_private: bool
    is_owner: bool
    trace_id: str
    is_admin: bool = False
    images: list[str] = field(default_factory=list)
    raw_event: Any = None
    extra: dict[str, Any] = field(default_factory=dict)

    def can_use_tool(self, tool: Any) -> bool:  # tool: Tool
        policy = getattr(tool, "policy", None) or ToolPolicy()
        if policy.admin_only and not self.is_admin:
            return False
        if policy.requires_user_id and not self.user_id:
            return False
        if policy.requires_group_id and not self.group_id:
            return False
        return True


def from_message_context(ctx: Any) -> ToolContext:
    """从现有 MessageContext 构造 ToolContext。"""
    return ToolContext(
        user_id=getattr(ctx, "user_id", ""),
        group_id=getattr(ctx, "group_id", "") or None,
        message_id="",
        is_private=not bool(getattr(ctx, "group_id", "")),
        is_owner=False,
        trace_id="",
        is_admin=False,
        images=list(getattr(ctx, "images", None) or []),
        raw_event=None,
    )
