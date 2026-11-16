"""Token 用量统计工具 —— 只统计 Joha 本体在网关上的用量

数据源：rqhapiV3 gateway-usage 文件，按 Joha 的网关 key 过滤。
"""
from __future__ import annotations

from joha.ai.gateway_usage import resolve_client_key, summary as gateway_summary
from joha.tools.base import ToolResult

DEFAULT_DAYS = 1
MAX_DAYS = 60
TOP_N = 5


def _parse_days(args: str) -> int:
    """解析统计范围：空 → 今天；"all" → 全部；数字 → 最近 N 天"""
    raw = (args or "").strip().lower()
    if not raw:
        return DEFAULT_DAYS
    first = raw.split()[0]
    if first in ("all", "全部"):
        return 0
    if first.isdigit():
        return min(MAX_DAYS, max(1, int(first)))
    return DEFAULT_DAYS


def _fmt(n: int) -> str:
    return f"{int(n):,}"


def _range_label(days: int, start: str, end: str) -> str:
    if days == 0:
        return f"全部（{start} ~ {end}）" if start else "全部（暂无数据）"
    if days == 1:
        return f"今天（{end or '暂无数据'}）"
    return f"最近 {days} 天（{start or '-'} ~ {end or '-'}）"


def _bucket_line(name: str, bucket: dict[str, int]) -> str:
    errors = f"（失败 {_fmt(bucket['errors'])}）" if bucket.get("errors") else ""
    return f"- {name}：{_fmt(bucket['calls'])} 次{errors} / {_fmt(bucket['total_tokens'])} token"


def build_report(args: str = "") -> str:
    days = _parse_days(args)
    key = resolve_client_key()
    # 只取 Joha 自己的网关 key；反查不到 key 时回退全量并标注
    gw = gateway_summary(days=days, key_name=key or None)
    total = gw["total"]

    lines = [
        "📊 马苏 Token 用量",
        "─" * 30,
        f"范围：{_range_label(days, gw['start'], gw['end'])}",
    ]
    if key:
        lines.append(f"网关 Key：{key}")
    lines.append("")

    if not gw.get("available"):
        lines.append(f"未读取到网关数据（目录：{gw['dir']}）")
        return "\n".join(lines)

    lines.extend([
        f"调用次数：{_fmt(total['calls'])}",
        f"输入 token：{_fmt(total['prompt_tokens'])}",
        f"输出 token：{_fmt(total['completion_tokens'])}",
        f"合计 token：{_fmt(total['total_tokens'])}",
    ])
    if total.get("errors"):
        lines.append(f"失败请求：{_fmt(total['errors'])} 次")
    if total.get("reasoning_tokens"):
        lines.append(f"其中推理 token：{_fmt(total['reasoning_tokens'])}")
    if total.get("cache_read_tokens"):
        lines.append(f"缓存命中 token：{_fmt(total['cache_read_tokens'])}")

    if gw["models"]:
        lines.append("")
        lines.append("按模型：")
        ranked = sorted(gw["models"].items(), key=lambda kv: kv[1]["total_tokens"], reverse=True)
        for name, bucket in ranked[:TOP_N]:
            lines.append(_bucket_line(name, bucket))
        if len(ranked) > TOP_N:
            lines.append(f"- 其余 {len(ranked) - TOP_N} 个模型略")

    lines.append("")
    lines.append("用法：/token_stats [天数|all]")
    return "\n".join(lines)


def run_token_stats(args: str = "", group_id: str | None = None) -> ToolResult:
    try:
        return ToolResult(True, build_report(args))
    except Exception as exc:  # noqa: BLE001
        return ToolResult(False, f"❌ Token 统计失败: {exc}", error_code="INTERNAL_ERROR")
