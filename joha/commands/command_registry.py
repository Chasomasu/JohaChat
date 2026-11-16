"""
命令注册表模式 — 替代 commands.py 中庞大的 if/elif 链

每个命令是独立的 async handler，通过装饰器注册。
"""
from __future__ import annotations

import inspect
from collections.abc import Callable
from dataclasses import dataclass, field

from joha.config.logger import tprint


@dataclass
class CommandMeta:
    """命令元信息"""
    name: str
    handler: Callable
    aliases: list[str] = field(default_factory=list)
    admin_only: bool = False
    description: str = ""
    category: str = "general"  # general / admin / persona / model / analysis / tool


class CommandRegistry:
    """命令注册中心"""

    def __init__(self):
        self._commands: dict[str, CommandMeta] = {}
        self._alias_map: dict[str, str] = {}  # alias -> primary name

    def register(
        self,
        name: str,
        admin_only: bool = False,
        aliases: list[str] = None,
        description: str = "",
        category: str = "general",
    ):
        """装饰器：注册命令"""
        def decorator(handler: Callable):
            meta = CommandMeta(
                name=name,
                handler=handler,
                aliases=aliases or [],
                admin_only=admin_only,
                description=description,
                category=category,
            )
            self._commands[name] = meta
            self._alias_map[name] = name
            for alias in (aliases or []):
                self._alias_map[alias] = name
            tprint("debug", f"[CommandRegistry] 已注册命令: {name} (admin={admin_only})")
            return handler
        return decorator

    def get(self, cmd_name: str) -> CommandMeta | None:
        """通过名称或别名获取命令"""
        primary = self._alias_map.get(cmd_name)
        if primary:
            return self._commands.get(primary)
        return None

    def has(self, cmd_name: str) -> bool:
        return cmd_name in self._alias_map

    def all(self) -> dict[str, CommandMeta]:
        return dict(self._commands)

    def get_by_category(self, category: str) -> list[CommandMeta]:
        return [m for m in self._commands.values() if m.category == category]

    async def dispatch(
        self,
        cmd: str,
        args: list[str],
        userid: str,
        group_id: int,
        bot_api,
        reply_message_id: int = None,
        **kwargs,
    ) -> str | None:
        """派发命令到对应的 handler"""
        meta = self.get(cmd)
        if not meta:
            return None

        # 检查管理员权限
        if meta.admin_only:
            from joha.commands.commands import is_admin
            if not is_admin(userid):
                await bot_api.send_group_message(
                    group_id=group_id,
                    message="❌ 该命令仅管理员可用",
                    reply_message_id=reply_message_id,
                )
                return None

        sig = inspect.signature(meta.handler)
        call_kwargs = {
            "userid": userid,
            "group_id": group_id,
            "bot_api": bot_api,
            "reply_message_id": reply_message_id,
            "args": args,
        }
        # 只传 handler 真正接受的参数
        for k in list(call_kwargs.keys()):
            if k not in sig.parameters:
                del call_kwargs[k]

        try:
            result = meta.handler(**call_kwargs)
            if inspect.isawaitable(result):
                result = await result
            return result
        except Exception as e:
            tprint("error", f"[CommandRegistry] 命令 {cmd} 执行失败: {e}")
            return f"❌ 命令执行失败: {e}"


# 全局注册中心
_command_registry = CommandRegistry()


def get_command_registry() -> CommandRegistry:
    return _command_registry


# ── 自动导入所有命令模块（让装饰器生效）──
def discover_commands():
    """扫描并加载所有命令模块"""
    import importlib
    modules = [
        "joha.commands.commands_user",
        "joha.commands.commands_admin",
        "joha.commands.commands_persona",
        "joha.commands.commands_model",
    ]
    for mod_name in modules:
        try:
            importlib.import_module(mod_name)
        except ImportError:
            tprint("debug", f"[CommandRegistry] 未找到命令模块: {mod_name}")
        except Exception as e:
            tprint("error", f"[CommandRegistry] 命令模块 {mod_name} 加载失败: {e}")
    tprint("info", f"[CommandRegistry] 已注册 {len(_command_registry._commands)} 个命令: {list(_command_registry._commands.keys())}")
