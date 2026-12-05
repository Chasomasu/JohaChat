"""
热重载模块
监控项目根目录下所有文件变化，自动重新加载修改的模块
"""
import importlib
import importlib.util
import sys
import time
from pathlib import Path

from watchdog.events import FileSystemEventHandler
from watchdog.observers import Observer

from joha.utils.terminal import terminal

HOT_RELOAD_IGNORE_PREFIXES = (
    "data/",
)

HOT_RELOAD_SKIP_PREFIXES = (
    "joha/runtime/hot_reload.py",
    "joha/adapter/",
    "joha/decision/",
    "joha/config/",
    # 以下模块包含全局单例，importlib.reload 无法正确更新已有实例
    "joha/engine/service.py",
    "joha/engine/message_handler.py",   # 模块级单例 message_handler，重载后实例仍用旧代码
    "joha/engine/private_chat.py",      # 模块级单例 private_chat
    "joha/messaging/stages/",           # Pipeline 启动时构建，闭包持有旧 StageFn
    "joha/messaging/message_queue",
    "joha/commands/commands.py",
    "joha/commands/commands_",  # 命令模块：热重载后装饰器不重新执行，跳过
    "joha/commands/command_registry.py",  # 重载会清空已注册命令
    "joha/runtime/runtime_context.py",  # 模块级 _message_engine/_learning_service 注册态，重载会置空
    "joha/runtime/tool_registry.py",    # 重载会清空已注册工具
    "joha/tools/base.py",            # Tool 是稳定契约，重载会造成类身份分裂，冻结
    "joha/tools/executor.py",         # ToolExecutor 实例缓存在 registry 上
    "joha/ai/bot.py",                # AIBot 由 get_ai_bot() 单例缓存
    "joha/ai/generator.py",
    "joha/ai/providers.py",
    "joha/managers/",
)


class ModuleReloader:
    """模块热重载器"""

    def __init__(self, watch_dir: str = None):
        if watch_dir is None:
            watch_dir = str(Path(__file__).parent.parent.parent)
        self.watch_dir = watch_dir
        self.observer = Observer()
        self._loaded_modules = {}
        self._file_to_module = {}

    def _get_module_name(self, file_path: str) -> str:
        """将文件路径转换为模块名"""
        try:
            path = Path(file_path)
            if path.suffix != '.py':
                return None

            rel_path = path.relative_to(self.watch_dir)
            parts = list(rel_path.parts)

            if parts[-1] == '__init__.py':
                parts = parts[:-1]
            else:
                parts[-1] = parts[-1].replace('.py', '')

            return '.'.join(parts)
        except (ValueError, IndexError):
            return None

    def _reload_module(self, module_name: str) -> bool:
        """重新加载指定模块"""
        try:
            if module_name in self._loaded_modules:
                module = self._loaded_modules[module_name]
                importlib.reload(module)
                terminal.info(f"已重载模块: {module_name}", "热重载")
                return True
            else:
                # 尝试导入并记录
                if module_name in sys.modules:
                    module = sys.modules[module_name]
                    importlib.reload(module)
                    self._loaded_modules[module_name] = module
                    terminal.info(f"已重载模块: {module_name}", "热重载")
                    return True
                else:
                    terminal.info(f"模块未加载，跳过: {module_name}", "热重载")
                    return False
        except Exception as e:
            terminal.error(f"重载模块失败 {module_name}: {e}", "热重载")
            return False


class JohaFileHandler(FileSystemEventHandler):
    """Joha文件变化处理器 - 支持 debounce 防抖（线程安全，无需 event loop）"""

    def __init__(self, reloader: ModuleReloader, debounce: float = 1.0):
        self.reloader = reloader
        self.debounce = debounce
        self._pending_changes: set[str] = set()
        self._last_process_time: float = 0.0
        self._lock = __import__('threading').Lock()

    def _get_relative_path(self, file_path: str) -> str:
        """获取相对路径用于显示"""
        try:
            return str(Path(file_path).relative_to(self.reloader.watch_dir)).replace('\\', '/')
        except ValueError:
            return file_path

    def _should_ignore_reload(self, file_path: str) -> bool:
        rel_path = self._get_relative_path(file_path)
        normalized = rel_path.replace("\\", "/")
        # 人设已迁入实例目录（config/ 下），仍需支持编辑后热重载
        if "/config/personas/" in normalized or normalized.endswith("/config/persona_registry.json"):
            return False
        return any(rel_path == prefix or rel_path.startswith(prefix) for prefix in HOT_RELOAD_IGNORE_PREFIXES)

    def _should_skip_reload(self, file_path: str) -> bool:
        rel_path = self._get_relative_path(file_path)
        return any(rel_path == prefix or rel_path.startswith(prefix) for prefix in HOT_RELOAD_SKIP_PREFIXES)

    def _reload_config(self, file_path: str):
        """重新加载配置文件"""
        try:
            file_name = Path(file_path).name

            if file_name == 'config.json':
                from joha.config.config_manager import config
                config.load()
                terminal.info("已重新加载主配置文件", "热重载")
            elif file_name == 'config.yaml':
                terminal.info("全局配置文件已更新，将在下次使用时自动加载", "热重载")
            elif file_name == 'connection.yaml':
                terminal.info("已重新加载连接配置", "热重载")
            elif file_name == 'reply_decision.json':
                terminal.info("回复决策配置将在下次使用时自动加载", "热重载")
            elif file_name == 'admin_config.json':
                # 管理员列表每次判定都实时读文件，无需重写配置（写回会再次触发本监听）
                terminal.info("已重新加载管理员配置", "热重载")
            elif file_name == 'group_modes.json':
                terminal.info("已重新加载群组模式配置", "热重载")
            elif file_name == 'group_states.json':
                terminal.info("群组状态配置将在下次使用时自动加载", "热重载")
            elif file_name == 'cooldown.json':
                terminal.info("冷却配置将在下次使用时自动加载", "热重载")
            elif file_name == 'user_profiles.json':
                terminal.info("用户画像将在下次使用时自动加载", "热重载")
            elif file_name in ('persona_registry.json', 'personas.json'):
                from joha.managers.persona_manager import persona_manager
                persona_manager._load_registry()
                terminal.info("已重新加载人设配置", "热重载")
            elif '/personas/' in file_path.replace('\\', '/'):
                from joha.managers.persona_manager import persona_manager
                persona_manager._cache.clear()
                terminal.info("已重新加载人设文件", "热重载")
            else:
                terminal.info("配置文件已更新，将在下次使用时自动加载", "热重载")
        except Exception as e:
            terminal.error(f"重新加载配置失败: {e}", "热重载")

    def _process_single_change(self, file_path: str):
        """处理单个文件变更"""
        rel_path = self._get_relative_path(file_path)
        module_name = self.reloader._get_module_name(file_path)
        if module_name:
            self.reloader._reload_module(module_name)
            # 工具模块重载后重新注册到 ToolRegistry
            if module_name.startswith("joha.tools.") or module_name.startswith("joha/tools/"):
                try:
                    from joha.runtime.tool_registry import get_tool_registry
                    get_tool_registry().auto_discover()
                    terminal.info("已重新注册工具", "热重载")
                except Exception as e:
                    terminal.error(f"重新注册工具失败: {e}", "热重载")

            terminal.info(f"文件已修改: {rel_path}", "热重载")

    def _flush_pending(self):
        """立即处理所有挂起的变更（由 on_modified 在 debounce 窗口到期时调用）"""
        if not self._pending_changes:
            return
        changes = list(self._pending_changes)
        self._pending_changes.clear()
        for fp in changes:
            try:
                self._process_single_change(fp)
            except Exception as exc:
                terminal.error(f"处理变更失败 {fp}: {exc}", "热重载")

    def on_modified(self, event):
        """文件修改事件 - 带 debounce 防抖（线程安全）"""
        if event.is_directory:
            return

        file_path = event.src_path
        if '__pycache__' in file_path:
            return

        # Python 文件：收集变更，检查 debounce 窗口
        if file_path.endswith('.py'):
            rel_path = self._get_relative_path(file_path)
            if self._should_ignore_reload(file_path):
                return
            if self._should_skip_reload(file_path):
                terminal.warning(f"核心文件已修改，请重启 run.py 生效: {rel_path}", "热重载")
                return

            with self._lock:
                self._pending_changes.add(file_path)
                now = time.time()
                # 距上次处理超过 debounce 窗口 → 立即处理
                if now - self._last_process_time >= self.debounce:
                    self._last_process_time = now
                    self._flush_pending()
            return

        # 配置文件：立即处理
        if file_path.endswith(('.json', '.yaml', '.yml')):
            rel_path = self._get_relative_path(file_path)
            if self._should_ignore_reload(file_path):
                return
            self._reload_config(file_path)
            terminal.info(f"配置已修改: {rel_path}", "热重载")

    def on_created(self, event):
        """文件创建事件"""
        if event.is_directory:
            return

        file_path = event.src_path
        if '__pycache__' in file_path:
            return

        rel_path = self._get_relative_path(file_path)
        if self._should_ignore_reload(file_path):
            return

        if file_path.endswith('.py'):
            terminal.info(f"新文件已创建: {rel_path}", "热重载")
        elif file_path.endswith(('.json', '.yaml', '.yml')):
            terminal.info(f"新配置已创建: {rel_path}", "热重载")

    def on_deleted(self, event):
        """文件删除事件"""
        if event.is_directory:
            return

        file_path = event.src_path
        if '__pycache__' in file_path:
            return

        rel_path = self._get_relative_path(file_path)
        if self._should_ignore_reload(file_path):
            return

        if file_path.endswith('.py'):
            terminal.info(f"文件已删除: {rel_path}", "热重载")
        elif file_path.endswith(('.json', '.yaml', '.yml')):
            terminal.info(f"配置已删除: {rel_path}", "热重载")


class HotReloader:
    """热重载管理器"""

    def __init__(self, watch_dir: str = None):
        if watch_dir is None:
            watch_dir = str(Path(__file__).parent.parent.parent)
        self.watch_dir = str(Path(watch_dir).absolute())
        self.reloader = ModuleReloader(self.watch_dir)
        self.handler = JohaFileHandler(self.reloader)
        self.observer = Observer()
        self._started = False

    def start(self):
        """启动文件监控"""
        if self._started:
            terminal.warning("热重载已在运行", "热重载")
            return

        try:
            # 监控 Python 文件和配置文件
            self.observer.schedule(
                self.handler,
                self.watch_dir,
                recursive=True
            )
            self.observer.start()
            self._started = True

            # 统计监控文件数
            all_py_files = list(Path(self.watch_dir).rglob('*.py'))
            all_json_files = list(Path(self.watch_dir).rglob('*.json'))
            all_yaml_files = list(Path(self.watch_dir).rglob('*.yaml'))
            all_yaml_files.extend(list(Path(self.watch_dir).rglob('*.yml')))
            py_files = [str(p) for p in all_py_files if not self.handler._should_ignore_reload(str(p))]
            json_files = [str(p) for p in all_json_files if not self.handler._should_ignore_reload(str(p))]
            yaml_files = [str(p) for p in all_yaml_files if not self.handler._should_ignore_reload(str(p))]
            total_files = len(py_files) + len(json_files) + len(yaml_files)

            terminal.success("热重载已启动", "热重载")
            terminal.info(f"监控目录: {self.watch_dir}", "热重载")
            terminal.info(
                f"监控文件: {total_files} 个文件\n"
                f"  - Python: {len(py_files)} 个\n"
                f"  - 配置: {len(json_files)} 个 JSON, {len(yaml_files)} 个 YAML\n"
                f"支持类型: .py, .json, .yaml, .yml\n"
                f"文件变化后将自动处理并提示",
                "热重载"
            )
        except Exception as e:
            terminal.error(f"启动热重载失败: {e}", "热重载")

    def stop(self):
        """停止文件监控"""
        if not self._started:
            return

        try:
            self.observer.stop()
            self.observer.join(timeout=5)
            self._started = False
            terminal.success("热重载已停止", "热重载")
        except Exception as e:
            terminal.error(f"停止热重载失败: {e}", "热重载")

    def __enter__(self):
        self.start()
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        self.stop()


# 全局实例
hot_reloader = HotReloader()
