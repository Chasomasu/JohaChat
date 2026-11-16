"""切号重启：切换 OneBot 实例后重启进程，加载该账号的隔离数据。

业务数据目录（config/state/users/memory/conversations/legacy）在进程启动时
按 connection.yaml 的 active_instance 绑定，进程内无法安全重载所有单例状态，
因此切换实例成功后通过重启进程来切换到新账号的数据作用域。

重启前会同步落盘能同步保存的状态（风格、画像），尽量不丢旧账号最后的数据。
"""
from __future__ import annotations

import os
import subprocess
import sys
import threading
import time

from joha.config.paths import PROJECT_ROOT


def _flush_state() -> None:
    """重启前同步落盘关键内存状态（尽力而为，单项失败不影响重启）。"""
    try:
        from joha.managers.style_learner import style_learner

        style_learner.save_all()
    except Exception as exc:  # noqa: BLE001
        print(f"[重启] 保存风格数据失败: {exc}")

    try:
        from joha.managers.user_profile import user_profile_manager

        user_profile_manager.save_all()
    except Exception as exc:  # noqa: BLE001
        print(f"[重启] 保存用户画像失败: {exc}")

    try:
        from joha.messaging.message_queue import message_queue_manager

        message_queue_manager.shutdown()
    except Exception as exc:  # noqa: BLE001
        print(f"[重启] 关闭消息队列失败: {exc}")


def _restart_command() -> list[str]:
    """构造重启命令：打包运行时重启 exe，源码运行沿用原 argv。"""
    if getattr(sys, "frozen", False):
        return [sys.executable]
    return [sys.executable, *sys.argv]


def schedule_restart(delay_seconds: float = 2.0) -> None:
    """后台延迟重启当前进程。

    延迟用于让切换提示消息发完；到点后拉起新进程并退出当前进程，
    新进程会按最新的 active_instance 解析数据目录。
    """

    def _do_restart() -> None:
        time.sleep(delay_seconds)
        _flush_state()
        try:
            subprocess.Popen(
                _restart_command(),
                cwd=PROJECT_ROOT,
                close_fds=True,
                creationflags=getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0),
            )
        except Exception as exc:  # noqa: BLE001
            print(f"[重启] 拉起新进程失败，请手动重启 Joha: {exc}")
        os._exit(0)

    threading.Thread(target=_do_restart, name="joha-restart", daemon=True).start()
