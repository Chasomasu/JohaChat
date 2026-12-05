"""
OneBotAdapter 类
通用 OneBot 11 协议适配器，支持 NapCat / SnowLuma 等后端自选，
提供消息路由和连接管理
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import sys
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any, TypeAlias
from urllib.parse import urlparse

import websockets

from joha import __version__ as JOHA_VERSION
from joha.adapter.adapter_config import setup_logging
from joha.adapter.backends import get_backend
from joha.adapter.protocol.events import (
    GroupMessageEvent,
    NoticeEvent,
    PrivateMessageEvent,
    RequestEvent,
)
from joha.adapter.transport import BotAPI, OneBotClient
from joha.config.paths import LOG_DIR, PROJECT_ROOT
from joha.utils.terminal import terminal

_ADAPTER_LOG_DIR = LOG_DIR

# 设置日志系统（写入 joha/data/johalog/，与 Joha 自身日志统一）
setup_logging(log_dir=_ADAPTER_LOG_DIR)

logger: logging.Logger = logging.getLogger(__name__)

# 活跃适配器引用：供命令层执行「切换实例」等运行时操作（依赖倒置）
_ACTIVE_ADAPTER: OneBotAdapter | None = None


def register_adapter(adapter: "OneBotAdapter") -> None:
    """由 OneBotAdapter 构造时调用，注册当前活跃适配器。"""
    global _ACTIVE_ADAPTER
    _ACTIVE_ADAPTER = adapter


def get_active_adapter() -> "OneBotAdapter | None":
    """获取当前活跃适配器（未创建时返回 None）。"""
    return _ACTIVE_ADAPTER


def ensure_backend_ready() -> None:
    """检查所选 OneBot 后端是否已就绪。

    支持自动启动的后端（如 NapCat）可在 `auto_start=true` 时尝试拉起；
    不支持自动启动的后端（如 SnowLuma）仅做连接检测，未运行则报错退出。
    """
    from joha.adapter.adapter_config import config_manager

    backend = get_backend(config_manager.get_backend_name())
    ws_uri = config_manager.get_ws_uri()
    ws_token = config_manager.get_ws_token()
    if not ws_uri:
        raise RuntimeError(f"connection.yaml 缺少 {backend.config_section}.ws_uri")

    parsed = urlparse(ws_uri)
    host = parsed.hostname or "localhost"
    port = parsed.port or 3002

    terminal.info(f"检查 {backend.display_name} WebSocket ({host}:{port})...")

    async def _check_ws() -> bool:
        headers = {}
        if ws_token:
            headers["Authorization"] = f"Bearer {ws_token}"
            headers["access_token"] = ws_token
        try:
            async with websockets.connect(
                ws_uri,
                additional_headers=headers if headers else {},
                open_timeout=3,
                ping_interval=None,
                close_timeout=1,
                proxy=None,  # 本机后端，禁用系统代理自动探测
            ):
                return True
        except Exception as exc:
            logger.debug(f"{backend.display_name} WebSocket 检测失败: {exc}")
            return False

    def _check_ws_sync() -> bool:
        return asyncio.run(_check_ws())

    # 首次检查
    if _check_ws_sync():
        terminal.success(f"{backend.display_name} WebSocket 已就绪，将直接连接")
        return

    # 不支持自动启动的后端：仅连接，未运行则直接报错退出
    if not backend.auto_start_capable:
        terminal.error(
            f"未检测到 {backend.display_name} 服务 ({host}:{port})，"
            f"请先手动启动 {backend.display_name}"
        )
        raise SystemExit(1)

    # 非 Windows 平台不做诱导启动：后端由外部（systemd/容器/手动）管理，这里只连接
    if not sys.platform.startswith("win"):
        terminal.error(
            f"未检测到 {backend.display_name} 服务 ({host}:{port})，"
            f"请先手动启动 {backend.display_name} 后再运行 Joha"
        )
        raise SystemExit(1)

    # 未检测到，尝试自动启动
    if not config_manager.get(f"{backend.config_section}.auto_start", False):
        terminal.error(f"未检测到 {backend.display_name} 服务 ({host}:{port})，请先手动启动 {backend.display_name}")
        raise SystemExit(1)

    import subprocess
    import time

    _project_root = Path(PROJECT_ROOT)
    backend_dir_name = config_manager.get(
        f"{backend.config_section}.napcat_dir", backend.config_section
    )
    backend_path = _project_root / str(backend_dir_name)

    if not backend_path.exists():
        terminal.error(f"{backend.display_name} 目录不存在: {backend_path}")
        raise SystemExit(1)

    # 查找可执行入口（按优先级）
    launchers = [
        "launcher-user.bat",
        "launcher-win10-user.bat",
        "napcat.bat",
        "NapCat.bat",
        "launcher.bat",
        "launcher-win10.bat",
        "NapCat.exe",
    ]
    launcher = None
    for name in launchers:
        candidate = backend_path / name
        if candidate.exists():
            launcher = str(candidate)
            break

    if not launcher:
        terminal.error(f"在 {backend_path} 中未找到 {backend.display_name} 启动程序（{', '.join(launchers)}）")
        raise SystemExit(1)

    log_dir = _project_root / "storage" / "johalog"
    log_dir.mkdir(parents=True, exist_ok=True)
    log_file = log_dir / "napcat_start.log"

    terminal.info(f"正在启动 {backend.display_name}: {launcher}")
    terminal.info(f"{backend.display_name} 启动日志: {log_file}")
    try:
        with open(log_file, "a", encoding="utf-8") as log_handle:
            log_handle.write(f"\n--- 启动 {backend.display_name}: {time.strftime('%Y-%m-%d %H:%M:%S')} | {launcher} ---\n")
            log_handle.flush()
            subprocess.Popen(
                [launcher],
                cwd=str(backend_path),
                shell=True,
                stdout=log_handle,
                stderr=subprocess.STDOUT,
            )
    except Exception as e:
        terminal.error(f"启动 {backend.display_name} 失败: {e}")
        raise SystemExit(1) from e

    # 等待就绪（最多 30 秒）
    terminal.info(f"等待 {backend.display_name} 就绪...")
    for i in range(30):
        time.sleep(1)
        if _check_ws_sync():
            terminal.success(f"{backend.display_name} WebSocket 已启动并就绪 ({host}:{port})")
            return
        if i % 5 == 4:
            terminal.info(f"等待中... ({i+1}s)")

    terminal.error(f"{backend.display_name} 启动超时，请检查 {backend_path} 中的配置")
    raise SystemExit(1)

# ---- 类型别名 ----
GroupMsgHandler: TypeAlias = Callable[[GroupMessageEvent], Awaitable[None]]
PrivateMsgHandler: TypeAlias = Callable[[PrivateMessageEvent], Awaitable[None]]
NoticeHandler: TypeAlias = Callable[[NoticeEvent], Awaitable[None]]
RequestHandler: TypeAlias = Callable[[RequestEvent], Awaitable[None]]


class OneBotAdapter:
    """OneBot 协议适配器 —— 装饰器模式事件注册 + 连接生命周期管理"""

    def __init__(
        self,
        ws_url: str | None = None,
        access_token: str | None = None,
    ) -> None:
        self.client: OneBotClient = OneBotClient(ws_url=ws_url, access_token=access_token)
        self.api: BotAPI = BotAPI(self.client)

        self._group_message_handlers: list[GroupMsgHandler] = []
        self._private_message_handlers: list[PrivateMsgHandler] = []
        self._notice_handlers: list[NoticeHandler] = []
        self._request_handlers: list[RequestHandler] = []
        self._event_tasks: set[asyncio.Task] = set()
        self._event_semaphore = asyncio.Semaphore(100)

        # 设置消息回调
        self.client.set_message_callback(self._handle_message)

        # 注册为全局活跃适配器（供 /切换实例 等命令使用）
        register_adapter(self)

    # ======================== 多实例切换 ========================

    async def switch_instance(self, name: str) -> tuple[bool, str]:
        """切换到指定后端实例（多实例模式），返回 (是否成功, 说明)。

        同一时刻只保持一个连接：先断开当前实例，再连接目标实例；
        目标连接失败时自动回滚到原实例。
        """
        from joha.adapter.adapter_config import config_manager
        from joha.runtime.runtime_context import runtime_context

        instances = config_manager.get_instances()
        if not instances:
            return False, "当前后端未配置多实例（connection.yaml 中无 instances）"
        if str(name) not in instances:
            return False, f"未知实例 {name!r}，可用: {', '.join(instances)}"

        old_name = config_manager.get_active_instance_name()
        old_uri = self.client._conn.ws_url
        old_token = self.client._conn.access_token

        new_uri = instances[str(name)].get("ws_uri") or ""
        new_token = instances[str(name)].get("ws_token", "") or ""
        if not new_uri:
            return False, f"实例 {name!r} 缺少 ws_uri"

        if not config_manager.set_active_instance(str(name)):
            return False, f"切换实例失败: {name}"

        terminal.info(f"切换实例: {old_name or '(未命名)'} -> {name} ({new_uri})")
        ok = await self.client.switch_endpoint(new_uri, new_token)
        if not ok:
            terminal.error(f"实例 {name} 连接失败，回滚到 {old_name or '原连接'}")
            if old_name:
                config_manager.set_active_instance(old_name)
            await self.client.switch_endpoint(old_uri, old_token or "")
            return False, f"连接实例 {name} 失败，已回滚到 {old_name or '原连接'}"

        bt_uin = config_manager.get_instance_bt_uin()
        if bt_uin:
            try:
                runtime_context.bot_uin = int(bt_uin)
            except ValueError:
                logger.warning(f"实例 {name} 的 bt_uin 非法: {bt_uin!r}")

        # 人设按实例(账号)分组：记住旧实例当前人设，恢复/切换到新实例人设
        try:
            from joha.managers.persona_manager import persona_manager
            if old_name:
                persona_manager.set_instance_persona(
                    old_name, persona_manager.get_active_persona_name(),
                )
            # 先切到新实例，使群绑定等按新实例解析
            persona_manager.set_active_instance(str(name))
            target_persona = (
                persona_manager.get_instance_persona(str(name))
                or instances[str(name)].get("persona")
                or ""
            )
            if target_persona and target_persona != persona_manager.get_active_persona_name():
                persona_manager.switch_persona(target_persona)
        except Exception as exc:  # noqa: BLE001 - 人设切换失败不影响连接切换
            logger.warning(f"切换实例人设失败: {exc}")

        # 数据按账号隔离：业务数据目录在启动时按 active_instance 绑定，进程内无法安全
        # 重载全部单例状态，因此切换成功后重启进程以加载新账号的独立数据。
        from joha.runtime.restart import schedule_restart

        terminal.success(f"已切换到实例: {name}，正在重启以加载该账号的独立数据…")
        schedule_restart(delay_seconds=2.0)
        return True, f"已切换到实例: {name}"

    def _spawn_event_task(self, awaitable, label: str) -> None:
        async def _guarded():
            async with self._event_semaphore:
                try:
                    await awaitable
                except asyncio.CancelledError:
                    raise
                except Exception as exc:
                    logger.error(f"{label}时出错: {exc}", exc_info=True)

        task = asyncio.create_task(_guarded())
        self._event_tasks.add(task)
        task.add_done_callback(self._event_tasks.discard)

    async def _drain_event_tasks(self) -> None:
        pending = list(self._event_tasks)
        if pending:
            await asyncio.gather(*pending, return_exceptions=True)

    async def _handle_message(self, data: dict[str, Any]) -> None:
        """处理消息 —— 事件路由"""
        post_type = data.get("post_type")
        message_type = data.get("message_type")

        # 群消息
        if message_type == "group" or post_type == "message" and data.get("message_type") == "group":
            try:
                event = GroupMessageEvent.from_dict(data)
                self._spawn_event_task(self._print_group_message(event), "打印群消息")
                for handler in self._group_message_handlers:
                    self._spawn_event_task(handler(event), "处理群消息事件")
            except Exception as e:
                logger.error(f"处理群消息时出错: {e}", exc_info=True)

        # 私聊消息
        elif message_type == "private" or post_type == "message" and data.get("message_type") == "private":
            try:
                event = PrivateMessageEvent.from_dict(data)
                self._spawn_event_task(self._print_private_message(event), "打印私聊消息")
                for handler in self._private_message_handlers:
                    self._spawn_event_task(handler(event), "处理私聊消息事件")
            except Exception as e:
                logger.error(f"处理私聊消息时出错: {e}", exc_info=True)

        # 通知事件
        elif post_type == "notice":
            try:
                event = NoticeEvent.from_dict(data)
                for handler in self._notice_handlers:
                    self._spawn_event_task(handler(event), "处理通知事件")
            except Exception as e:
                logger.error(f"处理通知时出错: {e}", exc_info=True)

        # 请求事件
        elif post_type == "request":
            try:
                event = RequestEvent.from_dict(data)
                for handler in self._request_handlers:
                    self._spawn_event_task(handler(event), "处理请求事件")
            except Exception as e:
                logger.error(f"处理请求时出错: {e}", exc_info=True)

    async def _print_group_message(self, event: GroupMessageEvent) -> None:
        """异步打印群消息"""
        terminal.group_message(
            group_id=str(event.group_id),
            user_name=event.user_name,
            user_id=str(event.user_id),
            message=event.message.plain_text
        )

    async def _print_private_message(self, event: PrivateMessageEvent) -> None:
        """异步打印私聊消息"""
        terminal.private_message(
            user_name=event.user_name,
            user_id=str(event.user_id),
            message=event.message.plain_text
        )

    # ======================== 装饰器式事件注册 ========================

    def on_group_message(self) -> Callable[[GroupMsgHandler], GroupMsgHandler]:
        """装饰器：注册群消息事件处理器"""
        def decorator(func: GroupMsgHandler) -> GroupMsgHandler:
            if func not in self._group_message_handlers:
                self._group_message_handlers.append(func)
            return func
        return decorator

    def on_private_message(self) -> Callable[[PrivateMsgHandler], PrivateMsgHandler]:
        """装饰器：注册私聊消息事件处理器"""
        def decorator(func: PrivateMsgHandler) -> PrivateMsgHandler:
            if func not in self._private_message_handlers:
                self._private_message_handlers.append(func)
            return func
        return decorator

    def on_notice(self) -> Callable[[NoticeHandler], NoticeHandler]:
        """装饰器：注册通知事件处理器"""
        def decorator(func: NoticeHandler) -> NoticeHandler:
            if func not in self._notice_handlers:
                self._notice_handlers.append(func)
            return func
        return decorator

    def on_request(self) -> Callable[[RequestHandler], RequestHandler]:
        """装饰器：注册请求事件处理器"""
        def decorator(func: RequestHandler) -> RequestHandler:
            if func not in self._request_handlers:
                self._request_handlers.append(func)
            return func
        return decorator

    # ======================== 生命周期 ========================

    async def run_frontend(
        self, debug: bool = False
    ) -> None:
        """运行适配器前端（事件循环入口）

        Args:
            debug: 是否开启调试模式
        """
        try:
            terminal.startup("Joha Bot", JOHA_VERSION)
            terminal.connecting(self.client._conn.ws_url)

            await self.client.connect()

            if debug:
                logger.setLevel(logging.DEBUG)
                terminal.debug("调试模式已开启")

            terminal.separator()
            terminal.info(f"注册的群消息处理器: {len(self._group_message_handlers)} 个")
            terminal.info(f"注册的私聊消息处理器: {len(self._private_message_handlers)} 个")
            terminal.info(f"注册的通知处理器: {len(self._notice_handlers)} 个")
            terminal.info(f"注册的请求处理器: {len(self._request_handlers)} 个")
            terminal.separator()
            terminal.startup_complete()

            # 主协程保持存活，直到连接断开。
            # 故意保留 ``while connected: await sleep(1)`` 模式：
            # 1s 周期轮询连接状态足够及时关闭，且不会受任何外部状态不一致影响。
            while self.client.connected:
                await asyncio.sleep(1)

        except KeyboardInterrupt:
            terminal.warning("收到中断信号，正在关闭...")
        except Exception as e:
            terminal.error(f"发生错误: {e}")
            logger.error(f"发生错误: {e}", exc_info=True)
        finally:
            try:
                await self._drain_event_tasks()
                from joha.engine.service import message_engine
                await message_engine.drain_learning_tasks()
                if message_engine.ctx:
                    await message_engine.ctx.cooldown_manager.flush()
            except Exception as e:
                logger.warning(f"等待后台任务与资源清理失败: {e}")
            await self.client.disconnect()
            terminal.shutdown()

    @classmethod
    def run(cls) -> None:
        """一键启动：从 connection.yaml 读取当前后端配置并运行"""
        from joha.adapter.adapter_config import config_manager

        ws_url = config_manager.get_ws_uri()
        access_token = config_manager.get_ws_token()
        if not ws_url:
            raise RuntimeError("connection.yaml 缺少 WebSocket 地址")

        # 人设按账号分组：启动时告知当前实例并恢复该实例人设
        try:
            from joha.managers.persona_manager import persona_manager
            instance_name = config_manager.get_active_instance_name()
            persona_manager.set_active_instance(instance_name)
            target_persona = (
                persona_manager.get_instance_persona(instance_name)
                or config_manager.get_instance_persona_default()
            )
            if target_persona:
                persona_manager.switch_persona(target_persona)
        except Exception as exc:  # noqa: BLE001
            logger.warning(f"启动时恢复实例人设失败: {exc}")

        adapter = cls(
            ws_url=ws_url,
            access_token=access_token,
        )
        adapter.start(
            debug=config_manager.get("settings.debug", False),
        )

    def __call__(self, debug: bool = False) -> None:
        """直接调用实例启动"""
        self.start(debug=debug)

    def start(self, debug: bool = False) -> None:
        """启动适配器（便捷方法，兼容已有事件循环）"""
        with contextlib.suppress(RuntimeError):
            loop = asyncio.get_running_loop()
            if loop.is_running():
                asyncio.create_task(self.run_frontend(debug=debug))
                return
        asyncio.run(self.run_frontend(debug=debug))
