"""
命令处理器 - 处理所有Bot命令

重构为注册表模式：具体命令实现在 commands_*.py 中通过装饰器注册。
"""
from __future__ import annotations

from joha.commands.command_registry import discover_commands, get_command_registry


def is_admin(userid: str) -> bool:
    """检查用户是否为管理员"""
    from joha.managers.admin import admin_manager
    return admin_manager.is_admin(int(userid))


def add_admin(userid: str) -> bool:
    """添加管理员"""
    from joha.managers.admin import admin_manager
    return admin_manager.add_admin(int(userid))


def remove_admin(userid: str) -> bool:
    """删除管理员"""
    from joha.managers.admin import admin_manager
    return admin_manager.remove_admin(int(userid))


def get_admin_list_str() -> str:
    """获取管理员列表字符串"""
    from joha.managers.admin import admin_manager
    admins = admin_manager.get_admins()
    if not admins:
        return "暂无管理员"
    return "\n".join([f"- {admin}" for admin in admins])


FALLBACK_COMMAND_ALIASES = {
    "帮助": "/帮助",
    "help": "/帮助",
    "h": "/帮助",
    "全局启动": "/全局启动",
    "全局开启": "/全局启动",
    "全局打开": "/全局启动",
    "启动全局": "/全局启动",
    "开启全局": "/全局启动",
    "全局关闭": "/全局关闭",
    "全局关掉": "/全局关闭",
    "关闭全局": "/全局关闭",
    "本群启动": "/本群启动",
    "本群开启": "/本群启动",
    "本群打开": "/本群启动",
    "启动本群": "/本群启动",
    "开启本群": "/本群启动",
    "本群关闭": "/本群关闭",
    "本群关掉": "/本群关闭",
    "关闭本群": "/本群关闭",
    "本群全开": "/本群全开",
    "本群无限制": "/本群全开",
    "全局全开": "/全局全开",
    "全局无限制": "/全局全开",
    "模式": "/模式",
    "查看模式": "/模式",
    "当前模式": "/模式",
    "管理员列表": "/管理员列表",
    "admin": "/管理员列表",
    "记忆": "/记忆",
    "模型": "/模型",
    "模型列表": "/模型",
    "统计": "/统计",
    "群状态": "/群状态",
    "画像": "/画像",
    "用户画像": "/画像",
    "profile": "/画像",
    "风格": "/风格",
    "活跃榜": "/活跃榜",
    "词云": "/wordcloud",
    "群词云": "/wordcloud",
    "实例": "/实例",
    "后端实例": "/实例",
    "群总结": "/group_summary",
    "总结": "/group_summary",
}


def normalize_fallback_command(text: str) -> str | None:
    raw = text.strip()
    if not raw:
        return None
    if raw.startswith("/"):
        return raw
    compact = "".join(raw.split())
    if compact in FALLBACK_COMMAND_ALIASES:
        return FALLBACK_COMMAND_ALIASES[compact]
    if raw.startswith("兑换 "):
        return "/redeem " + raw.removeprefix("兑换 ")
    for prefix in ["添加管理员", "删除管理员", "风格", "清除风格", "切换模型", "切换实例"]:
        if raw.startswith(prefix + " "):
            return "/" + raw
    return None


class CommandHandler:
    """命令处理器 —— 委托给注册表"""

    @staticmethod
    async def handle_command(command: str, userid: str, msg_group_id: int, bot_api,
                              ctx=None, reply_message_id: int = None) -> str | None:
        """
        处理命令 — 通过命令注册表派发

        Args:
            command: 命令字符串
            userid: 用户ID
            msg_group_id: 消息所在群ID
            bot_api: Bot API对象
            ctx: 应用上下文（AppContext）
            reply_message_id: 原始消息ID（用于引用回复）

        Returns:
            响应消息或None
        """
        parts = command.strip().split()
        cmd = parts[0].lower() if parts else ""
        # 约定：args[0] 为命令名，命令参数从 args[1] 开始（各 handler 按此约定取值）
        args = parts

        # 先尝试注册表
        registry = get_command_registry()
        response = await registry.dispatch(
            cmd, args, userid, msg_group_id, bot_api,
            reply_message_id=reply_message_id,
        )
        if response is not None:
            # 空串表示 handler 已自行发送（如“切换实例”需先发提示再后台切换）
            if response:
                await bot_api.send_group_message(
                    group_id=msg_group_id,
                    message=response,
                    reply_message_id=reply_message_id,
                )
            return response

        # 未识别的命令返回 None，由调用方处理
        return None


# 启动时自动发现命令模块
discover_commands()

# 全局命令处理器实例
command_handler = CommandHandler()
