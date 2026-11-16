"""命令系统：命令注册表与各分类命令实现。"""
from .commands import (
    FALLBACK_COMMAND_ALIASES,
    CommandHandler,
    add_admin,
    command_handler,
    get_admin_list_str,
    is_admin,
    normalize_fallback_command,
    remove_admin,
)

__all__ = [
    "command_handler",
    "CommandHandler",
    "is_admin",
    "add_admin",
    "remove_admin",
    "get_admin_list_str",
    "normalize_fallback_command",
    "FALLBACK_COMMAND_ALIASES",
]
