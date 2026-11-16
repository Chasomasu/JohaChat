"""
兼容层：保留 Generator 的公开 API，实际执行由 AI 层大脑（joha.ai.bot.AIBot）承担。

新代码请直接使用 joha.ai.bot.ai_bot；本模块仅为既有调用方保留。
"""
from __future__ import annotations

from joha.ai.bot import ai_bot


class Generator:
    """兼容入口 —— 所有能力委托给 AIBot"""

    async def chat_async(
        self,
        messages: list,
        temperature: float = 0.6,
        max_tokens: int = 1024,
        user_id: str | None = None,
        group_id: str | None = None,
        images: list | None = None,
    ) -> str | None:
        return await ai_bot.chat_async(
            messages,
            temperature=temperature,
            max_tokens=max_tokens,
            user_id=user_id,
            group_id=group_id,
            images=images,
        )

    def chat_sync(
        self,
        messages: list,
        temperature: float = 0.6,
        max_tokens: int = 1024,
        group_id: str | None = None,
    ) -> str | None:
        return ai_bot.chat_sync(
            messages,
            temperature=temperature,
            max_tokens=max_tokens,
            group_id=group_id,
        )

    async def generate(
        self,
        question: str = "",
        userid: str | None = None,
        group_id: str | None = None,
        messages: list | None = None,
        persona_name: str | None = None,
        temperature: float = 0.6,
        max_tokens: int = 1024,
    ) -> str | None:
        return await ai_bot.reply(
            question=question,
            user_id=userid,
            group_id=group_id,
            messages=messages,
            persona_name=persona_name,
            temperature=temperature,
            max_tokens=max_tokens,
        )

    def switch_provider(self, name: str, role: str = "chat") -> bool:
        return ai_bot.switch_provider(name, role=role)

    def get_available_models(self, role: str = "chat") -> list[dict]:
        return ai_bot.get_available_models(role)

    def get_model_names(self, role: str = "chat") -> list[str]:
        return ai_bot.get_model_names(role)

    def format_model_list(self, role: str = "chat") -> str:
        return ai_bot.format_model_list(role)

    @property
    def current_model(self) -> str:
        return ai_bot.current_model

    @property
    def current_provider(self) -> str:
        return ai_bot.current_provider


generator = Generator()
