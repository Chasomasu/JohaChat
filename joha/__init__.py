"""Joha - 智能聊天机器人框架。

顶层包采用延迟导出，避免 ``import joha`` 时初始化模型客户端、扫描工具和读取
运行时数据。访问具体公共对象时才加载对应模块。
"""
from __future__ import annotations

from importlib import import_module
from typing import Any

__version__ = "4.5.0"
__author__ = "Joha Team"

_LAZY_EXPORTS = {
    "message_engine": ("joha.engine.service", "message_engine"),
    "message_service": ("joha.engine.service", "message_service"),
    "message_handler": ("joha.engine.message_handler", "message_handler"),
    "command_handler": ("joha.commands", "command_handler"),
    "generator": ("joha.ai.generator", "generator"),
    "persona_manager": ("joha.managers.persona_manager", "persona_manager"),
    "history_manager": ("joha.managers.history_manager", "history_manager"),
    "style_learner": ("joha.managers.style_learner", "style_learner"),
    "user_profile_manager": ("joha.managers.user_profile", "user_profile_manager"),
    "group_mode_config": ("joha.managers.group_mode", "group_mode_config"),
    "cooldown_manager": ("joha.decision.cooldown", "cooldown_manager"),
    "config": ("joha.config.config_manager", "config"),
    "johalog_logger": ("joha.config.logger", "johalog_logger"),
    "ai_logger": ("joha.config.logger", "ai_logger"),
}

__all__ = [*list(_LAZY_EXPORTS), "__version__", "__author__"]


def __getattr__(name: str) -> Any:
    target = _LAZY_EXPORTS.get(name)
    if target is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    module_name, attribute = target
    value = getattr(import_module(module_name), attribute)
    globals()[name] = value
    return value


def __dir__() -> list[str]:
    return sorted(set(globals()) | set(__all__))
