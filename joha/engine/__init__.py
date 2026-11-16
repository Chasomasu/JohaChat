"""应用编排层：消息引擎、消息处理器、队列驱动与学习服务。

依赖方向：engine → messaging（Pipeline / 队列 / 上下文构建）→ 更底层模块。
messaging 等下层包不得反向导入本包。
"""
from joha.engine.learning_service import LearningService, learning_service
from joha.engine.message_handler import MessageHandler, message_handler
from joha.engine.queue_processor import start_expired_queue_processor
from joha.engine.service import MessageEngine, message_engine, message_service

__all__ = [
    "message_engine",
    "MessageEngine",
    "message_service",
    "learning_service",
    "LearningService",
    "message_handler",
    "MessageHandler",
    "start_expired_queue_processor",
]
