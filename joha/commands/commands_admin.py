"""
管理员命令 — 需要管理员权限
"""
from __future__ import annotations

import asyncio

from joha.commands.command_registry import get_command_registry
from joha.config.logger import tprint
from joha.managers.style_learner import style_learner
from joha.runtime.runtime_context import get_message_engine
from joha.utils.terminal import terminal

_registry = get_command_registry()


# 帮助菜单分区：(分区标题, 命令列表, 是否仅管理员可见)
# 命令列表项为 (命令, 说明)，由 _render_help 一次性拼成完整菜单发送。
_HELP_SECTIONS: list[tuple[str, list[tuple[str, str]], bool]] = [
    ("常用", [
        ("/帮助", "显示帮助菜单"),
        ("/群状态", "查看当前群决策状态"),
        ("/统计", "查看运行统计"),
    ], False),
    ("用户", [
        ("/画像 [QQ号]", "查看自己或指定用户画像"),
        ("/风格 [QQ号]", "查看自己或指定用户的聊天风格"),
        ("/活跃榜", "查看活跃用户排行榜"),
    ], False),
    ("群聊分析", [
        ("/wordcloud [条数]", "生成本群聊天词云（别名 /wc，默认全部）"),
        ("/group_summary [条数]", "AI 生成本群聊天总结（默认近200条）"),
        ("/search 关键词", "使用 Edge 浏览器搜索（别名 /s /sr）"),
        ("/webpage URL", "抓取网页并 AI 总结（别名 /wp）"),
    ], False),
    ("模式", [
        ("/模式", "查看当前全局模式"),
        ("/模式 群号", "查看指定群的模式"),
        ("/全局启动", "全局切换到主动模式"),
        ("/全局关闭", "全局切换到被动模式"),
        ("/全局全开", "全局无判定模式（所有消息回复）"),
        ("/本群启动", "本群切换到主动模式"),
        ("/本群关闭", "本群切换到被动模式"),
        ("/本群全开", "本群无判定模式（所有消息回复）"),
    ], True),
    ("人设与模型", [
        ("/人设列表", "查看所有人设"),
        ("/人设信息 [名称]", "查看人设详情（支持 id 或显示名）"),
        ("/切换人设 名称", "切换全局活跃人设"),
        ("/绑定人设 人设名", "绑定本群（重新绑定即覆盖，支持 id 或显示名）"),
        ("/绑定人设 群号 人设名", "绑定指定群"),
        ("/人设绑定 [实例]", "查看群人设绑定（默认当前实例）"),
        ("/模型", "查看可用对话模型列表"),
        ("/切换模型 名称", "切换到指定对话模型"),
    ], True),
    ("管理", [
        ("/管理员列表", "查看管理员"),
        ("/添加管理员 QQ号", "添加管理员"),
        ("/删除管理员 QQ号", "删除管理员"),
        ("/记忆", "查看/清除本群长期记忆"),
        ("/清除风格", "清除自己的风格数据"),
        ("/清除风格 QQ号", "清除指定用户风格数据"),
        ("/一键打卡", "调用打卡工具为所有群批量打卡"),
        ("/实例", "查看当前后端的可用实例"),
        ("/切换实例 名称", "切换到指定后端实例（多实例模式）"),
        ("/自检", "检查配置与连接状态"),
    ], True),
]


def _visible_help_sections(is_admin_user: bool) -> list[tuple[str, list[tuple[str, str]], bool]]:
    return [s for s in _HELP_SECTIONS if is_admin_user or not s[2]]


def _render_help(is_admin_user: bool) -> str:
    """渲染完整帮助菜单，按查看者权限过滤分区"""
    lines = ["📖 帮助", "━━━━━━━━━━━━━━"]
    for title, entries, _ in _visible_help_sections(is_admin_user):
        lines.append(f"【{title}】")
        for cmd, desc in entries:
            lines.append(f"  {cmd} — {desc}")
    lines.append("━━━━━━━━━━━━━━")
    return "\n".join(lines)


async def send_help(bot_api, group_id: int, is_admin_user: bool,
                    reply_message_id: int | None = None) -> str:
    """发送完整帮助菜单"""
    text = _render_help(is_admin_user)
    await bot_api.send_group_message(
        group_id=int(group_id), message=text, reply_message_id=reply_message_id,
    )
    return text


@_registry.register("/帮助", description="显示帮助菜单", category="general")
async def cmd_help(userid: str, group_id: int, bot_api, reply_message_id: int = None, **kwargs):
    from joha.commands.commands import is_admin
    return await send_help(bot_api, group_id, is_admin(userid), reply_message_id)


@_registry.register("/统计", description="查看运行统计", category="general")
async def cmd_stats(userid: str, group_id: int, bot_api, reply_message_id: int, **kwargs):
    from joha.config.config_manager import config
    from joha.decision.group_state import group_state_manager

    stats = get_message_engine().get_stats()
    gs_stats = group_state_manager.get_stats()

    active_provider = config.get_active_provider_name() or "默认"
    main_model = config.llm_model or "未知"
    vl_model = config.vl_llm_model or "未配置"

    mode_names = {"active": "主动", "passive": "被动", "unrestricted": "无限制"}
    global_mode = get_message_engine().get_global_mode()
    global_mode_name = mode_names.get(global_mode, global_mode)

    return (
        "📊 Joha 运行统计\n"
        "━━━━━━━━━━━━━━\n"
        f"运行时长：{format_duration(stats['uptime'])}\n"
        f"全局模式：{global_mode_name}\n"
        f"群配置：活跃{stats['active_groups']}个 / 被动{stats['passive_groups']}个\n\n"
        "💬 消息处理\n"
        f"收到消息：{stats['total_messages']}\n"
        f"学习消息：{stats['learned_messages']}\n"
        f"决策次数：{stats['reply_decisions']}\n"
        f"生成回复：{stats['generated_replies']}\n"
        f"跳过回复：{stats['skipped_replies']}\n"
        f"回复失败：{stats['failed_replies']}\n\n"
        "🧠 决策模型\n"
        f"追踪群组数：{gs_stats['total_groups']}\n"
        f"群总消息：{gs_stats['total_messages']}\n"
        f"机器人回复：{gs_stats['total_bot_replies']}\n"
        f"平均群频：{gs_stats['avg_msg_per_min']:.1f} msg/min\n\n"
        "🤖 AI 模型\n"
        f"主 LLM：{active_provider} ({main_model})\n"
        f"vl-llm：{vl_model}\n"
        f"意图识别：规则引擎\n"
    )


def format_duration(seconds: int) -> str:
    days, remainder = divmod(seconds, 86400)
    hours, remainder = divmod(remainder, 3600)
    minutes, seconds = divmod(remainder, 60)
    parts = []
    if days:
        parts.append(f"{days}天")
    if hours:
        parts.append(f"{hours}小时")
    if minutes:
        parts.append(f"{minutes}分")
    if not parts:
        parts.append(f"{seconds}秒")
    return "".join(parts)


# ── 模式管理（管理员）──

@_registry.register("/模式", aliases=["/mode"], description="查看模式", category="admin", admin_only=True)
async def cmd_mode(userid: str, group_id: int, bot_api, reply_message_id: int, args: list, **kwargs):
    mode_names = {"active": "主动", "passive": "被动", "unrestricted": "无限制"}
    if len(args) >= 2:
        gid = args[1]
        mode = get_message_engine().get_group_mode(gid)
        return f"群组 {gid} 的模式：{mode_names.get(mode, mode)}"
    mode = get_message_engine().get_global_mode()
    return f"当前全局模式：{mode_names.get(mode, mode)}"


@_registry.register("/全局启动", admin_only=True, description="全局切换到主动模式", category="admin")
async def cmd_global_active(**kwargs):
    get_message_engine().set_global_mode("active")
    return "全局已启动"


@_registry.register("/全局关闭", admin_only=True, description="全局切换到被动模式", category="admin")
async def cmd_global_passive(**kwargs):
    get_message_engine().set_global_mode("passive")
    return "全局已关闭"


@_registry.register("/本群启动", admin_only=True, description="本群切换到主动模式", category="admin")
async def cmd_group_active(userid: str, group_id: int, **kwargs):
    get_message_engine().set_group_mode(str(group_id), "active")
    return "本群已启动"


@_registry.register("/本群关闭", admin_only=True, description="本群切换到被动模式", category="admin")
async def cmd_group_passive(userid: str, group_id: int, **kwargs):
    get_message_engine().set_group_mode(str(group_id), "passive")
    return "本群已关闭"


@_registry.register("/本群全开", aliases=["/本群无限制"], admin_only=True, description="本群无判定模式", category="admin")
async def cmd_group_unrestricted(userid: str, group_id: int, **kwargs):
    get_message_engine().set_group_mode(str(group_id), "unrestricted")
    return "本群已开启无判定模式（所有消息都会回复）"


@_registry.register("/全局全开", aliases=["/全局无限制"], admin_only=True, description="全局无判定模式", category="admin")
async def cmd_global_unrestricted(**kwargs):
    get_message_engine().set_global_mode("unrestricted")
    return "全局已开启无判定模式（所有消息都会回复）"


# ── 群记忆管理（管理员）──

@_registry.register("/记忆", admin_only=True, description="查看/管理本群长期记忆", category="admin")
async def cmd_group_memory(group_id: int, args: list, **kwargs):
    from joha.managers.group_memory import group_memory_manager
    from joha.memory.long_term import long_term_memory
    gm = group_memory_manager._get_instance(str(group_id))
    data = gm.get()
    userid = str(kwargs.get("userid") or "")

    sub = args[1] if len(args) >= 2 else ""
    if sub == "清除":
        group_memory_manager.reset(str(group_id))
        removed = long_term_memory.clear_group(str(group_id))
        tail = f"，另删除 {removed} 条长期条目" if removed else ""
        return f"🧹 本群长期记忆已清除{tail}"
    if sub == "记住" and len(args) >= 3:
        content = " ".join(args[2:])
        item = long_term_memory.remember(
            content, scope="user", scope_id=userid, kind="fact",
            user_id=userid, group_id=group_id, source="manual",
        )
        return "已记住" if item else "内容为空，未写入"
    if sub == "删除" and len(args) >= 3:
        fact = " ".join(args[2:])
        ok = group_memory_manager.remove_fact(str(group_id), fact)
        removed = long_term_memory.forget(
            fact, group_id=str(group_id), user_id=userid,
        )
        if ok or removed:
            tail = f"，长期条目 {removed} 条" if removed else ""
            return f"已删除该事实{tail}"
        return "未找到该事实"

    parts = ["=== 本群长期记忆 ==="]
    if data.get("topics"):
        parts.append(f"近期话题：{'、'.join(data['topics'][:5])}")
    facts = data.get("facts", [])
    if facts:
        parts.append("长期事实：\n" + "\n".join(f"- {f}" for f in facts))
    if data.get("summary"):
        parts.append(f"摘要：{data['summary'][:300]}")
    entries = long_term_memory.list_items(
        group_id=str(group_id), user_id=userid, limit=10,
    )
    if entries:
        parts.append("长期条目：\n" + "\n".join(
            f"- {entry.get('content', '')}" for entry in entries
        ))
    if not data.get("topics") and not facts and not data.get("summary") and not entries:
        parts.append("（暂无记忆，随群聊自动积累）")
    parts.append("\n子命令：/记忆 记住 <内容> | /记忆 删除 <事实> | /记忆 清除")
    return "\n".join(parts)


@_registry.register("/管理员列表", aliases=["/admin"], admin_only=True, description="查看管理员列表", category="admin")
async def cmd_admin_list(**kwargs):
    from joha.commands.commands import get_admin_list_str
    return f"管理员列表：\n{get_admin_list_str()}"


@_registry.register("/添加管理员", admin_only=True, description="添加管理员", category="admin")
async def cmd_add_admin(userid: str, group_id: int, bot_api, reply_message_id: int, args: list, **kwargs):
    from joha.commands.commands import add_admin
    if len(args) < 2:
        return "❌ 用法: /添加管理员 QQ号"
    new_admin = args[1]
    return f"已添加管理员：{new_admin}" if add_admin(new_admin) else f"{new_admin} 已经是管理员"


@_registry.register("/删除管理员", admin_only=True, description="删除管理员", category="admin")
async def cmd_remove_admin(userid: str, group_id: int, bot_api, reply_message_id: int, args: list, **kwargs):
    from joha.commands.commands import remove_admin
    if len(args) < 2:
        return "❌ 用法: /删除管理员 QQ号"
    del_admin = args[1]
    return f"已删除管理员：{del_admin}" if remove_admin(del_admin) else f"{del_admin} 不是管理员或无法删除"


@_registry.register("/清除风格", admin_only=True, description="清除用户风格数据", category="admin")
async def cmd_clear_style(userid: str, group_id: int, bot_api, reply_message_id: int, args: list, **kwargs):
    target_user = args[1] if len(args) >= 2 else userid
    style_learner.clear_user_style(target_user)
    if target_user == userid:
        return "已清除你的风格数据"
    return f"已清除用户 {target_user} 的风格数据"


@_registry.register("/自检", description="检查配置与连接状态", category="general")
async def cmd_self_check(userid: str, group_id: int, bot_api, reply_message_id: int, **kwargs):
    from joha.runtime.startup_check import format_startup_check, run_startup_check_async
    results = await run_startup_check_async(strict=False)
    return format_startup_check(results)


# 批量打卡逐群间隔（秒），避免高频请求触发协议端风控
_SIGN_BATCH_INTERVAL = 1.0


@_registry.register("/一键打卡", aliases=["/signall"], admin_only=True,
                    description="调用打卡工具为所有群批量打卡", category="admin")
async def cmd_sign_all(userid: str, group_id: int, bot_api, **kwargs):
    """遍历机器人所在全部群，逐群调用 checkin 工具完成原生群签到。"""
    from joha.runtime.tool_registry import get_tool_registry

    try:
        groups = await bot_api.get_group_list()
    except Exception as exc:  # noqa: BLE001
        return f"❌ 获取群列表失败：{exc}"
    if not groups:
        return "❌ 机器人未加入任何群"

    registry = get_tool_registry()
    ok_list, fail_list = [], []
    for i, g in enumerate(groups):
        gid = str(g.get("group_id", ""))
        gname = str(g.get("group_name", "") or gid)
        if not gid:
            continue
        if i:
            await asyncio.sleep(_SIGN_BATCH_INTERVAL)
        try:
            content = await registry.dispatch_tool(
                "checkin", {"action": "sign"}, user_id=str(userid), group_id=gid,
            )
        except Exception as exc:  # noqa: BLE001
            content = f"❌ 异常：{exc}"
        if content and content.startswith("❌"):
            fail_list.append(f"- {gname}（{gid}）：{content.removeprefix('❌ ')}")
        else:
            ok_list.append(gname)

    lines = [
        f"📌 一键打卡完成：成功 {len(ok_list)} / 失败 {len(fail_list)} / 共 {len(groups)} 群",
    ]
    if fail_list:
        lines.append("失败明细：")
        lines.extend(fail_list[:10])
        if len(fail_list) > 10:
            lines.append(f"… 其余 {len(fail_list) - 10} 个略")
    return "\n".join(lines)


# ── OneBot 多实例（管理员）──

@_registry.register("/实例", admin_only=True, description="查看可用后端实例", category="admin")
async def cmd_list_instances(**kwargs):
    from joha.adapter.adapter_config import config_manager
    from joha.adapter.backends import get_backend

    backend = get_backend(config_manager.get_backend_name())
    instances = config_manager.get_instances()
    if not instances:
        return (
            f"当前后端：{backend.display_name}（单实例模式）\n"
            f"WS：{config_manager.get_ws_uri()}\n"
            f"如需多实例，在 connection.yaml 的 {backend.config_section}.instances 下配置"
        )

    active = config_manager.get_active_instance_name()
    lines = [f"=== {backend.display_name} 实例 ==="]
    for name, item in instances.items():
        mark = "✅" if name == active else "　"
        label = item.get("label") or name
        uri = item.get("ws_uri") or "(未配置)"
        lines.append(f"{mark} {name} — {label}（{uri}）")
    lines.append("使用 /切换实例 <名称> 切换（同时只连接一个实例）")
    return "\n".join(lines)


@_registry.register("/切换实例", aliases=["/switch"], admin_only=True,
                    description="切换到指定后端实例", category="admin")
async def cmd_switch_instance(userid: str, group_id: int, bot_api,
                              reply_message_id: int, args: list, **kwargs):
    from joha.adapter.adapter_config import config_manager
    from joha.adapter.onebot_adapter import get_active_adapter

    if len(args) < 2:
        return "❌ 用法: /切换实例 <名称>（先用 /实例 查看可用实例）"

    adapter = get_active_adapter()
    if adapter is None:
        return "❌ 适配器尚未就绪，无法切换"

    name = args[1]
    instances = config_manager.get_instances()
    if not instances:
        return "❌ 当前后端未配置多实例（connection.yaml 中无 instances）"
    if str(name) not in instances:
        return f"❌ 未知实例 {name!r}，可用：{', '.join(instances)}"
    if str(name) == config_manager.get_active_instance_name():
        return f"当前已在使用实例 {name}"

    # 先用「旧连接」发提示，再后台切换（切换成功后本号即从旧账号下线）
    try:
        await bot_api.send_group_message(
            group_id=group_id,
            message=f"🔄 正在切换到实例 {name}，切换后本号将从群里下线…",
            reply_message_id=reply_message_id,
        )
    except Exception as exc:  # noqa: BLE001
        tprint("warning", f"[切换实例] 发送提示失败: {exc}")

    async def _do_switch() -> None:
        ok, msg = await adapter.switch_instance(str(name))
        if ok:
            terminal.success(msg, "切换实例")
            return
        terminal.error(msg, "切换实例")
        try:
            await bot_api.send_group_message(
                group_id=group_id,
                message=f"❌ {msg}",
                reply_message_id=reply_message_id,
            )
        except Exception as exc:  # noqa: BLE001
            tprint("warning", f"[切换实例] 发送结果失败: {exc}")

    asyncio.create_task(_do_switch())
    return ""  # 已自行发送提示，避免二次回复
