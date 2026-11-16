"""
群组模式配置管理器 - JSON 持久化存储群组模式设置
"""
import json
import os

from joha.config.logger import johalog_logger
from joha.config.paths import GROUP_MODES_FILE
from joha.utils.fileio import atomic_write_json


class GroupModeConfig:
    """群组模式配置管理器"""

    def __init__(self, config_path: str | None = None):
        self.config_path = config_path or GROUP_MODES_FILE
        self._modes: dict[str, str] = {}
        self._mtime: float = 0.0
        self.load()

    def load(self) -> None:
        """从磁盘加载群组模式配置"""
        try:
            if os.path.exists(self.config_path):
                with open(self.config_path, encoding="utf-8") as f:
                    self._modes = json.load(f)
                self._mtime = os.path.getmtime(self.config_path)
            else:
                self._modes = {}
                self._mtime = 0.0
            johalog_logger.info(f"已加载 {len(self._modes)} 个群组模式配置")
        except Exception as e:
            johalog_logger.error(f"加载群组模式配置失败: {e}")
            self._modes = {}

    def _reload_if_changed(self) -> None:
        """文件 mtime 变化时重新读取，支持手改 data/config/group_modes.json 即时生效"""
        try:
            mtime = os.path.getmtime(self.config_path)
        except OSError:
            return
        if mtime != self._mtime:
            self.load()

    def save(self) -> None:
        """保存群组模式配置到磁盘"""
        try:
            atomic_write_json(self.config_path, self._modes)
            self._mtime = os.path.getmtime(self.config_path)
        except Exception as e:
            johalog_logger.error(f"保存群组模式配置失败: {e}")

    def get_mode(self, group_id: str, default: str = "passive") -> str:
        self._reload_if_changed()
        return self._modes.get(group_id, default)

    def set_mode(self, group_id: str, mode: str) -> None:
        if mode not in ["active", "passive", "unrestricted"]:
            raise ValueError(f"无效的模式: {mode}，必须是 'active'、'passive' 或 'unrestricted'")

        self._modes[group_id] = mode
        self.save()  # 立即保存到磁盘
        johalog_logger.info(f"群组 {group_id} 模式已设置为: {mode}")

    def remove_mode(self, group_id: str) -> bool:
        if group_id in self._modes:
            del self._modes[group_id]
            self.save()  # 立即保存到磁盘
            johalog_logger.info(f"已删除群组 {group_id} 的模式设置")
            return True
        return False

    def has_mode(self, group_id: str) -> bool:
        self._reload_if_changed()
        return group_id in self._modes

    def get_all_modes(self) -> dict[str, str]:
        self._reload_if_changed()
        return self._modes.copy()

    def clear_all(self) -> None:
        self._modes.clear()
        self.save()  # 保存到磁盘
        johalog_logger.info("已清空所有群组模式设置")


group_mode_config = GroupModeConfig()
