"""
模型管理命令 — 管理员权限
"""
from __future__ import annotations

from joha.ai.generator import generator
from joha.config.config_manager import config
from joha.commands.command_registry import get_command_registry

_registry = get_command_registry()


@_registry.register("/模型", aliases=["/模型列表"], admin_only=True, description="查看可用对话模型列表", category="admin")
async def cmd_model_list(**kwargs):
    return generator.format_model_list(role="chat")


@_registry.register("/切换模型", admin_only=True, description="切换对话模型", category="admin")
async def cmd_switch_model(userid: str, group_id: int, bot_api, reply_message_id: int, args: list, **kwargs):
    # args[0] 为命令名，参数从 args[1] 开始：/切换模型 deepseek → ["/切换模型", "deepseek"]
    target = " ".join(args[1:]).strip() if len(args) >= 2 else ""
    if not target:
        return "❌ 用法: /切换模型 名称"
    if generator.switch_provider(target, role="chat"):
        # 切换后清掉按模型缓存的回复，避免旧 provider 结果被复用
        try:
            from joha.utils.cache import response_cache
            response_cache.clear()
        except Exception as e:
            # 缓存清理失败不影响模型切换生效，但旧回复可能短暂被复用
            print(f"[命令] /切换模型 后清理响应缓存失败: {e}")
        provider = config.get_active_provider(role="chat")
        label = provider.get('label', target) if provider else target
        return f"✅ 已切换到: {label} │ {config.get_llm_model(role='chat')}"
    return f"❌ 未找到模型: {target}\n使用 /模型 查看可用列表"
