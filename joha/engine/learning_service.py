"""
消息学习服务：记录历史、群对话、风格和用户画像。
"""

from joha.config.logger import johalog_logger
from joha.managers.group_conversation import group_conversation
from joha.managers.history_manager import history_manager
from joha.managers.style_learner import style_learner
from joha.managers.user_profile import user_profile_manager
from joha.memory.long_term import extract_explicit_memory, long_term_memory
from joha.runtime.runtime_context import register_learning_service


class LearningService:
    def __init__(self):
        self.learned_messages = 0

    def learn_message(self, userid: str, message: str, group_id: str | None = None) -> bool:
        try:
            history_manager.add_message(userid, message, group_id=group_id)

            if group_id:
                group_conversation.add_user_message(str(group_id), userid, message)

            self._remember_explicit(userid, message, group_id)

            style_learner.learn_from_message(userid, message)

            sentiment = self._analyze_sentiment(message)
            is_question = "?" in message or "？" in message or any(w in message for w in ["什么", "怎么", "为什么", "如何", "哪"])

            user_profile_manager.record_message(
                user_id=userid,
                message=message,
                group_id=group_id,
                is_question=is_question,
                sentiment=sentiment,
            )

            self.learned_messages += 1
            johalog_logger.debug(f"[学习] 记录用户 {userid} 的消息并学习风格")
            return True
        except Exception as e:
            johalog_logger.error(f"学习失败：{e}", exc_info=True)
            return False

    @staticmethod
    def _remember_explicit(userid: str, message: str, group_id: str | None) -> None:
        """识别“记住/我叫/喜欢”等明确表达，写入长期记忆。"""
        try:
            extracted = extract_explicit_memory(message)
            if not extracted:
                return
            scope = extracted["scope"]
            if scope == "group" and not group_id:
                scope = "user"
            scope_id = str(group_id) if scope == "group" and group_id else str(userid)
            long_term_memory.remember(
                extracted["content"],
                scope=scope,
                scope_id=scope_id,
                kind=extracted["kind"],
                user_id=userid,
                group_id=group_id,
                source="explicit",
            )
        except Exception as e:
            johalog_logger.debug(f"[长期记忆] 写入失败: {e}")

    @staticmethod
    def _analyze_sentiment(text: str) -> float:
        positive_words = ["开心", "高兴", "喜欢", "爱", "好", "棒", "赞", "谢谢", "感谢", "哈哈", "嘻嘻", "😊", "😄", "❤️", "👍"]
        negative_words = ["难过", "伤心", "讨厌", "恨", "坏", "差", "烦", "生气", "愤怒", "😢", "😡", "💔", "👎", "无语", "失望"]

        text_lower = text.lower()
        positive_count = sum(1 for w in positive_words if w in text_lower)
        negative_count = sum(1 for w in negative_words if w in text_lower)

        total = positive_count + negative_count
        if total == 0:
            return 0.0

        return (positive_count - negative_count) / total


learning_service = LearningService()

# 注册到运行时访问器：供下层（runtime 装配）免于反向导入本模块
register_learning_service(learning_service)
