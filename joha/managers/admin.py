"""
统一的管理员管理系统
"""
import json
import threading
from pathlib import Path

from joha.config.logger import tprint
from joha.config.paths import ADMIN_CONFIG_FILE
from joha.utils.fileio import atomic_write_json


class AdminManager:
    """统一的管理员管理器（单例）"""

    _instance = None
    _lock = threading.Lock()

    def __new__(cls):
        if cls._instance is None:
            with cls._lock:
                if cls._instance is None:
                    cls._instance = super().__new__(cls)
                    cls._instance._initialized = False
        return cls._instance

    def __init__(self):
        if self._initialized:
            return
        self._initialized = True
        # 使用独立的 admin_config.json 文件（根 config/ 目录）
        self.config_path = Path(ADMIN_CONFIG_FILE)
        self._config_lock = threading.RLock()
        self._ensure_config_file()
        self._sync_admins()

    def _ensure_config_file(self):
        """确保配置文件存在"""
        if not self.config_path.exists():
            default_config = {"admins": []}
            atomic_write_json(self.config_path, default_config)
            tprint("info", f"[AdminManager] 已创建默认配置文件: {self.config_path}")

    def _read_admins(self) -> list[str]:
        """从独立配置文件读取管理员列表"""
        try:
            if self.config_path.exists():
                with open(self.config_path, encoding='utf-8') as f:
                    data = json.load(f)
                admins = data.get('admins', [])
                if isinstance(admins, list):
                    return [str(admin) for admin in admins]
        except Exception as e:
            tprint("warning", f"[AdminManager] 实时读取管理员配置失败: {e}")
        return []

    def _sync_admins(self):
        """校验配置文件结构，仅在缺少 admins 字段时补写一次。

        每次启动都无条件重写会导致两个问题：
        1. 热重载监听文件变更，写入会触发它再次调用本方法，形成自激循环；
        2. Windows 上重写与其它句柄竞争时 os.replace 会抛 WinError 5，
           而原文件可能已被 ``_ensure_config_file`` 覆盖为空列表，造成管理员丢失。
        """
        with self._config_lock:
            if not self.config_path.exists():
                self._ensure_config_file()
                return
            try:
                with open(self.config_path, encoding='utf-8') as f:
                    data = json.load(f)
            except Exception as e:
                tprint("warning", f"[AdminManager] 同步管理员配置失败: {e}")
                return
            if isinstance(data, dict) and 'admins' not in data:
                data['admins'] = []
                try:
                    atomic_write_json(self.config_path, data)
                except Exception as e:
                    tprint("warning", f"[AdminManager] 同步管理员配置失败: {e}")

    def is_admin(self, user_id: int) -> bool:
        """检查用户是否为管理员"""
        with self._config_lock:
            admins = set(self._read_admins())
            return str(user_id) in admins

    def get_admins(self) -> list[str]:
        """获取所有管理员列表"""
        with self._config_lock:
            return self._read_admins()

    def add_admin(self, user_id: int) -> bool:
        """添加管理员"""
        with self._config_lock:
            str_id = str(user_id)
            admins = set(self._read_admins())

            if str_id in admins:
                return False

            admins.add(str_id)
            admins_list = list(admins)

            # 写入独立配置文件
            try:
                config_data = {"admins": admins_list}
                atomic_write_json(self.config_path, config_data)
                tprint("info", f"[AdminManager] 已添加管理员: {user_id}")
                return True
            except Exception as e:
                tprint("error", f"[AdminManager] 添加管理员失败: {e}")
                return False

    def remove_admin(self, user_id: int) -> bool:
        """移除管理员"""
        with self._config_lock:
            str_id = str(user_id)
            admins = set(self._read_admins())

            # 读取目标用户列表（如果需要保留这个功能）
            target_users = set()
            try:
                if self.config_path.exists():
                    with open(self.config_path, encoding='utf-8') as f:
                        data = json.load(f)
                    target_users = set(data.get('target_users', []))
            except Exception as e:
                tprint("warning", f"[AdminManager] 读取 target_users 失败，按空列表处理: {e}")

            # 不能删除 target_users 中的用户
            if str_id in target_users:
                tprint("warning", f"[AdminManager] 无法删除 target_user: {user_id}")
                return False

            if str_id not in admins:
                return False

            admins.remove(str_id)
            admins_list = list(admins)

            # 写入独立配置文件
            try:
                config_data = {"admins": admins_list}
                if target_users:
                    config_data["target_users"] = list(target_users)
                atomic_write_json(self.config_path, config_data)
                tprint("info", f"[AdminManager] 已移除管理员: {user_id}")
                return True
            except Exception as e:
                tprint("error", f"[AdminManager] 移除管理员失败: {e}")
                return False

    def get_admin_count(self) -> int:
        """获取管理员数量"""
        return len(self.get_admins())

    def is_target_user(self, user_id: int) -> bool:
        """检查是否为目标用户（不可删除的管理员）"""
        with self._config_lock:
            target_users = set()
            try:
                if self.config_path.exists():
                    with open(self.config_path, encoding='utf-8') as f:
                        data = json.load(f)
                    target_users = set(data.get('target_users', []))
            except Exception as e:
                tprint("warning", f"[AdminManager] 读取 target_users 失败: {e}")
            return str(user_id) in target_users


# 全局管理员管理器实例
admin_manager = AdminManager()


# 兼容旧接口
def is_admin(user_id: int) -> bool:
    """检查是否为管理员（兼容旧接口）"""
    return admin_manager.is_admin(user_id)


def add_admin(user_id: int) -> bool:
    """添加管理员（兼容旧接口）"""
    return admin_manager.add_admin(user_id)


def remove_admin(user_id: int) -> bool:
    """移除管理员（兼容旧接口）"""
    return admin_manager.remove_admin(user_id)


def get_admin_list() -> list[str]:
    """获取管理员列表（兼容旧接口）"""
    return admin_manager.get_admins()
