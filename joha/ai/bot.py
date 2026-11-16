"""
AI 层大脑 —— AIBot

职责（编排与决策）：
- 会话状态：系统提示 + 多轮历史（独立通道）
- Provider 候选链与失败回退
- Token 记账
- 统一对外入口：reply / chat / chat_async / chat_sync

具体能力委托：
- clients.py             传输、重试、工具调用循环
- providers.py           Provider 配置解析与候选链
- token_budget.py        Token 估算与限额
- runtime.tool_registry  工具定义与执行
"""
from __future__ import annotations

from typing import Any

from joha.ai.clients import BaseAIClient, create_client_from_provider, run_sync
from joha.ai.providers import provider_chain
from joha.ai.token_budget import estimate_tokens, token_budget
from joha.config.config_manager import config
from joha.config.logger import tprint
from joha.managers.history_manager import load_history
from joha.managers.style_learner import style_learner
from joha.messaging.message_builder import message_builder
from joha.runtime.tool_registry import get_tool_registry

# 已知不支持 function calling 的 provider
TOOL_UNSUPPORTED_PROVIDERS = {"teatop"}

DEFAULT_SYSTEM_PROMPT = (
    "你是一个真实的大学生，说话自然随意，像普通人聊天。"
    "默认回复要短，能一句话说清就不要展开。"
    "只有用户明确要求详细说明时，才适当多说。"
    "不要因为 max_tokens 很大就写长回复。"
)

MAX_HISTORY_MESSAGES = 40


class AIBot:
    """AI 层大脑：统一入口，按需调度各子模块。"""

    def __init__(
        self,
        provider_name: str = "",
        system_prompt: str | None = None,
        enable_tools: bool = True,
    ):
        """初始化。

        Args:
            provider_name: 指定 provider；留空则跟随配置中的 active provider
            system_prompt: 独立会话的系统提示（不影响主链路）
            enable_tools: 是否允许模型调用工具
        """
        self.provider_name = provider_name
        self.enable_tools = enable_tools
        self.conversation_history: list[dict[str, Any]] = []
        self._sessions: dict[str, list[dict[str, Any]]] = {}
        self._system_prompt: str = ""
        self._clients: dict[tuple[str, str, bool], BaseAIClient] = {}
        if system_prompt:
            self.set_system_prompt(system_prompt)

    # ==================== 编排入口 ====================

    async def chat_async(
        self,
        messages: list[dict],
        temperature: float = 0.7,
        max_tokens: int = 1024,
        user_id: str | None = None,
        group_id: str | None = None,
        images: list | None = None,
    ) -> str | None:
        """按候选链依次尝试 provider，成功即返回并记账。"""
        last_error: Exception | None = None
        for index, provider in enumerate(self._provider_candidates()):
            client = self._client_for(provider)
            if client is None:
                continue
            try:
                result = await client.call_with_context_async(
                    messages=messages,
                    temperature=temperature,
                    max_tokens=max_tokens,
                    stream=False,
                    user_id=user_id,
                    group_id=group_id,
                    images=images,
                )
            except Exception as exc:  # noqa: BLE001 - 逐个 provider 兜底
                last_error = exc
                tprint("warning", f"[AIBot] provider {provider.get('name', 'unknown')} 失败: {exc}")
                continue
            if not (result or "").strip():
                last_error = RuntimeError(f"provider {provider.get('name', 'unknown')} 返回空回复")
                tprint("warning", f"[AIBot] provider {provider.get('name', 'unknown')} 返回空回复，继续兜底")
                continue
            if index:
                tprint("warning", f"[AIBot] 已回退到 provider: {provider.get('name')}")
            token_budget.record(group_id=group_id, tokens=estimate_tokens(result or ""))
            self._record_token_usage(client, provider, messages, result, user_id, group_id)
            return result

        if last_error:
            tprint("error", f"[AIBot] 全部 provider 失败: {last_error}")
        return None

    async def reply(
        self,
        question: str = "",
        user_id: str | None = None,
        group_id: str | None = None,
        messages: list | None = None,
        persona_name: str | None = None,
        temperature: float = 0.6,
        max_tokens: int = 1024,
    ) -> str | None:
        """主链路入口：构建上下文后生成回复。"""
        if messages is None:
            messages = self.build_messages(question, user_id, group_id, persona_name)

        response = await self.chat_async(
            messages,
            temperature=temperature,
            max_tokens=max_tokens,
            user_id=user_id,
            group_id=group_id,
        )

        if user_id and question:
            style_learner.learn_from_message(user_id, question)
        return response

    async def chat(
        self,
        user_input: str,
        temperature: float = 0.7,
        session_key: str | None = None,
        user_id: str | None = None,
        group_id: str | None = None,
    ) -> str:
        """独立会话：基于自身历史连续对话。

        Args:
            session_key: 会话标识（如 private:<uid>）；留空则使用默认会话
            user_id/group_id: 透传给工具调用，确保待确认操作能按会话找回
        """
        history = self._history_for(session_key)
        history.append({"role": "user", "content": user_input})
        result = await self.chat_async(
            history,
            temperature=temperature,
            max_tokens=2000,
            user_id=user_id,
            group_id=group_id,
        )
        if not result:
            history.pop()
            return "抱歉，暂时连不上模型。"
        history.append({"role": "assistant", "content": result})
        self._trim_history(history)
        return result

    def chat_sync(
        self,
        messages: list,
        temperature: float = 0.6,
        max_tokens: int = 1024,
        group_id: str | None = None,
    ) -> str | None:
        """同步入口 —— 供线程池中的同步工具调用。"""
        return run_sync(self.chat_async(
            messages,
            temperature=temperature,
            max_tokens=max_tokens,
            group_id=group_id,
        ))

    # ==================== 会话状态 ====================

    def set_system_prompt(self, prompt: str) -> None:
        self._system_prompt = prompt
        self.conversation_history = [
            msg for msg in self.conversation_history if msg.get("role") != "system"
        ]
        self.conversation_history.insert(0, {"role": "system", "content": prompt})

    def clear_history(self, session_key: str | None = None) -> None:
        """清除对话历史（保留系统提示）"""
        if session_key:
            self._sessions.pop(session_key, None)
            return
        self.conversation_history = [
            msg for msg in self.conversation_history if msg.get("role") == "system"
        ]

    def _history_for(self, session_key: str | None) -> list[dict[str, Any]]:
        """取（或创建）指定会话的历史，默认会话沿用 conversation_history"""
        if not session_key:
            return self.conversation_history
        history = self._sessions.get(session_key)
        if history is None:
            history = []
            if self._system_prompt:
                history.append({"role": "system", "content": self._system_prompt})
            self._sessions[session_key] = history
        return history

    @staticmethod
    def _trim_history(history: list[dict[str, Any]]) -> None:
        system = [msg for msg in history if msg.get("role") == "system"]
        dialog = [msg for msg in history if msg.get("role") != "system"]
        history[:] = system + dialog[-MAX_HISTORY_MESSAGES:]

    # ==================== 上下文构建 ====================

    def build_messages(
        self,
        question: str,
        userid: str | None = None,
        group_id: str | None = None,
        persona_name: str | None = None,
    ) -> list[dict[str, str]]:
        """人设由 message_builder 统一解析：群绑定 > 显式指定 > 全局活跃人设"""
        return message_builder.build(
            user_id=userid or "unknown",
            message=question,
            persona_name=persona_name,
            history=load_history(userid, group_id=group_id, limit=10) if userid else [],
            include_style=True,
            history_limit=5,
            group_id=group_id,
        )

    # ==================== Token 用量统计 ====================

    def _record_token_usage(
        self,
        client: BaseAIClient,
        provider: dict,
        messages: list[dict],
        result: str,
        user_id: str | None,
        group_id: str | None,
    ) -> None:
        """把本次调用的 token 用量写入持久化统计（优先真实 usage，缺失时估算）"""
        try:
            from joha.ai.token_usage import token_usage

            usage = client.get_usage()
            estimated = usage["total_tokens"] <= 0
            if estimated:
                usage["prompt_tokens"] = sum(estimate_tokens(str(m.get("content") or "")) for m in messages)
                usage["completion_tokens"] = estimate_tokens(result or "")
                usage["total_tokens"] = usage["prompt_tokens"] + usage["completion_tokens"]
            token_usage.record(
                model=str(provider.get("model") or provider.get("name") or "unknown"),
                prompt_tokens=usage["prompt_tokens"],
                completion_tokens=usage["completion_tokens"],
                total_tokens=usage["total_tokens"],
                group_id=str(group_id) if group_id else None,
                user_id=str(user_id) if user_id else None,
                estimated=estimated,
            )
        except Exception as exc:  # noqa: BLE001 - 统计失败不影响主链路
            tprint("debug", f"[AIBot] token 用量记录失败: {exc}")

    # ==================== Provider 管理 ====================
    def _provider_candidates(self) -> list[dict]:
        chain = provider_chain("chat")
        if not self.provider_name:
            return chain
        named = [p for p in chain if p.get("name") == self.provider_name]
        if not named:
            return chain
        return named + [p for p in chain if p is not named[0]]

    def _client_for(self, provider: dict) -> BaseAIClient | None:
        name = str(provider.get("name", ""))
        model = str(provider.get("model", ""))
        if not provider.get("api_key"):
            tprint("warning", f"[AIBot] provider {name} 缺少 api_key，跳过")
            return None

        allow_tools = self.enable_tools and name not in TOOL_UNSUPPORTED_PROVIDERS
        key = (name, model, allow_tools)
        client = self._clients.get(key)
        if client is None:
            client = create_client_from_provider(provider, enable_tools=allow_tools)
            if allow_tools:
                self._register_tools(client)
            self._clients[key] = client
        return client

    def _register_tools(self, client: BaseAIClient) -> None:
        """把 ToolRegistry 中的全部工具注册到指定客户端"""
        registry = get_tool_registry()
        registry.auto_discover()

        for name, meta in registry.get_all_tools().items():
            tool_def = {
                "type": "function",
                "function": {
                    "name": name,
                    "description": meta.description,
                    "parameters": meta.parameters or {},
                },
            }
            client.register_tool(tool_def, self._make_tool_handler(registry, name))

    @staticmethod
    def _make_tool_handler(registry: Any, tool_name: str):
        async def handler(
            user_id: str | None = None,
            group_id: str | None = None,
            images: list | None = None,
            **arguments: Any,
        ) -> str:
            return await registry.dispatch_tool(
                tool_name,
                arguments,
                user_id=user_id,
                group_id=group_id,
                images=images,
            )
        return handler

    def switch_provider(self, name: str, role: str = "chat") -> bool:
        """切换 provider 并清空客户端缓存"""
        if not config.switch_provider(name, role=role):
            return False
        self._clients.clear()
        tprint("info", f"[AIBot] 已切换 provider: {name} (role={role})")
        return True

    def get_available_models(self, role: str = "chat") -> list[dict]:
        return config.get_available_models(role)

    def get_model_names(self, role: str = "chat") -> list[str]:
        return config.get_model_names(role)

    def format_model_list(self, role: str = "chat") -> str:
        """格式化输出模型列表"""
        models = self.get_available_models(role)
        if not models:
            return "暂无可用的模型"

        active_provider = config.get_active_provider_name(role=role)
        role_names = {"chat": "对话模型"}
        lines = [f"📋 {role_names.get(role, role)}列表 ({len(models)}个)", "─" * 40]
        for i, m in enumerate(models, 1):
            marker = "✅ " if m['name'] == active_provider else f"{i}. "
            suffix = " [当前]" if m['name'] == active_provider else ""
            provider_label = m.get('label') or m['name']
            lines.append(f"{marker}{provider_label} [{m['name']}] │ {m['model']}{suffix}")
        return "\n".join(lines)

    @property
    def current_model(self) -> str:
        provider = config.get_active_provider(role="chat") or {}
        return provider.get("model", "") or ""

    @property
    def current_provider(self) -> str:
        return config.get_active_provider_name(role="chat") or "默认"


# ==================== 全局大脑实例 ====================

_ai_bot_instance: AIBot | None = None


def get_ai_bot() -> AIBot:
    """获取全局 AIBot（延迟初始化，工具开关跟随配置）"""
    global _ai_bot_instance
    if _ai_bot_instance is None:
        _ai_bot_instance = AIBot(
            system_prompt=DEFAULT_SYSTEM_PROMPT,
            enable_tools=config.get_tool_config("enabled", True),
        )
    return _ai_bot_instance


class _AIBotProxy:
    """向后兼容的属性代理"""

    def __getattr__(self, name):
        return getattr(get_ai_bot(), name)


ai_bot = _AIBotProxy()
