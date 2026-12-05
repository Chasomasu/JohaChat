"""
启动自检模块
检查 OneBot 后端、LLM、存储目录等关键配置，供启动流程和 /自检 命令复用。
"""
import asyncio
import os
import sys
from pathlib import Path
from urllib.parse import urlparse

import websockets
import yaml

from joha.adapter.backends import DEFAULT_BACKEND, get_backend
from joha.config.config_manager import config
from joha.config.paths import (
    CONFIG_DIR,
    CONNECTION_FILE,
    CONVERSATIONS_DIR,
    DATA_ROOT,
    LOG_DIR,
    OUTPUT_DIR,
    PROJECT_ROOT,
    STATE_DIR,
    SYSTEM_DIR,
    USERS_DIR,
)
from joha.utils.terminal import terminal


def _ok(message: str) -> dict[str, str]:
    return {"level": "ok", "message": message}


def _warn(message: str) -> dict[str, str]:
    return {"level": "warn", "message": message}


def _err(message: str) -> dict[str, str]:
    return {"level": "error", "message": message}


async def _check_ws(ws_uri: str, ws_token: str = "") -> bool:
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
    except Exception:
        return False


def _check_ws_sync(ws_uri: str, ws_token: str = "") -> bool:
    return asyncio.run(_check_ws(ws_uri, ws_token))


async def run_startup_check_async(strict: bool = False) -> list[dict[str, str]]:
    """异步执行启动自检，避免在事件循环中阻塞。"""
    loop = asyncio.get_running_loop()
    return await loop.run_in_executor(None, run_startup_check, strict)


def _find_napcat_launcher(napcat_dir: Path) -> str:
    launchers = [
        "launcher-user.bat",
        "launcher-win10-user.bat",
        "napcat.bat",
        "NapCat.bat",
        "launcher.bat",
        "launcher-win10.bat",
        "NapCat.exe",
    ]
    for name in launchers:
        if (napcat_dir / name).exists():
            return name
    return ""


def run_startup_check(strict: bool = False) -> list[dict[str, str]]:
    """执行启动自检。strict=True 时关键错误会抛出 SystemExit。"""
    results: list[dict[str, str]] = []

    connection_yaml = Path(CONNECTION_FILE)
    if connection_yaml.exists():
        results.append(_ok(f"连接配置存在: {connection_yaml}"))
        try:
            with open(connection_yaml, encoding="utf-8") as f:
                conn_cfg = yaml.safe_load(f) or {}
        except Exception as e:
            conn_cfg = {}
            results.append(_err(f"连接配置读取失败: {e}"))
    else:
        conn_cfg = {}
        results.append(_err(f"连接配置不存在: {connection_yaml}"))

    adapter_name = (conn_cfg.get("adapter") if isinstance(conn_cfg, dict) else None) or DEFAULT_BACKEND
    try:
        backend = get_backend(adapter_name)
    except ValueError as e:
        backend = get_backend(DEFAULT_BACKEND)
        results.append(_err(str(e)))

    section_cfg = conn_cfg.get(backend.config_section) if isinstance(conn_cfg, dict) else None
    if not isinstance(section_cfg, dict):
        section_cfg = {}
        results.append(_err(f"连接配置缺少 {backend.config_section} 配置段"))

    results.append(_ok(f"当前适配器后端: {backend.display_name}"))

    ws_uri = section_cfg.get("ws_uri") or backend.default_ws_uri
    ws_token = section_cfg.get("ws_token")
    if ws_token is None:
        ws_token = ""

    parsed = urlparse(ws_uri or "")
    if parsed.scheme in {"ws", "wss"} and parsed.hostname and parsed.port:
        results.append(_ok(f"{backend.display_name} WS 地址有效: {ws_uri}"))
        if _check_ws_sync(ws_uri, ws_token):
            results.append(_ok(f"{backend.display_name} WebSocket 握手成功: {ws_uri}"))
        else:
            results.append(_warn(f"{backend.display_name} WebSocket 握手失败: {ws_uri}"))
    else:
        results.append(_err(f"{backend.display_name} WS 地址无效: {ws_uri}"))

    if not backend.auto_start_capable:
        results.append(_warn(f"{backend.display_name} 不支持自动启动，需手动启动后端"))
    elif not sys.platform.startswith("win"):
        results.append(_warn(f"{backend.display_name} 在当前平台不做诱导启动，需手动启动后端后连接"))
    else:
        auto_start = bool(section_cfg.get("auto_start", False))
        napcat_dir = Path(PROJECT_ROOT) / str(section_cfg.get("napcat_dir", "napcat"))
        if auto_start:
            results.append(_ok(f"{backend.display_name} auto_start=true"))
            if napcat_dir.exists():
                results.append(_ok(f"{backend.display_name} 目录存在: {napcat_dir}"))
                launcher = _find_napcat_launcher(napcat_dir)
                if launcher:
                    results.append(_ok(f"{backend.display_name} 启动器存在: {launcher}"))
                else:
                    results.append(_err(f"{backend.display_name} 目录中未找到启动器: {napcat_dir}"))
            else:
                results.append(_err(f"{backend.display_name} 目录不存在: {napcat_dir}"))
        else:
            results.append(_warn(f"{backend.display_name} auto_start=false，WS 不可连接时需要手动启动"))

    provider = config.get_active_provider(role="chat")
    if not provider:
        results.append(_err("对话模型 未配置可用 provider"))
    else:
        missing = [k for k in ("api_key", "base_url", "model") if not provider.get(k)]
        if missing:
            results.append(_err(f"对话模型 provider={provider.get('name', 'unknown')} 缺少字段: {', '.join(missing)}"))
        else:
            results.append(_ok(f"对话模型: {provider.get('name')} / {provider.get('model')}"))

    for path in [DATA_ROOT, SYSTEM_DIR, CONFIG_DIR, STATE_DIR, LOG_DIR, OUTPUT_DIR, USERS_DIR, CONVERSATIONS_DIR]:
        try:
            os.makedirs(path, exist_ok=True)
            test_file = Path(path) / ".write_test"
            test_file.write_text("ok", encoding="utf-8")
            test_file.unlink(missing_ok=True)
            results.append(_ok(f"存储目录可写: {path}"))
        except Exception as e:
            results.append(_err(f"存储目录不可写: {path} ({e})"))

    has_error = any(r["level"] == "error" for r in results)
    if strict and has_error:
        for line in format_startup_check(results).splitlines():
            terminal.error(line, "自检")
        raise SystemExit(1)

    return results


def format_startup_check(results: list[dict[str, str]]) -> str:
    icons = {"ok": "✅", "warn": "⚠️", "error": "❌"}
    lines = ["🔎 启动自检结果："]
    for item in results:
        lines.append(f"{icons.get(item['level'], '•')} {item['message']}")
    errors = sum(1 for r in results if r["level"] == "error")
    warnings = sum(1 for r in results if r["level"] == "warn")
    lines.append(f"\n汇总：{errors} 个错误，{warnings} 个警告")
    return "\n".join(lines)
