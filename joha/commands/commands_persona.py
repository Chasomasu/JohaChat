"""
人设管理命令 — 管理员权限
"""
from __future__ import annotations

from joha.commands.command_registry import get_command_registry

_registry = get_command_registry()


@_registry.register("/人设列表", aliases=["/personas"], admin_only=True, description="查看所有人设", category="admin")
async def cmd_persona_list(**kwargs):
    from joha.managers.persona_manager import list_personas
    return list_personas()


@_registry.register("/人设信息", aliases=["/persona"], admin_only=True, description="查看人设详情", category="admin")
async def cmd_persona_info(userid: str, group_id: int, bot_api, reply_message_id: int, args: list, **kwargs):
    from joha.managers.persona_manager import persona_info
    name = args[1] if len(args) >= 2 else ""
    return persona_info(name)


@_registry.register("/切换人设", admin_only=True, description="切换全局活跃人设", category="admin")
async def cmd_switch_persona(userid: str, group_id: int, bot_api, reply_message_id: int, args: list, **kwargs):
    from joha.managers.persona_manager import switch_persona
    if len(args) < 2:
        return "❌ 用法: /切换人设 名称"
    name = args[1]
    if switch_persona(name):
        return f"✅ 已切换到人设: {name}"
    return f"❌ 切换失败：未知人设 '{name}'，使用 /人设列表 查看可用人设"


@_registry.register("/绑定人设", admin_only=True, description="绑定群到指定人设（重新绑定即覆盖，支持 id 或显示名）", category="admin")
async def cmd_bind_persona(userid: str, group_id: int, bot_api, reply_message_id: int, args: list, **kwargs):
    from joha.managers.persona_manager import (
        get_group_persona_name,
        persona_manager,
        set_group_persona,
    )
    instance = persona_manager.get_active_instance()
    inst_label = f"（实例: {instance}）" if instance else ""
    if len(args) >= 3:
        # /绑定人设 群号 人设名
        gid = args[1]
        persona_name = args[2]
    elif len(args) == 2:
        # /绑定人设 人设名 → 绑定本群
        gid = str(group_id)
        persona_name = args[1]
    else:
        # /绑定人设 → 查看本群当前人设
        gid = str(group_id)
        return f"本群({gid}) 当前人设: {get_group_persona_name(gid)}{inst_label}"
    if set_group_persona(gid, persona_name):
        return f"✅ 群 {gid} 已绑定人设: {get_group_persona_name(gid)}{inst_label}"
    return f"❌ 绑定失败：未知人设 '{persona_name}'，用 /人设列表 查看可用人设"


@_registry.register("/人设绑定", aliases=["/bindings"], admin_only=True,
                    description="查看群人设绑定（默认当前实例）", category="admin")
async def cmd_persona_bindings(args: list = None, **kwargs):
    from joha.managers.persona_manager import persona_manager

    args = args or []
    instance = args[1] if len(args) >= 2 else persona_manager.get_active_instance()
    bindings = (
        persona_manager.get_instance_bindings(instance)
        if instance
        else persona_manager.get_bindings()
    )
    scope = f"实例 {instance}" if instance else "全局"
    active = persona_manager.get_active_persona_name()
    if not bindings:
        return f"「{scope}」暂无群人设绑定（未绑定的群使用活跃人设 {active}）"
    lines = [f"=== 群人设绑定（{scope}）==="]
    for gid, pid in sorted(bindings.items()):
        lines.append(f"- {gid} → {pid}")
    lines.append(f"共 {len(bindings)} 个群；未绑定的群使用活跃人设 {active}")
    return "\n".join(lines)

