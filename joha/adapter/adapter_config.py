"""
配置模块
YAML 配置管理、环境变量加载与日志系统，全部采用强类型声明
"""
from __future__ import annotations

import logging
import logging.handlers
import os
from datetime import datetime
from pathlib import Path
from typing import Any, Final, TypeAlias

import yaml

from joha.adapter.backends import DEFAULT_BACKEND, get_backend
from joha.config.paths import CONNECTION_FILE

# ---- 类型别名 ----
YamlConfig: TypeAlias = dict[str, Any]


class ConfigManager:
    """YAML 配置管理器"""

    def __init__(self, config_path: str | None = None) -> None:
        """初始化配置管理器

        Args:
            config_path: 配置文件路径，默认指向项目根目录下的 config/connection.yaml
        """
        if config_path is None:
            config_path = CONNECTION_FILE
        _raw: Path = Path(config_path)
        if not _raw.is_absolute():
            # 相对路径解析到项目根目录
            _raw = Path(__file__).parent.parent.parent / _raw
        self.config_path: Path = _raw
        self.config: YamlConfig = {}
        self._load_config()

    def _load_config(self) -> None:
        """加载配置文件"""
        if self.config_path.exists():
            try:
                with open(self.config_path, encoding="utf-8") as f:
                    loaded: Any = yaml.safe_load(f)
                    self.config = loaded if isinstance(loaded, dict) else {}
            except Exception as e:
                print(f"[配置] 加载失败: {e}，使用空配置")
                self.config = {}
        else:
            self.config = {}

    def _save_config(self) -> None:
        """保存配置文件"""
        try:
            self.config_path.parent.mkdir(parents=True, exist_ok=True)
            with open(self.config_path, "w", encoding="utf-8") as f:
                yaml.dump(
                    self.config,
                    f,
                    default_flow_style=False,
                    allow_unicode=True,
                    sort_keys=False,
                )
        except Exception as e:
            print(f"[配置] 保存失败: {e}")

    # ---- 通用读写 ----

    def get(self, key: str, default: Any = None) -> Any:
        """获取配置值（支持点号分隔路径）

        Args:
            key: 配置键，如 'napcat.ws_uri'
            default: 默认值

        Returns:
            配置值
        """
        keys: list[str] = key.split(".")
        value: Any = self.config

        for k in keys:
            if isinstance(value, dict):
                value = value.get(k)
            else:
                return default

        return value if value is not None else default

    def set(self, key: str, value: Any) -> None:
        """设置配置值（支持点号分隔路径）

        Args:
            key: 配置键
            value: 配置值
        """
        keys: list[str] = key.split(".")
        current: Any = self.config

        for k in keys[:-1]:
            if k not in current:
                current[k] = {}
            current = current[k]

        current[keys[-1]] = value

    def save(self) -> None:
        """保存配置到文件"""
        self._save_config()

    def reload(self) -> None:
        """重新加载配置"""
        self._load_config()

    def show(self) -> None:
        """显示当前配置"""
        print("\n" + "=" * 50)
        print("  当前配置")
        print("=" * 50)
        print(
            yaml.dump(
                self.config,
                default_flow_style=False,
                allow_unicode=True,
                sort_keys=False,
            )
        )
        print("=" * 50 + "\n")

    # ==================== NapCat 配置 ====================

    def set_bot_uin(self, bot_uin: str) -> None:
        """设置机器人 QQ 号"""
        self.set("bt_uin", bot_uin)
        self._save_config()

    def set_root(self, root: str) -> None:
        """设置根账号"""
        self.set("napcat.root", root)
        self._save_config()

    def set_ws_uri(self, ws_uri: str) -> None:
        """设置 WebSocket URI"""
        self.set("napcat.ws_uri", ws_uri)
        self._save_config()

    def set_ws_token(self, ws_token: str) -> None:
        """设置 WebSocket Token"""
        self.set("napcat.ws_token", ws_token)
        self._save_config()

    def set_napcat_dir(self, napcat_dir: str) -> None:
        """设置 NapCat 目录"""
        self.set("napcat.napcat_dir", napcat_dir)
        self._save_config()

    def set_auto_start(self, auto_start: bool) -> None:
        """设置是否自动启动 NapCat"""
        self.set("napcat.auto_start", auto_start)
        self._save_config()

    # ==================== 适配器后端选择 ====================

    def get_backend_name(self) -> str:
        """获取当前适配器后端名（顶层 `adapter` 字段，缺省为默认后端）"""
        return get_backend(self.get("adapter") or DEFAULT_BACKEND).name

    def set_backend(self, name: str) -> None:
        """切换适配器后端"""
        self.set("adapter", get_backend(name).name)
        self._save_config()

    def get_ws_uri(self) -> str:
        """获取当前后端的 WebSocket 地址（缺省回落到后端默认值）

        多实例模式（`<section>.instances` 存在）时，按 `active_instance` 取值。
        """
        backend = get_backend(self.get_backend_name())
        instances = self.get_instances()
        if instances:
            inst = instances.get(self.get_active_instance_name(), {})
            return inst.get("ws_uri") or backend.default_ws_uri
        return self.get(f"{backend.config_section}.ws_uri") or backend.default_ws_uri

    def get_ws_token(self) -> str:
        """获取当前后端的 WebSocket Token（无则返回空串）

        多实例模式时按 `active_instance` 取值。
        """
        backend = get_backend(self.get_backend_name())
        instances = self.get_instances()
        if instances:
            inst = instances.get(self.get_active_instance_name(), {})
            return inst.get("ws_token", "") or ""
        return self.get(f"{backend.config_section}.ws_token", "") or ""

    # ==================== 多实例（同后端多账号）====================

    def get_instances(self) -> dict[str, dict]:
        """获取当前后端的实例映射；未配置多实例时返回空 dict。

        兼容单实例写法：只有 `<section>.ws_uri` 而没有 `<section>.instances` 时
        返回空 dict，上层沿用旧读取路径。
        """
        backend = get_backend(self.get_backend_name())
        section = self.get(backend.config_section) or {}
        if not isinstance(section, dict):
            return {}
        instances = section.get("instances")
        if not isinstance(instances, dict):
            return {}
        return {
            str(name): (item if isinstance(item, dict) else {})
            for name, item in instances.items()
        }

    def get_active_instance_name(self) -> str:
        """获取当前激活的实例名（未配置多实例时返回空串）。"""
        instances = self.get_instances()
        if not instances:
            return ""
        backend = get_backend(self.get_backend_name())
        active = str(
            self.get(f"{backend.config_section}.active_instance")
            or self.get("active_instance")
            or ""
        )
        if active in instances:
            return active
        return next(iter(instances))

    def set_active_instance(self, name: str) -> bool:
        """切换当前激活实例并持久化到 connection.yaml（写入对应后端分节）。"""
        instances = self.get_instances()
        name = str(name)
        if name not in instances:
            return False
        backend = get_backend(self.get_backend_name())
        self.set(f"{backend.config_section}.active_instance", name)
        self._save_config()
        return True

    def get_instance_bt_uin(self) -> str:
        """获取当前实例的机器人 QQ 号（实例可覆盖顶层 bt_uin）。"""
        instances = self.get_instances()
        if instances:
            inst = instances.get(self.get_active_instance_name(), {})
            if inst.get("bt_uin"):
                return str(inst.get("bt_uin"))
        return str(self.get("bt_uin") or "")

    def get_instance_persona_default(self) -> str:
        """获取当前实例配置的默认人设 id（未配置时返回空串）。"""
        instances = self.get_instances()
        if instances:
            inst = instances.get(self.get_active_instance_name(), {})
            return str(inst.get("persona") or "")
        return ""

    # ==================== 日志配置 ====================

    def set_log_level(self, level: str) -> None:
        """设置日志级别"""
        self.set("logging.level", level)
        self._save_config()

    def set_log_dir(self, log_dir: str) -> None:
        """设置日志目录"""
        self.set("logging.log_dir", log_dir)
        self._save_config()

    # ==================== 其他 ====================

    def set_debug(self, debug: bool) -> None:
        """设置调试模式"""
        self.set("settings.debug", debug)
        self._save_config()


# 全局配置实例
config_manager: ConfigManager = ConfigManager()


# ==================== 环境变量配置类 ====================

class Config:
    """环境变量配置类（兼容旧版）

    所有常量均通过 Final 标记，保证不可覆盖。
    环境变量只在类定义时读取一次，提升性能。
    """

    # NapCat 连接配置
    NAPCAT_WS_URL: Final[str] = os.getenv("NAPCAT_WS_URL", "")
    NAPCAT_ACCESS_TOKEN: Final[str] = os.getenv("NAPCAT_ACCESS_TOKEN", "")

    # 日志配置
    LOG_LEVEL: Final[str] = os.getenv("LOG_LEVEL", "INFO")
    LOG_FORMAT: Final[str] = (
        "%(asctime)s - %(name)s - %(levelname)s - %(message)s"
    )
    LOG_DIR: Final[str] = os.getenv("LOG_DIR", "log")

    # 机器人配置
    BOT_DEBUG: Final[bool] = os.getenv("BOT_DEBUG", "false").lower() == "true"

    @classmethod
    def reload_env(cls) -> None:
        """重新读取当前进程环境变量。"""
        cls.NAPCAT_WS_URL = os.getenv("NAPCAT_WS_URL", cls.NAPCAT_WS_URL)
        cls.NAPCAT_ACCESS_TOKEN = os.getenv("NAPCAT_ACCESS_TOKEN", cls.NAPCAT_ACCESS_TOKEN)
        cls.LOG_LEVEL = os.getenv("LOG_LEVEL", cls.LOG_LEVEL)
        cls.LOG_DIR = os.getenv("LOG_DIR", cls.LOG_DIR)
        cls.BOT_DEBUG = os.getenv("BOT_DEBUG", str(cls.BOT_DEBUG)).lower() == "true"

    @classmethod
    def get(cls, key: str, default: str = "") -> str:
        """获取配置值

        Args:
            key: 配置键名
            default: 默认值

        Returns:
            配置值
        """
        return os.getenv(key, default)

    @classmethod
    def get_bool(cls, key: str, default: bool = False) -> bool:
        """获取布尔配置值

        Args:
            key: 配置键名
            default: 默认值

        Returns:
            布尔配置值
        """
        raw: str = os.getenv(key, str(default)).lower()
        return raw in ("true", "1", "yes", "y")


# ==================== 日志系统 ====================

_logging_setup_done: bool = False


def setup_logging(
    log_level: str | None = None,
    log_dir: str | None = None,
) -> None:
    """设置日志系统（按日期分隔文件，幂等调用）

    Args:
        log_level: 日志级别，默认从 Config 读取
        log_dir: 日志目录，默认从 Config 读取
    """
    global _logging_setup_done
    if _logging_setup_done:
        return
    _logging_setup_done = True

    level: str = log_level if log_level is not None else Config.LOG_LEVEL
    directory: str = log_dir if log_dir is not None else Config.LOG_DIR

    # 创建日志目录
    log_path: Path = Path(directory)
    log_path.mkdir(parents=True, exist_ok=True)

    today: str = datetime.now().strftime("%Y-%m-%d")
    log_file: Path = log_path / f"{today}.log"

    # 根日志器
    root: logging.Logger = logging.getLogger()
    root.setLevel(getattr(logging, level.upper(), logging.INFO))
    root.handlers.clear()

    # 文件处理器
    fh: logging.FileHandler = logging.FileHandler(log_file, encoding="utf-8")
    fh.setLevel(getattr(logging, level.upper(), logging.INFO))
    fh.setFormatter(logging.Formatter(Config.LOG_FORMAT))
    root.addHandler(fh)

    # 控制台处理器
    ch: logging.StreamHandler = logging.StreamHandler()
    ch.setLevel(getattr(logging, level.upper(), logging.INFO))
    ch.setFormatter(logging.Formatter(Config.LOG_FORMAT))
    root.addHandler(ch)

    # 抑制第三方库日志
    logging.getLogger("websockets").setLevel(logging.WARNING)
    logging.getLogger("asyncio").setLevel(logging.WARNING)


def get_logger(name: str) -> logging.Logger:
    """获取日志器

    Args:
        name: 日志器名称

    Returns:
        logging.Logger 实例
    """
    return logging.getLogger(name)
