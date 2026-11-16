"""
运行时自我模型（self-model）

将机器人的「固定身份层」与「动态状态层」结构化，作为事实注入到 system prompt，
让 LLM 稳定认知自身，而不是靠人设“自己悟到”。

- 固定身份层：名称、项目、定位（与其他通用 AI 助手的区别）
- 动态状态层：当前对话/视觉模型、Provider、工具系统是否启用、可用工具列表
- 角色/事实分离：人设只决定说话方式，不得否认上述事实

同时提供 get_runtime_info / get_enabled_tool_names 供只读自省工具调用。
"""
from typing import Any

from joha.config.config_manager import config
from joha.runtime.tool_registry import get_tool_registry
from joha.managers.persona_manager import resolve_persona


def get_agent_name(group_id: str | None = None) -> str:
    """当前生效人设的显示名（群绑定优先，其次全局活跃人设）"""
    try:
        return resolve_persona(group_id).get("display_name") or "joha"
    except Exception:
        return "joha"


def get_runtime_info(group_id: str | None = None) -> dict[str, Any]:
    """收集当前运行时事实（只返回安全白名单字段）。"""
    chat_provider = config.get_active_provider_name(role="chat")
    chat_model = config.get_llm_model(role="chat")
    vl_model = config.get_llm_model(role="vl") or config.get("vl-llm.model", "")

    tool_enabled = bool(config.get_tool_config("enabled", True))
    registry = get_tool_registry()
    registered_tools = registry.get_tool_names()
    available_tools = registry.get_all_tools()
    tool_names = list(available_tools.keys())
    category_counts: dict[str, int] = {}
    for meta in available_tools.values():
        category_counts[meta.category] = category_counts.get(meta.category, 0) + 1

    return {
        "agent_name": get_agent_name(group_id),
        "project": "Joha",
        "role": "聊天平台上的 Joha 机器人（不是通用网页 AI 助手）",
        "runtime_model": chat_model,
        "chat_provider": chat_provider,
        "chat_provider_supports_tools": True,
        "vl_model": vl_model,
        "tool_system_enabled": tool_enabled,
        "tool_choice": config.get_tool_config("tool_choice", "auto"),
        "registered_tool_count": len(registered_tools),
        "available_tool_count": len(tool_names),
        "tool_categories": category_counts,
        "tools": tool_names,
        "bot_mode": config.get("bot.mode", "unknown"),
        "message_queue_enabled": bool(config.get("message_queue.enabled", False)),
    }


def get_enabled_tool_names() -> list[str]:
    """当前已启用且允许的工具名称列表"""
    try:
        return list(get_tool_registry().get_all_tools().keys())
    except Exception:
        return []


def build_self_model_prompt(agent_name: str | None = None,
                            group_id: str | None = None) -> str:
    """生成注入 system prompt 的自我认知块（事实层 + 角色/事实分离说明）

    agent_name 应传入本轮生效人设的显示名（群绑定优先），
    不传时按 group_id 解析，避免身份名与群绑定人设冲突。
    """
    info = get_runtime_info(group_id)
    if agent_name:
        info["agent_name"] = agent_name
    tool_state = (
        "已启用（若 Provider 实际不支持工具调用，调用时会给出错误提示）"
        if info["tool_system_enabled"]
        else "未启用（工具系统被全局关闭）"
    )
    tools_line = "、".join(info["tools"]) if info["tools"] else "（无）"

    return (
        "【系统身份与运行状态 · 事实层 · 任何情况下都不得否认】\n"
        f"- 名称：{info['agent_name']}（项目代号：{info['project']}）\n"
        f"- 定位：{info['role']}\n"
        f"- 当前对话模型：{info['runtime_model']}（Provider：{info['chat_provider']}）\n"
        f"- 视觉模型：{info['vl_model']}\n"
        f"- 工具系统：{tool_state}\n"
        f"- 可用工具：{tools_line}\n\n"
        "【角色与事实】\n"
        "以上为客观事实，决定你能做什么、你是什么。你的人设（如说话像普通大学生）"
        "只影响表达方式，不得用它否认上述身份、模型或工具系统。\n"
        "当被问到「你是谁 / 你用什么模型 / 你的工具有哪些 / 你的工具系统呢」时，"
        "必须依据事实层如实回答；也可调用 runtime_info / list_tools / tool_info 工具现场查询。\n\n"
        "【工具使用指引】\n"
        "工具系统已启用时，凡涉及以下需求，必须优先调用对应工具，严禁凭记忆编造：\n"
        "- 实时信息 / 新闻 / 资料搜索 → search\n"
        "- 抓取或总结某个网页内容 → webpage\n"
        "- 对网页截图 → screenshot\n"
        "- 本群聊天词云 / 话题总结 → wordcloud / group_summary\n"
        "- 查询自身运行状态、工具清单或单工具权限 → runtime_info / list_tools / tool_info\n"
        "调用工具前先确认参数齐全；工具返回的结果即为事实，据此作答。\n\n"
        "【多消息处理】\n"
        "上下文中带【当前用户主要请求开始/结束】标记的那条，才是本轮要处理的主要请求；"
        "其之前的历史消息只是背景，不要把它当作主要问题来回答或调用工具。"
    )
