"""
日志配置模块
- tprint：直接 print 到终端 + 写入 joha.log
- NoticeHandler：WARNING+ 级别输出到 stderr
- 日志文件统一写入 joha.log（按天滚动）
"""
import contextlib
import logging
import sys
import time
from logging.handlers import TimedRotatingFileHandler
from pathlib import Path

from joha.config.paths import LOG_DIR

JOHA_LOG_DIR = LOG_DIR
MAIN_LOG_FILE = "joha.log"
MIGRATION_MARKER = ".merged_to_joha_log"
OLD_LOG_PREFIXES = ("ai.log", "decision.log", "terminal.log", "johalog.log", "db.log", "network.log")
RESERVED_LOG_RECORD_KEYS = set(logging.LogRecord("", 0, "", 0, "", (), None).__dict__.keys())
_DROP_CACHE: dict[tuple[str, str], float] = {}
# 防止长时间运行的去重缓存无限膨胀：超过上限时整体清空，
# 只是放弃本周期内未再出现的日志的去重判定，不影响功能。
_DROP_CACHE_MAX_SIZE = 4096


class ContextFormatter(logging.Formatter):

    def format(self, record: logging.LogRecord) -> str:
        base = super().format(record)
        extras = []
        for key, value in sorted(record.__dict__.items()):
            if key in RESERVED_LOG_RECORD_KEYS or key.startswith("_"):
                continue
            extras.append(f"{key}={value}")
        if extras:
            return f"{base} | " + " | ".join(extras)
        return base


def _legacy_log_files(log_path: Path):
    files = []
    for path in log_path.iterdir() if log_path.exists() else []:
        if not path.is_file():
            continue
        name = path.name
        if name == MAIN_LOG_FILE or name.startswith(MAIN_LOG_FILE + "."):
            continue
        if any(name == prefix or name.startswith(prefix + ".") for prefix in OLD_LOG_PREFIXES):
            files.append(path)
    return sorted(files, key=lambda p: (p.stat().st_mtime, p.name))


def migrate_legacy_logs(log_dir: str = JOHA_LOG_DIR) -> bool:
    log_path = Path(log_dir)
    log_path.mkdir(parents=True, exist_ok=True)
    marker = log_path / MIGRATION_MARKER
    if marker.exists():
        return False

    legacy_files = _legacy_log_files(log_path)
    if not legacy_files:
        marker.write_text("no legacy logs\n", encoding="utf-8")
        return False

    archive_dir = log_path / "legacy_merged"
    archive_dir.mkdir(exist_ok=True)
    main_path = log_path / MAIN_LOG_FILE

    with open(main_path, "a", encoding="utf-8") as out:
        out.write("\n━━━━━━━━━━━━━━━━ 旧日志合并开始 ━━━━━━━━━━━━━━━━\n")
        for path in legacy_files:
            out.write(f"\n===== BEGIN LEGACY LOG: {path.name} =====\n")
            try:
                with open(path, encoding="utf-8", errors="replace") as src:
                    content = src.read()
                    out.write(content)
                    if content and not content.endswith("\n"):
                        out.write("\n")
            except Exception as e:
                out.write(f"[迁移失败] {path.name}: {e}\n")
            out.write(f"===== END LEGACY LOG: {path.name} =====\n")
        out.write("━━━━━━━━━━━━━━━━ 旧日志合并结束 ━━━━━━━━━━━━━━━━\n\n")

    moved = []
    for path in legacy_files:
        target = archive_dir / path.name
        try:
            if target.exists():
                target = archive_dir / f"{path.name}.{int(time.time())}"
            path.replace(target)
            moved.append(path.name)
        except OSError as e:
            # 归档失败不影响主流程，但必须留痕，否则旧日志会静默残留
            print(f"[日志迁移] 归档失败 {path.name}: {e}", file=sys.stderr)

    marker.write_text("\n".join(moved) + "\n", encoding="utf-8")
    return True


class MainFileHandler(TimedRotatingFileHandler):

    _shared_handler = None

    @classmethod
    def get(cls, log_path: Path, when: str, interval: int, backup_count: int, level: int):
        if cls._shared_handler is None:
            migrate_legacy_logs(str(log_path))
            handler = cls(
                log_path / MAIN_LOG_FILE,
                when=when,
                interval=interval,
                backupCount=backup_count,
                encoding="utf-8",
            )
            handler.setLevel(level)
            handler.setFormatter(_make_formatter())
            handler.addFilter(DuplicateFilter())
            cls._shared_handler = handler
        return cls._shared_handler


class NoticeHandler(logging.Handler):
    """通知处理器 - 紧急事项输出到 stderr"""

    def emit(self, record: logging.LogRecord) -> None:
        # tprint 已负责终端输出，本处理器仅供非 tprint 的紧急日志捕获
        pass


class DuplicateFilter(logging.Filter):

    def __init__(self, ttl: float = 1.5):
        super().__init__()
        self.ttl = ttl

    def filter(self, record: logging.LogRecord) -> bool:
        key = (record.name, record.getMessage())
        now = time.time()
        last = _DROP_CACHE.get(key, 0.0)
        if len(_DROP_CACHE) >= _DROP_CACHE_MAX_SIZE:
            _DROP_CACHE.clear()
        _DROP_CACHE[key] = now
        return now - last >= self.ttl


def _make_formatter(compact: bool = False) -> logging.Formatter:
    if compact:
        return ContextFormatter(
            fmt="[%(asctime)s] %(levelname).1s %(name)s: %(message)s",
            datefmt="%H:%M:%S",
        )
    return ContextFormatter(
        fmt="%(asctime)s | %(levelname)-7s | %(name)s | %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )


def _clear_handlers(logger: logging.Logger):
    for handler in list(logger.handlers):
        logger.removeHandler(handler)
        with contextlib.suppress(Exception):
            handler.close()


def setup_logger(
    name: str,
    log_dir: str = JOHA_LOG_DIR,
    level: int = logging.INFO,
    when: str = "MIDNIGHT",
    interval: int = 1,
    backup_count: int = 7,
    console: bool = False,
    notice: bool = True,
) -> logging.Logger:
    logger = logging.getLogger(name)
    logger.setLevel(level)
    logger.propagate = False

    if getattr(logger, "_joha_configured", False):
        return logger

    _clear_handlers(logger)
    log_path = Path(log_dir)
    log_path.mkdir(parents=True, exist_ok=True)

    try:
        logger.addHandler(MainFileHandler.get(log_path, when, interval, backup_count, level))
    except (PermissionError, OSError) as e:
        # 文件句柄不可用时不能用 logger（它可能从未成功初始化），
        # 直接走 stderr 留痕，否则日志静默失败、线上无任何线索。
        print(
            f"[日志] 无法初始化文件处理器 {log_path}: {type(e).__name__}: {e}",
            file=sys.stderr,
        )

    if console:
        console_handler = logging.StreamHandler(sys.stdout)
        console_handler.setLevel(level)
        console_handler.setFormatter(_make_formatter(compact=True))
        console_handler.addFilter(DuplicateFilter())
        logger.addHandler(console_handler)

    if notice:
        notice_handler = NoticeHandler(level=logging.WARNING)
        notice_handler.setLevel(logging.WARNING)
        notice_handler.setFormatter(_make_formatter())
        logger.addHandler(notice_handler)

    logger._joha_configured = True
    return logger


def get_logger(name: str) -> logging.Logger:
    return setup_logger(name)


johalog_logger = setup_logger("joha")
ai_logger = setup_logger("ai")
decision_logger = setup_logger("decision")
_terminal_logger = setup_logger("terminal")

# 第三方库日志静音（大量 httpx2/openai 请求日志，项目自己处理）
for _noisy_logger in (
    "httpx",
    "httpx2",
    "openai",
    "openai._base_client",
    "httpcore",
    "httpcore2",
    "urllib3",
):
    logging.getLogger(_noisy_logger).setLevel(logging.WARNING)

db_logger = johalog_logger
network_logger = johalog_logger


def _safe_extra(kwargs: dict) -> dict:
    safe = {}
    for key, value in kwargs.items():
        if key in RESERVED_LOG_RECORD_KEYS or key == "message":
            safe[f"ctx_{key}"] = value
        else:
            safe[key] = value
    return safe


def log_message(
    logger: logging.Logger,
    level: str,
    message: str,
    **kwargs
) -> None:
    log_method = getattr(logger, level.lower(), logger.info)
    log_method(message, extra=_safe_extra(kwargs) if kwargs else None)


def tprint(level: str, *args, module: str = "", **kwargs):
    msg = " ".join(str(a) for a in args)

    # 从消息中提取模块标识（如果未提供）
    if not module:
        # 尝试从消息中提取 [模块名] 格式的标识
        import re
        match = re.match(r'\[([^\]]+)\]', msg.strip())
        if match:
            module = match.group(1)
            # 移除消息中的模块标识
            msg = msg[match.end():].strip()
        else:
            module = "系统"

    # 获取时间戳
    from datetime import datetime
    timestamp = datetime.now().strftime("%H:%M:%S")

    # 根据级别设置类型和颜色
    if level == "error":
        header = "错误"
        color = "\033[91m"
        icon = "✗"
    elif level in ("warning", "warn"):
        header = "警告"
        color = "\033[93m"
        icon = "⚠"
    elif level == "info":
        header = "信息"
        color = "\033[96m"
        icon = "ℹ"
    elif level == "success":
        header = "成功"
        color = "\033[92m"
        icon = "✓"
    else:
        header = "调试"
        color = "\033[2m"
        icon = "⚙"

    # 格式化输出：[时间] [模块] [类型] 内容
    formatted_msg = f"\033[2m[{timestamp}]\033[0m \033[94m[{module}]\033[0m {color}[{header}]\033[0m {icon} {msg}"

    # 直达终端（可靠输出）
    if level in ("error", "warning", "warn"):
        print(formatted_msg, file=sys.stderr, flush=True)
    else:
        print(formatted_msg, flush=True)

    # 同时写入日志文件
    log_method = getattr(_terminal_logger, level.lower(), _terminal_logger.info)
    log_method(msg, extra=_safe_extra(kwargs) if kwargs else None)


def log_event(category: str, level: str, message: str, **kwargs):
    mapping = {
        "ai": ai_logger,
        "decision": decision_logger,
        "terminal": _terminal_logger,
        "joha": johalog_logger,
        "db": johalog_logger,
        "network": johalog_logger,
    }
    logger = mapping.get(category, johalog_logger)
    log_message(logger, level, message, **kwargs)
