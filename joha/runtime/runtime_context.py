"""
运行时上下文
集中管理启动期注入的运行参数，避免业务模块硬编码。
"""
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from typing import Any


@dataclass
class RuntimeContext:
    bot_uin: int = 0


@dataclass
class AppContext:
    """应用级依赖容器，逐步替代业务模块中的全局单例直连。"""
    config: Any
    generator: Any
    message_builder: Any
    learning_service: Any
    vision_service: Any
    history_manager: Any
    group_conversation: Any
    user_profile_manager: Any
    group_mode_config: Any
    group_memory: Any
    tool_registry: Any
    decision_pipeline: Any
    cooldown_manager: Any
    group_state_manager: Any
    style_learner: Any
    message_engine: Any = field(default=None)
    # 专用线程池，避免 LLM 调用占用 Python 默认全局线程池
    llm_executor: Any = field(default_factory=lambda: ThreadPoolExecutor(max_workers=8, thread_name_prefix="llm"))
    vision_executor: Any = field(default_factory=lambda: ThreadPoolExecutor(max_workers=4, thread_name_prefix="vision"))
    merge_executor: Any = field(default_factory=lambda: ThreadPoolExecutor(max_workers=2, thread_name_prefix="merge"))

    def shutdown(self):
        """优雅关闭所有线程池"""
        for attr in ("llm_executor", "vision_executor", "merge_executor"):
            ex = getattr(self, attr, None)
            if ex and hasattr(ex, "shutdown"):
                ex.shutdown(wait=True)


def create_app_context() -> AppContext:
    """创建默认应用上下文。

    使用局部导入避免模块初始化期循环依赖。
    """
    from joha.ai.generator import generator
    from joha.config.config_manager import config
    from joha.decision import cooldown_manager, get_decision_pipeline
    from joha.decision.group_state import group_state_manager
    from joha.managers.group_conversation import group_conversation
    from joha.managers.group_memory import group_memory_manager
    from joha.managers.group_mode import group_mode_config
    from joha.managers.history_manager import history_manager
    from joha.managers.persona_manager import persona_manager
    from joha.managers.style_learner import style_learner
    from joha.managers.user_profile import user_profile_manager
    from joha.memory.long_term import long_term_memory
    from joha.memory.working_memory import working_memory
    from joha.messaging.message_builder import MessageBuilder
    from joha.messaging.vision_service import vision_service
    from joha.runtime.tool_registry import get_tool_registry
    injected_builder = MessageBuilder(
        style_learner=style_learner,
        group_conversation=group_conversation,
        persona_manager=persona_manager,
        group_memory=group_memory_manager,
        working_memory=working_memory,
        long_term_memory=long_term_memory,
    )

    registry = get_tool_registry()
    registry.auto_discover()

    learning_service = get_learning_service()

    return AppContext(
        config=config,
        generator=generator,
        message_builder=injected_builder,
        learning_service=learning_service,
        vision_service=vision_service,
        history_manager=history_manager,
        group_conversation=group_conversation,
        user_profile_manager=user_profile_manager,
        group_mode_config=group_mode_config,
        group_memory=group_memory_manager,
        tool_registry=registry,
        decision_pipeline=get_decision_pipeline(),
        cooldown_manager=cooldown_manager,
        group_state_manager=group_state_manager,
        style_learner=style_learner,
    )


# ── 消息引擎访问器（依赖倒置）────────────────────────────────────
# 上层 engine 在创建单例后注册自身，供下层（如 commands）取用，
# 避免下层反向导入 joha.engine 造成双向依赖。类比 get_tool_registry()。
_message_engine = None


def register_message_engine(engine) -> None:
    """由 engine 层在创建全局单例后调用，完成注册。"""
    global _message_engine
    _message_engine = engine


def get_message_engine():
    """获取全局消息引擎实例（尚未注册时返回 None）。"""
    return _message_engine


# ── 学习服务访问器（依赖倒置）────────────────────────────────────
# 上层 engine 在创建单例后注册自身，供下层（runtime 装配）取用，
# 避免下层反向导入 joha.engine 造成依赖倒置违背。
_learning_service = None


def register_learning_service(service) -> None:
    """由 engine 层在创建全局单例后调用，完成注册。"""
    global _learning_service
    _learning_service = service


def get_learning_service():
    """获取全局学习服务实例（尚未注册时返回 None）。"""
    return _learning_service


# ── Bot API 访问器（依赖倒置）────────────────────────────────────
# run.py 创建 OneBotAdapter 后注册 bot.api，供工具层调用协议端接口
# （如群打卡 set_group_sign），避免 tools 反向依赖 adapter 启动链路。
_bot_api = None


def register_bot_api(api) -> None:
    """由启动入口在适配器创建后调用，注册全局 Bot API。"""
    global _bot_api
    _bot_api = api


def get_bot_api():
    """获取全局 Bot API 实例（尚未注册时返回 None）。"""
    return _bot_api


runtime_context = RuntimeContext()
