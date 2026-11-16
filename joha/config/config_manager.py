"""
配置管理器 - 统一管理所有配置
使用配置文件统一管理
"""
import json
import os
import re
import threading
from pathlib import Path
from typing import Any

from joha.config.logger import tprint
from joha.utils.fileio import atomic_write_json

# 环境变量引用：${VAR} 或 ${VAR:-默认值}
_ENV_REF = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)(?::-([^}]*))?\}")


def expand_env_refs(value: Any) -> Any:
    """递归展开配置中的 ${ENV_VAR} / ${ENV_VAR:-默认值} 引用。

    - 变量已设置：替换为实际值
    - 变量未设置且有默认值：使用默认值
    - 变量未设置且无默认值：替换为空字符串（上层按“未配置”处理）
    """
    if isinstance(value, str):
        if "${" not in value:
            return value

        def _repl(match: re.Match) -> str:
            name, default = match.group(1), match.group(2)
            if name in os.environ:
                return os.environ[name]
            return default if default is not None else ""

        return _ENV_REF.sub(_repl, value)
    if isinstance(value, dict):
        return {k: expand_env_refs(v) for k, v in value.items()}
    if isinstance(value, list):
        return [expand_env_refs(v) for v in value]
    return value


class ConfigManager:
    """配置管理器（线程安全）"""

    def __init__(self, config_path: str = None):
        self.config_path = Path(config_path) if config_path else Path(__file__).parent / "config.json"
        self._config: dict[str, Any] = {}
        self._config_lock = threading.RLock()
        self._last_mtime: float = 0  # 文件最后修改时间缓存
        self._tool_config: dict[str, Any] = {}
        self._tool_config_lock = threading.RLock()
        self._tool_config_path = self.config_path.parent / "tool_config.json"
        self._tool_config_mtime: float = 0
        self.load()
        self.load_tool_config()

    def load_tool_config(self) -> None:
        """加载独立工具配置文件。"""
        with self._tool_config_lock:
            if not self._tool_config_path.exists():
                self._tool_config = {}
                return
            try:
                mtime = self._tool_config_path.stat().st_mtime
                if mtime <= self._tool_config_mtime and self._tool_config:
                    return
                with open(self._tool_config_path, encoding="utf-8") as f:
                    self._tool_config = json.load(f)
                self._tool_config_mtime = mtime
            except json.JSONDecodeError as e:
                tprint("warning", f"工具配置文件格式错误: {e}")
                self._tool_config = {}

    def get_tool_config(self, key: str = None, default: Any = None) -> Any:
        """读取独立工具配置，支持点号路径（读取时展开 ${ENV_VAR} 引用）。"""
        self.load_tool_config()
        with self._tool_config_lock:
            if not key:
                return expand_env_refs(dict(self._tool_config))
            value = self._tool_config
            for part in key.split("."):
                if not isinstance(value, dict) or part not in value:
                    return default
                value = value[part]
            return expand_env_refs(value)

    # ==================== 基础操作 ====================

    def load(self) -> None:
        """加载配置文件（带 mtime 缓存：文件未变更时跳过读取）"""
        with self._config_lock:
            if not self.config_path.exists():
                self._config = {}
                return
            try:
                current_mtime = self.config_path.stat().st_mtime
                if current_mtime <= self._last_mtime and self._config:
                    return  # 文件未变更，使用缓存
                with open(self.config_path, encoding='utf-8') as f:
                    self._config = json.load(f)
                self._last_mtime = current_mtime
            except json.JSONDecodeError as e:
                tprint("warning", f"警告: 配置文件格式错误: {e}")
                self._config = {}

    def _get_nested_value(self, path: str) -> Any:
        """获取嵌套配置值（读取时展开 ${ENV_VAR} 引用）"""
        keys = path.split('.')
        value = self._config
        for key in keys:
            if isinstance(value, dict):
                value = value.get(key)
            else:
                return None
        return expand_env_refs(value)

    def _set_nested_value(self, path: str, value: Any) -> None:
        """设置嵌套配置值"""
        keys = path.split('.')
        config = self._config
        for key in keys[:-1]:
            if key not in config:
                config[key] = {}
            config = config[key]
        config[keys[-1]] = value

    def get(self, key: str, default: Any = None) -> Any:
        """获取配置值（支持点号路径）"""
        with self._config_lock:
            result = self._get_nested_value(key)
            return result if result is not None else default

    def set(self, key: str, value: Any) -> None:
        """设置配置值（支持点号路径）"""
        with self._config_lock:
            self._set_nested_value(key, value)

    def save(self) -> None:
        """保存配置文件"""
        with self._config_lock:
            atomic_write_json(self.config_path, self._config)

    def get_nested(self, *keys, default=None):
        """获取多层嵌套配置（变参版本）"""
        with self._config_lock:
            value = self._config
            for key in keys:
                if isinstance(value, dict) and key in value:
                    value = value[key]
                else:
                    return default
            return value

    def set_nested(self, *keys, value):
        """设置多层嵌套配置并保存（变参版本）"""
        with self._config_lock:
            full_path = '.'.join(keys)
            self._set_nested_value(full_path, value)
            self.save()

    # ==================== LLM配置属性 ====================

    def get_llm_api_key(self, role: str = "chat") -> str:
        """获取指定角色的当前激活 provider 的 API Key"""
        provider = self.get_active_provider(role)
        if provider:
            return provider.get('api_key', '')
        return ''

    def get_llm_base_url(self, role: str = "chat") -> str:
        """获取指定角色的当前激活 provider 的 Base URL"""
        provider = self.get_active_provider(role)
        if provider:
            return provider.get('base_url', '')
        return ''

    def get_llm_model(self, role: str = "chat") -> str:
        """获取指定角色的当前激活 provider 的 Model"""
        provider = self.get_active_provider(role)
        if provider:
            return provider.get('model', '')
        return ''

    @property
    def llm_api_key(self) -> str:
        """兼容旧调用：默认角色 chat"""
        return self.get_llm_api_key(role="chat")

    @property
    def llm_base_url(self) -> str:
        return self.get_llm_base_url(role="chat")

    @property
    def llm_model(self) -> str:
        return self.get_llm_model(role="chat")

    @property
    def admins(self) -> list:
        return self.get('admin.admins', [])


    @property
    def vl_llm_api_key(self) -> str:
        """获取vl-llm视觉模型的API Key"""
        return self.get_llm_api_key(role="vl") or self.get('vl-llm.api_key', '')

    @property
    def vl_llm_base_url(self) -> str:
        """获取vl-llm视觉模型的Base URL"""
        return self.get_llm_base_url(role="vl") or self.get('vl-llm.base_url', '')

    @property
    def vl_llm_model(self) -> str:
        """获取vl-llm视觉模型的名称"""
        return self.get_llm_model(role="vl") or self.get('vl-llm.model', '')



    # ==================== 多 Provider 管理 ====================

    def _get_llm_config_section(self, role: str) -> dict:
        if role == "vl":
            return self.get('vl-llm', {})
        return self.get('chat-llm', {})

    def get_llm_providers(self, role: str = "chat") -> list[dict]:
        """获取指定角色的 LLM Provider 配置列表"""
        section = self._get_llm_config_section(role)
        return section.get('providers', [])

    def get_active_provider_name(self, role: str = "chat") -> str:
        """获取指定角色的当前激活 Provider 名称"""
        section = self._get_llm_config_section(role)
        return section.get('active_provider', '')

    def get_active_provider(self, role: str = "chat") -> dict | None:
        """获取指定角色的当前激活 Provider 配置，未设置或失效时回退到默认 provider。"""
        name = self.get_active_provider_name(role)
        providers = [p for p in self.get_llm_providers(role) if not p.get('disabled', False)]
        if name:
            for p in providers:
                if p.get('name') == name:
                    return p
        for p in providers:
            if p.get('default', False):
                return p
        return providers[0] if providers else None

    def switch_provider(self, name: str, role: str = "chat") -> bool:
        """切换指定角色的 LLM Provider

        Args:
            name: Provider 名称
            role: 角色类型 (chat, vl)

        Returns:
            是否切换成功
        """
        with self._config_lock:
            providers = self.get_llm_providers(role)
            target = None
            for p in providers:
                if p.get('name') == name and not p.get('disabled', False):
                    target = p
                    break
            if not target:
                return False

            # 更新 active_provider
            if role == "vl":
                self._set_nested_value('vl-llm.active_provider', name)
            else:  # chat
                self._set_nested_value('chat-llm.active_provider', name)
            self.save()
            return True

    def format_providers_list(self) -> str:
        """格式化输出所有 Provider 列表"""
        active = self.get_active_provider_name()
        providers = self.get_llm_providers()
        if not providers:
            return "暂无配置的 Provider"

        lines = []
        for p in providers:
            marker = "✅ " if p.get('name') == active else "   "
            label = p.get('label', p['name'])
            model = p.get('model', '')
            lines.append(f"{marker}{p['name']} - {label} ({model})")
        return "\n".join(lines)

    def get_available_models(self, role: str = "chat") -> list[dict]:
        """获取指定角色的可用模型列表

        Args:
            role: 角色类型 (chat / vl)

        Returns:
            模型列表，每个元素包含 name, label, model 等信息
        """
        providers = self.get_llm_providers(role)
        models = []
        for p in providers:
            if p.get('disabled', False):
                continue
            models.append({
                'name': p.get('name'),
                'label': p.get('label', p.get('name')),
                'model': p.get('model'),
                'base_url': p.get('base_url'),
                'default': p.get('default', False)
            })
        return models

    def get_model_names(self, role: str = "chat") -> list[str]:
        """获取指定角色的模型名称列表"""
        models = self.get_available_models(role)
        return [m['name'] for m in models]


    # ==================== Provider 相关方法 ====================

    def get_providers(self) -> list[dict]:
        """获取所有 providers（从 chat-llm.providers 读取）"""
        with self._config_lock:
            return self.get('chat-llm.providers', [])

    def get_provider_by_role(self, role: str, default: bool = None) -> dict | None:
        """根据角色获取 provider"""
        with self._config_lock:
            providers = self.get_providers()
            for provider in providers:
                if provider.get("role") == role:
                    if default is None or provider.get("default") == default:
                        return provider
            return None


# 全局配置实例
# 确保 .env 在实例化前已加载（paths 模块导入时触发 load_env_file）
import joha.config.paths  # noqa: E402, F401

config = ConfigManager()
