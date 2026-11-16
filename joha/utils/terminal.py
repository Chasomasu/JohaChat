"""
终端输出管理模块
统一管理所有终端提示，格式：[时间] [触发板块] [分类] [状态值] 内容

- 触发板块：产生此日志的组件层级（适配器、AI、决策、连接...）
- 分类：具体操作（群聊、私聊、请求、响应、判定、发送...）
- 状态值：操作结果（成功、正常、警告、错误、调试）
"""

from __future__ import annotations

import sys
import time
from dataclasses import dataclass
from datetime import datetime
from enum import Enum


class Color(Enum):
    """ANSI 颜色代码"""
    # 基础颜色
    BLACK = "\033[30m"
    RED = "\033[31m"
    GREEN = "\033[32m"
    YELLOW = "\033[33m"
    BLUE = "\033[34m"
    MAGENTA = "\033[35m"
    CYAN = "\033[36m"
    WHITE = "\033[37m"

    # 亮色
    BRIGHT_RED = "\033[91m"
    BRIGHT_GREEN = "\033[92m"
    BRIGHT_YELLOW = "\033[93m"
    BRIGHT_BLUE = "\033[94m"
    BRIGHT_MAGENTA = "\033[95m"
    BRIGHT_CYAN = "\033[96m"

    # 背景色
    BG_RED = "\033[41m"
    BG_GREEN = "\033[42m"
    BG_YELLOW = "\033[43m"
    BG_BLUE = "\033[44m"
    BG_MAGENTA = "\033[45m"
    BG_CYAN = "\033[46m"

    # 样式
    BOLD = "\033[1m"
    DIM = "\033[2m"
    ITALIC = "\033[3m"
    UNDERLINE = "\033[4m"
    BLINK = "\033[5m"
    RESET = "\033[0m"


class Icon(Enum):
    """终端图标（使用 Unicode 字符）"""
    # 状态图标
    SUCCESS = "✓"
    ERROR = "✗"
    WARNING = "⚠"
    INFO = "ℹ"
    DEBUG = "⚙"

    # 消息类型
    MESSAGE = "💬"
    GROUP = "👥"
    PRIVATE = "👤"
    BOT = "🤖"
    SYSTEM = "🔧"

    # 连接状态
    CONNECTED = "🟢"
    DISCONNECTED = "🔴"
    RECONNECTING = "🔄"
    LOADING = "⏳"

    # 功能图标
    COMMAND = "⌘"
    SEARCH = "🔍"
    TOOL = "🛠"
    AI = "🧠"
    DECISION = "📊"
    LEARN = "📚"
    STYLE = "🎨"
    COOLDOWN = "⏱"

    # 特殊
    ARROW_RIGHT = "→"
    ARROW_LEFT = "←"
    ARROW_UP = "↑"
    ARROW_DOWN = "↓"
    DOT = "●"
    STAR = "★"
    HEART = "♥"
    LIGHTNING = "⚡"
    ROCKET = "🚀"
    SPARKLE = "✨"


@dataclass
class TerminalTheme:
    """终端主题配置"""
    primary: Color = Color.BRIGHT_CYAN
    secondary: Color = Color.BRIGHT_BLUE
    accent: Color = Color.BRIGHT_MAGENTA

    success: Color = Color.BRIGHT_GREEN
    error: Color = Color.BRIGHT_RED
    warning: Color = Color.BRIGHT_YELLOW
    info: Color = Color.BRIGHT_CYAN
    debug: Color = Color.DIM

    user_message: Color = Color.WHITE
    bot_message: Color = Color.BRIGHT_GREEN
    system_message: Color = Color.BRIGHT_YELLOW

    timestamp: Color = Color.DIM
    highlight: Color = Color.BRIGHT_MAGENTA
    muted: Color = Color.DIM


# 默认主题
DEFAULT_THEME = TerminalTheme()


class Terminal:
    """终端输出管理器 - 统一格式：[时间] [触发板块] [分类] [状态值] 内容"""

    def __init__(self, theme: TerminalTheme | None = None):
        self.theme = theme or DEFAULT_THEME
        self._start_time = time.time()
        self._message_count = 0

    def _get_timestamp(self) -> str:
        return datetime.now().strftime("%H:%M:%S")

    def _get_uptime(self) -> str:
        uptime = int(time.time() - self._start_time)
        if uptime < 60:
            return f"{uptime}s"
        elif uptime < 3600:
            return f"{uptime // 60}m {uptime % 60}s"
        else:
            return f"{uptime // 3600}h {(uptime % 3600) // 60}m"

    def _print(self, *args, **kwargs) -> None:
        print(*args, **kwargs, flush=True)

    def _make_prefix(self, module: str, category: str, status: str, color: Color) -> str:
        """构造前缀 [时间] [模块] [分类] [状态]"""
        timestamp = self._get_timestamp()
        return (
            f"{self.theme.timestamp.value}[{timestamp}]{Color.RESET.value} "
            f"{Color.BRIGHT_BLUE.value}[{module}]{Color.RESET.value} "
            f"{Color.BRIGHT_CYAN.value}[{category}]{Color.RESET.value} "
            f"{color.value}[{status}]{Color.RESET.value}"
        )

    # ── 通用日志方法 ──

    def success(self, message: str, module: str = "系统") -> None:
        prefix = self._make_prefix(module, "通用", "成功", self.theme.success)
        self._print(f"{prefix} {Icon.SUCCESS.value} {message}")

    def error(self, message: str, module: str = "系统") -> None:
        prefix = self._make_prefix(module, "通用", "错误", self.theme.error)
        self._print(f"{prefix} {Icon.ERROR.value} {message}", file=sys.stderr)

    def warning(self, message: str, module: str = "系统") -> None:
        prefix = self._make_prefix(module, "通用", "警告", self.theme.warning)
        self._print(f"{prefix} {Icon.WARNING.value} {message}")

    def info(self, message: str, module: str = "系统") -> None:
        prefix = self._make_prefix(module, "通用", "正常", self.theme.info)
        self._print(f"{prefix} {Icon.INFO.value} {message}")

    def debug(self, message: str, module: str = "系统") -> None:
        prefix = self._make_prefix(module, "通用", "调试", self.theme.debug)
        self._print(f"{prefix} {Icon.DEBUG.value} {message}")

    # ── 消息收发 ──

    def group_message(self, group_id: str, user_name: str, user_id: str, message: str) -> None:
        self._message_count += 1
        prefix = self._make_prefix("适配器", "群聊", "正常", self.theme.info)
        group = f"{Color.BRIGHT_YELLOW.value}[群{group_id}]{Color.RESET.value}"
        user = f"{Color.BRIGHT_CYAN.value}{user_name}{Color.RESET.value}"
        uid = f"{self.theme.timestamp.value}({user_id}){Color.RESET.value}"
        self._print(f"{prefix} {Icon.GROUP.value} {group} {user}{uid}: {message}")

    def private_message(self, user_name: str, user_id: str, message: str) -> None:
        self._message_count += 1
        prefix = self._make_prefix("适配器", "私聊", "正常", self.theme.info)
        user = f"{Color.BRIGHT_CYAN.value}{user_name}{Color.RESET.value}"
        uid = f"{self.theme.timestamp.value}({user_id}){Color.RESET.value}"
        self._print(f"{prefix} {Icon.PRIVATE.value} {user}{uid}: {message}")

    def bot_reply(self, target: str, message: str) -> None:
        prefix = self._make_prefix("适配器", "发送", "正常", self.theme.bot_message)
        arrow = f"{Color.BRIGHT_GREEN.value}{Icon.ARROW_RIGHT.value}{Color.RESET.value}"
        self._print(f"{prefix} {Icon.BOT.value} {arrow} [{target}] {message}")

    # ── 连接状态 ──

    def connecting(self, url: str) -> None:
        prefix = self._make_prefix("连接", "连接", "正常", self.theme.warning)
        self._print(f"{prefix} {Icon.LOADING.value} 正在连接到 {Color.BRIGHT_CYAN.value}{url}{Color.RESET.value}...")

    def connected(self, url: str) -> None:
        prefix = self._make_prefix("连接", "连接", "成功", self.theme.success)
        self._print(f"{prefix} {Icon.CONNECTED.value} 已连接到 {Color.BRIGHT_CYAN.value}{url}{Color.RESET.value}")

    def disconnected(self, reason: str = "") -> None:
        prefix = self._make_prefix("连接", "连接", "错误", self.theme.error)
        msg = "连接已断开"
        if reason:
            msg += f": {reason}"
        self._print(f"{prefix} {Icon.DISCONNECTED.value} {msg}")

    def reconnecting(self, attempt: int, max_attempts: int) -> None:
        prefix = self._make_prefix("连接", "重连", "正常", self.theme.warning)
        progress = f"{Color.BRIGHT_CYAN.value}[{attempt}/{max_attempts}]{Color.RESET.value}"
        self._print(f"{prefix} {Icon.RECONNECTING.value} 尝试重连 {progress}...")

    def reconnect_failed(self, max_attempts: int) -> None:
        prefix = self._make_prefix("连接", "重连", "错误", self.theme.error)
        self._print(f"{prefix} {Icon.ERROR.value} 重连失败，已达到最大重试次数 ({max_attempts})", file=sys.stderr)

    # ── AI 请求与响应 ──

    def ai_request(self, provider: str, model: str) -> None:
        prefix = self._make_prefix("AI", "请求", "正常", self.theme.info)
        provider_info = f"{Color.BRIGHT_CYAN.value}{provider}{Color.RESET.value}"
        model_info = f"{Color.BRIGHT_BLUE.value}{model}{Color.RESET.value}"
        self._print(f"{prefix} {Icon.AI.value} {provider_info} / {model_info}")

    def ai_response(self, tokens: int, latency: float) -> None:
        prefix = self._make_prefix("AI", "响应", "成功", self.theme.success)
        token_info = f"{Color.BRIGHT_CYAN.value}{tokens} tokens{Color.RESET.value}"
        latency_info = f"{Color.BRIGHT_YELLOW.value}{latency:.2f}s{Color.RESET.value}"
        self._print(f"{prefix} {Icon.AI.value} {token_info}, 耗时 {latency_info}")

    # ── 决策 ──

    def decision(self, probability: float, threshold: float, action: str) -> None:
        prefix = self._make_prefix("决策", "判定", "正常", self.theme.info)
        if probability >= threshold:
            prob_color = Color.BRIGHT_GREEN
        elif probability >= threshold * 0.7:
            prob_color = Color.BRIGHT_YELLOW
        else:
            prob_color = Color.BRIGHT_RED
        prob_str = f"{prob_color.value}{probability:.3f}{Color.RESET.value}"
        threshold_str = f"{Color.BRIGHT_CYAN.value}{threshold:.3f}{Color.RESET.value}"
        action_str = f"{Color.BRIGHT_MAGENTA.value}{action}{Color.RESET.value}"
        indicator = f"{Color.BRIGHT_GREEN.value}✓{Color.RESET.value}" if probability >= threshold else f"{Color.BRIGHT_RED.value}✗{Color.RESET.value}"
        self._print(f"{prefix} {Icon.DECISION.value} 概率={prob_str} 阈值={threshold_str} 动作={action_str} {indicator}")

    # ── 工具 ──

    def tool_call(self, tool_name: str, query: str) -> None:
        prefix = self._make_prefix("工具", "调用", "正常", self.theme.info)
        tool = f"{Color.BRIGHT_CYAN.value}{tool_name}{Color.RESET.value}"
        self._print(f"{prefix} {Icon.TOOL.value} {tool} - {query}")

    def tool_result(self, tool_name: str, success: bool, result_preview: str = "") -> None:
        status = "成功" if success else "失败"
        color = self.theme.success if success else self.theme.error
        icon = f"{color.value}{Icon.SUCCESS.value if success else Icon.ERROR.value}{Color.RESET.value}"
        prefix = self._make_prefix("工具", "结果", status, color)
        tool = f"{Color.BRIGHT_CYAN.value}{tool_name}{Color.RESET.value}"
        msg = f"{prefix} {icon} {tool}"
        if result_preview:
            msg += f": {result_preview[:50]}..."
        self._print(msg)

    # ── 学习系统 ──

    def learning(self, user_id: str, style_info: str = "") -> None:
        prefix = self._make_prefix("学习", "记录", "正常", self.theme.info)
        user = f"{Color.BRIGHT_CYAN.value}{user_id}{Color.RESET.value}"
        msg = f"{prefix} {Icon.LEARN.value} 用户 {user}"
        if style_info:
            msg += f" - {style_info}"
        self._print(msg)

    def style_update(self, user_id: str, traits: list[str]) -> None:
        prefix = self._make_prefix("风格", "更新", "正常", self.theme.info)
        user = f"{Color.BRIGHT_CYAN.value}{user_id}{Color.RESET.value}"
        traits_str = ", ".join(traits[:3])
        if len(traits) > 3:
            traits_str += f" +{len(traits) - 3}"
        self._print(f"{prefix} {Icon.STYLE.value} {user} - {traits_str}")

    # ── 冷却 ──

    def cooldown(self, user_id: str, remaining: float) -> None:
        prefix = self._make_prefix("冷却", "等待", "正常", self.theme.warning)
        user = f"{Color.BRIGHT_CYAN.value}{user_id}{Color.RESET.value}"
        time_str = f"{Color.BRIGHT_YELLOW.value}{remaining:.1f}s{Color.RESET.value}"
        self._print(f"{prefix} {Icon.COOLDOWN.value} {user} 剩余 {time_str}")

    # ── 命令 ──

    def command(self, command: str, user_id: str) -> None:
        prefix = self._make_prefix("命令", "执行", "正常", self.theme.info)
        cmd = f"{Color.BRIGHT_CYAN.value}{command}{Color.RESET.value}"
        user = f"{Color.BRIGHT_YELLOW.value}{user_id}{Color.RESET.value}"
        self._print(f"{prefix} {Icon.COMMAND.value} {cmd} (来自 {user})")

    # ── 启停与状态 ──

    def startup(self, bot_name: str, version: str) -> None:
        self._print()
        self._print(f"{Color.BRIGHT_CYAN.value}{'═' * 60}{Color.RESET.value}")
        self._print(f"{Color.BRIGHT_GREEN.value}{Icon.ROCKET.value} {bot_name} v{version} 启动中...{Color.RESET.value}")
        self._print(f"{Color.BRIGHT_CYAN.value}{'═' * 60}{Color.RESET.value}")
        self._print()

    def startup_complete(self) -> None:
        self._print()
        self._print(f"{Color.BRIGHT_CYAN.value}{'═' * 60}{Color.RESET.value}")
        self._print(f"{Color.BRIGHT_GREEN.value}{Icon.SPARKLE.value} 启动完成！等待消息中...{Color.RESET.value}")
        self._print(f"{Color.BRIGHT_CYAN.value}{'═' * 60}{Color.RESET.value}")
        self._print()

    def shutdown(self) -> None:
        self._print()
        self._print(f"{Color.BRIGHT_CYAN.value}{'═' * 60}{Color.RESET.value}")
        self._print(f"{Color.BRIGHT_YELLOW.value}{Icon.SYSTEM.value} 正在关闭...{Color.RESET.value}")
        uptime = self._get_uptime()
        self._print(f"{Color.BRIGHT_CYAN.value}运行时间: {uptime} | 处理消息: {self._message_count}{Color.RESET.value}")
        self._print(f"{Color.BRIGHT_CYAN.value}{'═' * 60}{Color.RESET.value}")
        self._print()

    def status_bar(self, connected: bool, uptime: str, messages: int, memory: str = "") -> None:
        prefix = self._make_prefix("状态", "运行", "正常", self.theme.info)
        if connected:
            status_icon = f"{Color.BRIGHT_GREEN.value}{Icon.CONNECTED.value}{Color.RESET.value}"
            status_text = f"{Color.BRIGHT_GREEN.value}已连接{Color.RESET.value}"
        else:
            status_icon = f"{Color.BRIGHT_RED.value}{Icon.DISCONNECTED.value}{Color.RESET.value}"
            status_text = f"{Color.BRIGHT_RED.value}断开{Color.RESET.value}"
        msg_count = f"{Color.BRIGHT_CYAN.value}{messages}{Color.RESET.value}"
        uptime_str = f"{Color.BRIGHT_YELLOW.value}{uptime}{Color.RESET.value}"
        info_parts = [f"状态: {status_icon} {status_text}", f"运行: {uptime_str}", f"消息: {msg_count}"]
        if memory:
            info_parts.append(f"内存: {memory}")
        info = " | ".join(info_parts)
        self._print(f"{prefix} {Icon.SYSTEM.value} {info}")

    def separator(self, char: str = "─", length: int = 40) -> None:
        self._print(f"{self.theme.timestamp.value}{char * length}{Color.RESET.value}")

    def blank(self, lines: int = 1) -> None:
        for _ in range(lines):
            self._print()


# 全局终端实例
terminal = Terminal()


# 便捷函数
def tprint(level: str, *args, module: str = "", **kwargs) -> None:
    """兼容旧版 tprint 的包装函数"""
    msg = " ".join(str(a) for a in args)
    if not module:
        import re
        match = re.match(r'\[([^\]]+)\]', msg.strip())
        if match:
            module = match.group(1)
            msg = msg[match.end():].strip()
        else:
            module = "系统"
    if level == "error":
        terminal.error(msg, module)
    elif level in ("warning", "warn"):
        terminal.warning(msg, module)
    elif level == "info":
        terminal.info(msg, module)
    elif level == "success":
        terminal.success(msg, module)
    elif level == "debug":
        terminal.debug(msg, module)
    else:
        terminal.info(msg, module)


# 导出
__all__ = [
    "Color",
    "Icon",
    "TerminalTheme",
    "Terminal",
    "terminal",
    "tprint",
    "DEFAULT_THEME",
]
