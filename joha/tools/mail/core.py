"""
Agent Mail 工具核心 —— 封装 agently-cli（@tencent-qqmail/agently-cli）

通过子进程调用 agently-cli 完成邮件操作：
- 只读：me / list / read / search
- 写操作：send / reply / forward / trash / delete（CLI 侧强制两阶段确认）
- 附件：download

CLI 统一输出 JSON envelope：成功 {"ok": true, "data": {...}}，失败含 error.message。
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
from typing import Any

from joha.tools.base import ToolResult

CLI_NAME = "agently-cli"
DEFAULT_TIMEOUT = 25      # 单次 CLI 调用超时（执行器硬上限 30s）
MAX_TIMEOUT = 120
INSTALL_HINT = "npm install -g @tencent-qqmail/agently-cli"

# 退出码语义（详见 agently-mail skill）
_EXIT_MEANING = {
    1: "服务端错误/网络抖动，可重试",
    2: "参数不合规",
    4: "本地网络错误，可重试",
    6: "业务永久拒绝（已退订/黑名单/不存在/已删除等）",
    7: "触发限频，请稍后再试",
    8: "写操作缺少 confirmation-token，需两阶段确认",
}
_EXIT_CODE = {
    1: "REMOTE_ERROR",
    2: "BAD_ARGS",
    3: "AUTH_REQUIRED",
    4: "NETWORK_ERROR",
    6: "REJECTED",
    7: "RATE_LIMITED",
    8: "NEED_CONFIRM",
}

_ACTIONS = (
    "status", "me", "list", "read", "search", "send", "reply",
    "forward", "trash", "delete", "download",
)


def _cli_argv() -> list[str] | None:
    """定位 agently-cli 可执行文件（Windows 下为 .CMD，可直接 exec，无需 shell）。"""
    exe = shutil.which(CLI_NAME)
    if exe:
        return [exe]
    # 兜底：npm 全局安装路径（避免运行时 PATH 不完整导致找不到）
    npm_global = os.path.join(os.environ.get("APPDATA", ""), "npm", f"{CLI_NAME}.CMD")
    if os.path.isfile(npm_global):
        return [npm_global]
    return None


def run_cli(args: list[str], timeout: int = DEFAULT_TIMEOUT) -> ToolResult:
    """执行 agently-cli 子命令并返回统一的 ToolResult。"""
    prefix = _cli_argv()
    if prefix is None:
        return ToolResult(
            False,
            f"未找到 agently-cli，请先安装：{INSTALL_HINT}",
            error_code="CLI_MISSING",
        )

    try:
        timeout = max(5, min(int(timeout), MAX_TIMEOUT))
    except (TypeError, ValueError):
        timeout = DEFAULT_TIMEOUT

    try:
        proc = subprocess.run(
            [*prefix, *args],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            shell=False,
        )
    except subprocess.TimeoutExpired:
        return ToolResult(False, f"agently-cli 执行超时（{timeout}s）", error_code="TIMEOUT")
    except OSError as exc:
        return ToolResult(False, f"无法启动 agently-cli: {exc}", error_code="CLI_ERROR")

    stdout = (proc.stdout or "").strip()
    stderr = (proc.stderr or "").strip()
    payload = _parse_json(stdout)
    rc = proc.returncode

    if rc != 0:
        meaning = _EXIT_MEANING.get(rc, f"未知退出码 {rc}")
        detail = _extract_error(payload) or stderr or stdout or "(无输出)"
        return ToolResult(
            False,
            f"邮件操作失败（exit={rc}，{meaning}）：{detail}",
            data=payload,
            error_code=_EXIT_CODE.get(rc, "CLI_ERROR"),
        )

    if payload is None:
        return ToolResult(True, stdout or stderr or "(空输出)", data={"raw": stdout})
    return ToolResult(True, _format_payload(payload), data=payload)


def _parse_json(text: str) -> Any:
    if not text:
        return None
    try:
        return json.loads(text)
    except (ValueError, TypeError):
        return None


def _download(args: list[str]) -> ToolResult:
    """下载附件并解析落盘路径；成功时在 content 末尾附 📎FILE: 绝对路径。"""
    result = run_cli(args)
    if not result.ok:
        return result
    path = _resolve_saved_path(result.data)
    if not path:
        return result
    name = os.path.basename(path)
    if os.path.isfile(path):
        result.content = f"{result.content}\n📎FILE:{path}"
        result.artifacts = [*result.artifacts, path]
        return result
    return ToolResult(
        False,
        f"附件已下载但未找到文件：{name}（{path}）",
        data=result.data,
        error_code="FILE_MISSING",
    )


def _resolve_saved_path(payload: Any) -> str | None:
    """从 envelope 中提取附件落盘的绝对路径。"""
    saved: Any = None
    if isinstance(payload, dict):
        data = payload.get("data")
        if isinstance(data, dict):
            saved = data.get("saved_to") or data.get("savedTo") or data.get("path")
        if saved is None:
            saved = payload.get("saved_to") or payload.get("savedTo") or payload.get("path")
    if not isinstance(saved, str) or not saved.strip():
        return None
    saved = saved.strip()
    if os.path.isabs(saved):
        return saved
    return os.path.abspath(saved)


def _extract_error(payload: Any) -> str | None:
    """从 JSON envelope 中取 error.message（CLI 错误文案照原样透出）。"""
    if isinstance(payload, dict):
        err = payload.get("error")
        if isinstance(err, dict):
            msg = err.get("message")
            if msg:
                return str(msg)
        if isinstance(err, str) and err:
            return err
    return None


def _format_payload(payload: Any) -> str:
    try:
        return json.dumps(payload, ensure_ascii=False, indent=2)
    except (TypeError, ValueError):
        return str(payload)


# ── 参数拼装辅助 ──────────────────────────────────────────────────────


def _as_list(value: Any) -> list[str]:
    if value is None:
        return []
    items = value if isinstance(value, (list, tuple)) else [value]
    return [str(v) for v in items if v is not None and str(v).strip() != ""]


def _opt(flag: str, value: Any) -> list[str]:
    if value is None:
        return []
    text = str(value)
    return [flag, text] if text != "" else []


def _repeat(flag: str, values: Any) -> list[str]:
    out: list[str] = []
    for v in _as_list(values):
        out += [flag, v]
    return out


def _body_args(params: dict[str, Any]) -> list[str]:
    body = params.get("body")
    if body is not None and str(body) != "":
        return ["--body", str(body)]
    return _opt("--body-file", params.get("body_file"))


def _confirm_args(params: dict[str, Any], *, allow_confirmed: bool = True) -> list[str]:
    token = params.get("confirmation_token")
    if token:
        return ["--confirmation-token", str(token)]
    if allow_confirmed and params.get("confirmed"):
        return ["--confirmed"]
    return []


def _normalize_action(action: str, params: dict[str, Any]) -> str:
    """归一化 action；兼容斜杠命令的「动作 + 参数」写法。"""
    text = (action or "").strip()
    if not text:
        return ""
    if " " in text:
        parts = text.split()
        head, rest = parts[0].lower(), parts[1:]
        if rest:
            if head in ("read", "trash") and not params.get("id"):
                params["id"] = rest[0]
            elif head == "delete" and not params.get("id") and not params.get("all"):
                params["id"] = rest[0]
            elif head == "search" and not params.get("q"):
                params["q"] = " ".join(rest)
            elif head == "download" and len(rest) >= 2:
                params.setdefault("msg", rest[0])
                params.setdefault("att", rest[1])
        return head
    return text.lower()


# ── 动作分发 ──────────────────────────────────────────────────────────


def run_mail(action: str = "", **kwargs: Any) -> ToolResult:
    """邮件工具统一入口：按 action 分发到对应的 agently-cli 子命令。"""
    params = {k: v for k, v in kwargs.items() if v is not None}
    act = _normalize_action(action, params)

    if act in ("status", "auth", "授权状态"):
        return run_cli(["auth", "status"])

    if act in ("me", "whoami", "我"):
        return run_cli(["+me"])

    if act in ("list", "ls"):
        sub = ["message", "+list"]
        sub += _opt("--dir", params.get("dir"))
        sub += _opt("--limit", params.get("limit"))
        sub += _opt("--cursor", params.get("cursor"))
        sub += _opt("--after", params.get("after"))
        sub += _opt("--before", params.get("before"))
        if params.get("has_attachments"):
            sub.append("--has-attachments")
        if params.get("is_unread"):
            sub.append("--is-unread")
        return run_cli(sub)

    if act == "read":
        mid = params.get("id")
        if not mid:
            return ToolResult(False, "read 需要 id（msg_xxx）", error_code="BAD_ARGS")
        return run_cli(["message", "+read", "--id", str(mid)])

    if act == "search":
        q = params.get("q")
        if not q:
            return ToolResult(False, "search 需要 q（关键词）", error_code="BAD_ARGS")
        sub = ["message", "+search", "--q", str(q)]
        sub += _opt("--search-in", params.get("search_in"))
        sub += _repeat("--from", params.get("from_addr"))
        sub += _repeat("--to", params.get("to"))
        sub += _opt("--dir", params.get("dir"))
        sub += _opt("--after", params.get("after"))
        sub += _opt("--before", params.get("before"))
        sub += _opt("--limit", params.get("limit"))
        sub += _opt("--cursor", params.get("cursor"))
        if params.get("has_attachments"):
            sub.append("--has-attachments")
        if params.get("is_unread"):
            sub.append("--is-unread")
        return run_cli(sub)

    if act == "send":
        to = _as_list(params.get("to"))
        if not to:
            return ToolResult(False, "send 需要 to（收件人）", error_code="BAD_ARGS")
        sub = ["message", "+send"]
        sub += _repeat("--to", to)
        sub += _opt("--subject", params.get("subject"))
        sub += _body_args(params)
        sub += _repeat("--cc", params.get("cc"))
        sub += _repeat("--bcc", params.get("bcc"))
        sub += _repeat("--attachment", params.get("attachment"))
        sub += _confirm_args(params)
        return run_cli(sub)

    if act == "reply":
        mid = params.get("id")
        if not mid:
            return ToolResult(False, "reply 需要 id（msg_xxx）", error_code="BAD_ARGS")
        sub = ["message", "+reply", "--id", str(mid)]
        sub += _body_args(params)
        if params.get("reply_all"):
            sub.append("--reply-all")
        sub += _repeat("--cc", params.get("cc"))
        sub += _repeat("--bcc", params.get("bcc"))
        sub += _repeat("--attachment", params.get("attachment"))
        sub += _confirm_args(params)
        return run_cli(sub)

    if act == "forward":
        mid = params.get("id")
        if not mid:
            return ToolResult(False, "forward 需要 id（msg_xxx）", error_code="BAD_ARGS")
        to = _as_list(params.get("to"))
        if not to:
            return ToolResult(False, "forward 需要 to（收件人）", error_code="BAD_ARGS")
        sub = ["message", "+forward", "--id", str(mid)]
        sub += _repeat("--to", to)
        sub += _body_args(params)
        if params.get("include_attachments"):
            sub.append("--include-attachments")
        sub += _repeat("--cc", params.get("cc"))
        sub += _repeat("--bcc", params.get("bcc"))
        sub += _repeat("--attachment", params.get("attachment"))
        sub += _confirm_args(params)
        return run_cli(sub)

    if act == "trash":
        mid = params.get("id")
        if not mid:
            return ToolResult(False, "trash 需要 id（msg_xxx）", error_code="BAD_ARGS")
        sub = ["message", "+trash", "--id", str(mid)]
        sub += _confirm_args(params, allow_confirmed=False)
        return run_cli(sub)

    if act == "delete":
        if params.get("all"):
            sub = ["message", "+delete", "--all"]
        elif params.get("id"):
            sub = ["message", "+delete", "--id", str(params["id"])]
        else:
            return ToolResult(False, "delete 需要 id（msg_xxx）或 all=true", error_code="BAD_ARGS")
        sub += _confirm_args(params, allow_confirmed=False)
        return run_cli(sub)

    if act in ("download", "download_attachment", "下载附件"):
        msg = params.get("msg") or params.get("id")
        att = params.get("att")
        if not msg or not att:
            return ToolResult(False, "download 需要 msg（msg_xxx）和 att（att_xxx）", error_code="BAD_ARGS")
        sub = ["attachment", "+download", "--msg", str(msg), "--att", str(att)]
        sub += _opt("--output", params.get("output"))
        return _download(sub)

    return ToolResult(
        False,
        f"未知邮件动作：{act or '(空)'}。支持的动作：{'/'.join(_ACTIONS)}",
        error_code="BAD_ARGS",
    )
