"""
Qoder Agent SDK 调用封装
通过 qodercn-agent-sdk 一次性 query() 运行 Qoder Agent，收集文本回复与工具活动。
"""
from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from pathlib import Path

from joha.config.paths import QODER_AUTH_FILE
from joha.tools.workspace.tool import WORKSPACE_ROOT, _resolve_path

DEFAULT_CWD = str(WORKSPACE_ROOT)
DEFAULT_ALLOWED_TOOLS = ["Read", "Glob", "Grep"]
DEFAULT_MODEL = "auto"
MAX_TURNS = 20
AUTH_FILE = Path(QODER_AUTH_FILE)

AUTH_HINT = (
    "Qoder 未认证。请二选一：\n"
    f"1. 在 {AUTH_FILE} 中写入 {{\"personal_access_token\": \"pt-...\"}}；\n"
    "2. 设置环境变量 QODERCN_PERSONAL_ACCESS_TOKEN，然后重启 Joha。"
)


@dataclass
class QoderResult:
    """Qoder Agent 单次运行结果"""

    ok: bool
    text: str = ""
    tools: list[str] = field(default_factory=list)
    error: str = ""
    session_id: str = ""
    cost_usd: float | None = None


def _read_pat() -> str:
    """读取 PAT：环境变量优先，其次 data/qoder/auth.json。"""
    token = os.environ.get("QODERCN_PERSONAL_ACCESS_TOKEN", "").strip()
    if token:
        return token
    try:
        data = json.loads(AUTH_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return ""
    return str(data.get("personal_access_token", "")).strip()


def _build_auth():
    """按 PAT > 本机 qoderclicn 登录态 的顺序选择认证方式。"""
    from qodercn_agent_sdk import access_token_from_env, qodercli_auth

    if _read_pat():
        # SDK 只从环境变量读取 PAT，这里注入后交给官方构造函数
        os.environ["QODERCN_PERSONAL_ACCESS_TOKEN"] = _read_pat()
        return access_token_from_env()
    return qodercli_auth()


def _build_prompt(prompt: str, cwd: str) -> str:
    return f"{prompt.strip()}\n\n（工作目录：{cwd}，只读任务优先，不要做超出要求的改动。）"


def _collect_message(message, result: QoderResult) -> None:
    """从 SDK 消息中提取文本与工具调用，并记录最终结果。"""
    msg_type = type(message).__name__
    if msg_type == "AssistantMessage":
        for block in getattr(message, "content", None) or []:
            block_type = type(block).__name__
            if block_type == "TextBlock":
                text = getattr(block, "text", "") or ""
                if text.strip():
                    result.text = f"{result.text}\n{text.strip()}".strip()
            elif block_type == "ToolUseBlock":
                name = getattr(block, "name", "") or ""
                if name:
                    result.tools.append(name)
    elif msg_type == "ResultMessage":
        result.session_id = getattr(message, "session_id", "") or result.session_id
        cost = getattr(message, "total_cost_usd", None)
        if isinstance(cost, (int, float)):
            result.cost_usd = float(cost)
        if getattr(message, "is_error", False):
            result.ok = False
            detail = getattr(message, "result", "") or getattr(message, "subtype", "")
            result.error = str(detail)[:300]


def _resolve_workdir(cwd: str) -> Path:
    """把 cwd 解析到 data/output/abc 沙箱内：相对路径或空值都按沙箱根目录处理。"""
    raw = (cwd or "").strip().replace("\\", "/")
    root = WORKSPACE_ROOT.resolve()
    if not raw:
        return root
    if raw == str(root).replace("\\", "/") or raw in (".", "./"):
        return root
    if raw.upper().startswith(str(root).upper().replace("\\", "/")):
        raw = raw[len(str(root).replace("\\", "/")):].lstrip("/")
    try:
        return _resolve_path(raw)
    except ValueError as exc:
        raise ValueError(f"工作目录必须是 data/output/abc 内的子目录：{exc}") from exc


async def run_qoder(
    prompt: str,
    *,
    cwd: str = "",
    model: str = "",
    max_turns: int = MAX_TURNS,
    allow_write: bool = False,
    timeout: float = 180.0,
) -> QoderResult:
    """
    运行一次 Qoder Agent 任务。

    Args:
        prompt: 交给 Agent 的自然语言任务
        cwd: Agent 工作目录，须位于 data/output/abc 沙箱内，空值即沙箱根目录
        model: 模型名，空则用默认
        max_turns: 轮次上限
        allow_write: 是否允许 Agent 修改工作目录（默认只读）
        timeout: 整体超时（秒）
    """
    if not prompt or not prompt.strip():
        return QoderResult(False, error="任务描述不能为空")

    try:
        from qodercn_agent_sdk import QoderAgentOptions, query
    except ImportError:
        return QoderResult(
            False,
            error="未安装 qodercn-agent-sdk，请执行：pip install qodercn-agent-sdk",
        )

    try:
        workdir = _resolve_workdir(cwd)
    except ValueError as exc:
        return QoderResult(False, error=str(exc))
    workdir.mkdir(parents=True, exist_ok=True)
    if not workdir.is_dir():
        return QoderResult(False, error=f"工作目录不存在：{workdir}")

    allowed_tools = list(DEFAULT_ALLOWED_TOOLS)
    if allow_write:
        allowed_tools += ["Write", "Edit"]

    try:
        auth = _build_auth()
    except Exception as exc:  # noqa: BLE001
        return QoderResult(False, error=f"认证配置失败：{exc}")

    options = QoderAgentOptions(
        auth=auth,
        cwd=str(workdir),
        model=model.strip() or DEFAULT_MODEL,
        max_turns=max(1, int(max_turns)),
        tools=allowed_tools,
        allowed_tools=allowed_tools,
        permission_mode="acceptEdits" if allow_write else "default",
    )

    result = QoderResult(True)

    async def _consume() -> None:
        async for message in query(prompt=_build_prompt(prompt, str(workdir)), options=options):
            _collect_message(message, result)

    import asyncio

    try:
        await asyncio.wait_for(_consume(), timeout=timeout)
    except asyncio.TimeoutError:
        return QoderResult(False, error=f"任务超时（{int(timeout)} 秒）")
    except Exception as exc:  # noqa: BLE001
        # 未登录时 SDK 的 initialize 握手会静默超时，且 stderr 无输出
        if "initialize" in str(exc) or "login" in str(exc).lower():
            return QoderResult(False, error=AUTH_HINT)
        return QoderResult(False, error=f"Qoder 调用失败：{exc}")

    if not result.text and result.ok:
        result.ok = False
        result.error = "Agent 未返回文本内容"
    return result


def format_result(result: QoderResult, prompt: str) -> str:
    """把运行结果整理成聊天可读文本。"""
    if not result.ok and not result.text:
        return f"❌ Qoder 任务失败\n━━━━━━━━━━━━━━\n{result.error}"

    header = f"🤖 Qoder Agent\n━━━━━━━━━━━━━━\n📝 {prompt.strip()[:80]}"
    footer_parts = []
    if result.tools:
        unique_tools = list(dict.fromkeys(result.tools))
        footer_parts.append(f"🔧 工具：{', '.join(unique_tools)}")
    if result.cost_usd is not None:
        footer_parts.append(f"💰 用量：${result.cost_usd:.4f}")
    footer = ("\n━━━━━━━━━━━━━━\n" + "\n".join(footer_parts)) if footer_parts else ""
    body = result.text or f"⚠️ {result.error}"
    return f"{header}\n━━━━━━━━━━━━━━\n{body}{footer}"


def dump_result(result: QoderResult) -> str:
    """调试用：结果转 JSON。"""
    return json.dumps(
        {
            "ok": result.ok,
            "text": result.text,
            "tools": result.tools,
            "session_id": result.session_id,
            "cost_usd": result.cost_usd,
            "error": result.error,
        },
        ensure_ascii=False,
    )
