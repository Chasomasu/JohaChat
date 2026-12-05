"""
统一消息构建器
将 service._handle_active_mode 与 AIBot.build_messages 的重复逻辑合并

上下文由群对话记录和用户画像/风格组成。
"""

from joha.runtime.runtime_info import build_self_model_prompt


class MessageBuilder:

    def __init__(self, style_learner=None, group_conversation=None,
                 persona_manager=None, group_memory=None, working_memory=None,
                 long_term_memory=None):
        self._style_learner = style_learner
        self._group_conversation = group_conversation
        self._persona_manager = persona_manager
        self._group_memory = group_memory
        self._working_memory = working_memory
        self._long_term_memory = long_term_memory

    def build(
        self,
        user_id: str,
        message: str,
        images: list = None,
        persona_name: str = None,
        history: list = None,
        include_style: bool = True,
        history_limit: int = 30,
        group_id: str | None = None,
    ) -> list[dict]:
        images = images or []

        # 人设优先级：群绑定 > 显式指定 > 全局活跃人设
        if self._persona_manager:
            resolve = self._persona_manager.resolve_persona
        else:
            from joha.managers.persona_manager import resolve_persona as resolve
        persona = resolve(group_id, persona_name)
        system_prompt = persona.get("system_prompt",
            "你是一个真实的大学生，说话自然随意，像普通人聊天。回复简短自然，不超过20字。")

        if self._check_name_call(message):
            system_prompt += "\n\n【重要】用户正在称呼你的名字！你必须以第一人称明确回应自己的身份，表现出自我认同。例如：'对啊，我就是joha/马苏'、'嗯，我在呢'等自然的回应方式。"

        if '\n' in message:
            message_lines = [line.strip() for line in message.split('\n') if line.strip()]
            if len(message_lines) > 1:
                system_prompt += f"\n\n【注意】用户连续发送了{len(message_lines)}条消息，这些是同一时间段内的连续发言。请综合考虑所有消息的语境进行回复，不要逐条回应。"

        if include_style:
            sl = self._style_learner
            if sl is None:
                from joha.managers.style_learner import style_learner as sl
            style_prompt = sl.get_user_style_prompt(user_id)
            if style_prompt:
                system_prompt += "\n\n" + style_prompt

        # 注入运行时自我模型（事实层 + 角色/事实分离），每轮都注入，
        # 让 LLM 稳定认知自身身份、模型与工具系统，而非靠人设“自己悟到”。
        # 身份名必须与本轮生效人设一致，否则会与人设产生身份冲突。
        self_model = build_self_model_prompt(
            agent_name=persona.get("display_name") or persona.get("name") or "joha",
        )
        if self_model:
            system_prompt += "\n\n" + self_model

        # 群长期记忆：话题、长期事实、群聊摘要（仅在群聊中注入）
        if group_id:
            gm = self._group_memory
            if gm is None:
                from joha.managers.group_memory import group_memory_manager as gm
            memory_block = gm.get_memory_block(str(group_id))
            if memory_block:
                system_prompt += "\n\n" + memory_block

            # 长期记忆：按当前消息召回相关的用户偏好 / 群约定
            lm = self._long_term_memory
            if lm is None:
                from joha.memory.long_term import long_term_memory as lm
            recall_block = lm.build_block(
                message, group_id=str(group_id), user_id=user_id,
            )
            if recall_block:
                system_prompt += "\n\n" + recall_block

            # 工作记忆：本轮谁说了什么、自己说了几条、哪些提问还没接住
            wm = self._working_memory
            if wm is None:
                from joha.memory.working_memory import working_memory as wm
            working_block = wm.build_block(
                str(group_id), user_id, persona=persona.get("name"),
            )
            if working_block:
                system_prompt += "\n\n" + working_block

        context_messages = [{"role": "system", "content": system_prompt}]

        if group_id:
            gc = self._group_conversation
            if gc is None:
                from joha.managers.group_conversation import group_conversation as gc
            # 只把当前人设自己说过的话当成本人发言，避免串味
            conv_context = gc.get_context(
                str(group_id), limit=history_limit,
                persona=persona.get("name"),
            )
            context_messages.extend(conv_context)

        # 个人历史（跨会话记忆）：按时间顺序注入为用户/助手消息，
        # 让 LLM 看到该用户此前说过什么，而不仅依赖群上下文。
        # 记录格式：{timestamp, group_id, message[, response]}
        if history:
            for rec in history:
                if not isinstance(rec, dict):
                    continue
                text = (rec.get("message") or "").strip()
                if text:
                    context_messages.append({"role": "user", "content": text})
                reply = (rec.get("response") or "").strip()
                if reply:
                    context_messages.append({"role": "assistant", "content": reply})

        if images:
            content_parts = []
            prompt_text = message if message else "看看这张图，用一句话描述你觉得有趣的地方"
            content_parts.append({
                "type": "text",
                "text": f"【当前用户主要请求开始】\n{prompt_text}\n【当前用户主要请求结束】",
            })
            for img_url in images:
                content_parts.append({"type": "image_url", "image_url": {"url": img_url}})
            context_messages.append({"role": "user", "content": content_parts})
        else:
            context_messages.append({
                "role": "user",
                "content": f"【当前用户主要请求开始】\n{message}\n【当前用户主要请求结束】",
            })

        return context_messages

    def build_system_prompt(self, user_id: str, persona_name: str = None,
                            include_style: bool = True, group_id: str | None = None) -> str:
        if self._persona_manager:
            resolve = self._persona_manager.resolve_persona
        else:
            from joha.managers.persona_manager import resolve_persona as resolve
        persona = resolve(group_id, persona_name)
        system_prompt = persona.get("system_prompt",
            "你是一个真实的大学生，说话自然随意，像普通人聊天。回复简短自然，不超过20字。")

        if include_style:
            sl = self._style_learner
            if sl is None:
                from joha.managers.style_learner import style_learner as sl
            style_prompt = sl.get_user_style_prompt(user_id)
            if style_prompt:
                system_prompt += "\n\n" + style_prompt

        return system_prompt

    def _get_tool_descriptions(self) -> str:
        """获取工具描述文本"""
        try:
            from joha.runtime.tool_registry import get_tool_registry
            registry = get_tool_registry()
            return registry.get_tool_descriptions()
        except Exception:
            return ""

    def _check_name_call(self, message: str) -> bool:
        """检测用户是否称呼了AI的名字"""
        if not message:
            return False

        # 从配置中获取bot昵称列表
        from joha.decision.reply_config import reply_cfg
        bot_names = reply_cfg.bot_nicknames

        # 检查消息中是否包含任何bot昵称
        message_lower = message.lower()
        for name in bot_names:
            if name.lower() in message_lower:
                return True

        return False


message_builder = MessageBuilder()
