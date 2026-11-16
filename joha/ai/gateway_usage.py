"""
rqhapiV3 网关用量数据源

Joha 的 LLM 请求实际走本地网关（默认 ws provider → 127.0.0.1:4568/wb），
网关会把每次请求的真实 token 用量落到 gateway-usage/<起始日>_<结束日>.json。
本模块只读这些文件，提供与本地统计同口径的聚合结果。

目录与过滤条件可在 tool_config.json 的 gateway_usage 段配置：
    {
      "gateway_usage": {
        "dir": "D:/asato/rqhapiV3/gateway-usage",
        "key_name": "nbbb",
        "route": "joha"
      }
    }
"""
from __future__ import annotations

import json
import os
import re
from datetime import date, datetime, timedelta
from typing import Any

from joha.config.config_manager import config
from joha.config.paths import PROJECT_ROOT

# 默认目录：Joha 同级目录下的 rqhapiV3/gateway-usage
DEFAULT_DIR = os.path.join(os.path.dirname(PROJECT_ROOT), "rqhapiV3", "gateway-usage")

# 文件名形如 2026-10-21_25.json（覆盖 21 日 ~ 25 日）
_FILE_RE = re.compile(r"^(\d{4}-\d{2}-\d{2})_(\d{1,2})\.json$")


def _usage_dir() -> str:
    return str(config.get_tool_config("gateway_usage.dir", DEFAULT_DIR) or DEFAULT_DIR)


def _gateway_data_path() -> str:
    return os.path.join(os.path.dirname(_usage_dir()), "gateway-data.json")


def resolve_client_key() -> str:
    """解析 Joha 在网关上对应的 key 名。

    优先取 gateway_usage.key_name 配置；未配置时用当前 provider 的 api_key
    去 gateway-data.json 的 keys 里反查（api_key 即网关 key 的 value）。
    """
    configured = str(config.get_tool_config("gateway_usage.key_name", "") or "")
    if configured:
        return configured

    api_key = str(config.get_llm_api_key("chat") or "")
    if not api_key:
        return ""
    try:
        with open(_gateway_data_path(), encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, json.JSONDecodeError):
        return ""
    for key in data.get("keys", []) if isinstance(data, dict) else []:
        if isinstance(key, dict) and str(key.get("value", "")) == api_key:
            return str(key.get("name") or "")
    return ""


def _filter_config() -> tuple[str, str]:
    """返回 (key_name, route) 过滤条件，空字符串表示不过滤"""
    route = str(config.get_tool_config("gateway_usage.route", "") or "")
    return resolve_client_key(), route


def _file_range(name: str) -> tuple[str, str] | None:
    """文件名 2026-10-21_25.json → 覆盖 21 日 ~ 25 日。"""
    matched = _FILE_RE.match(name)
    if not matched:
        return None
    start = matched.group(1)
    try:
        start_date = datetime.strptime(start, "%Y-%m-%d").date()
    except ValueError:
        return None
    end_day = int(matched.group(2))
    if end_day < start_date.day:
        end_day = start_date.day
    end_date = start_date + timedelta(days=end_day - start_date.day)
    return start, end_date.isoformat()


def _read_file(path: str) -> list[dict[str, Any]]:
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, json.JSONDecodeError):
        return []
    return data if isinstance(data, list) else []


def load_records(days: int = 1, key_name: str = "", route: str = "") -> list[dict[str, Any]]:
    """读取指定时间范围内的网关用量记录。

    Args:
        days: 统计最近多少天（含今天），0 表示全部
        key_name: 只保留指定网关 key 名（空表示不过滤）
        route: 只保留指定路由名（空表示不过滤）
    """
    directory = _usage_dir()
    if not os.path.isdir(directory):
        return []

    cutoff = ""
    if days > 0:
        cutoff = (date.today() - timedelta(days=days - 1)).isoformat()

    records: list[dict[str, Any]] = []
    for name in sorted(os.listdir(directory)):
        span = _file_range(name)
        if span is None:
            continue
        start, end = span
        # 文件名窗口与统计范围无交集时跳过，避免解析无关大文件
        if cutoff and end < cutoff:
            continue
        for record in _read_file(os.path.join(directory, name)):
            if not isinstance(record, dict):
                continue
            day = str(record.get("time", ""))[:10]
            if cutoff and day < cutoff:
                continue
            if key_name and str(record.get("keyName", "")) != key_name:
                continue
            if route and str(record.get("routeName", "")) != route:
                continue
            records.append(record)
    return records


def _new_bucket() -> dict[str, int]:
    return {"calls": 0, "errors": 0, "prompt_tokens": 0, "completion_tokens": 0,
            "total_tokens": 0, "reasoning_tokens": 0, "cache_read_tokens": 0}


def _add(bucket: dict[str, int], record: dict[str, Any]) -> None:
    bucket["calls"] += 1
    status = int(record.get("statusCode") or 0)
    if status >= 400:
        bucket["errors"] += 1
    bucket["prompt_tokens"] += int(record.get("promptTokens") or 0)
    bucket["completion_tokens"] += int(record.get("completionTokens") or 0)
    bucket["total_tokens"] += int(record.get("totalTokens") or 0)
    bucket["reasoning_tokens"] += int(record.get("reasoningTokens") or 0)
    bucket["cache_read_tokens"] += int(record.get("cacheReadTokens") or 0)


def summary(days: int = 1, key_name: str | None = None, route: str | None = None) -> dict[str, Any]:
    """聚合网关用量。

    默认展示网关全部 key 的总览（便于看整体消耗），
    同时返回 Joha 自身 key（resolved_key）供报表标注。

    Args:
        days: 统计最近多少天（含今天），0 表示全部
        key_name: 显式指定只统计某个 key，None 表示不过滤
        route: 显式指定只统计某个路由，None 表示不过滤
    """
    cfg_key, cfg_route = _filter_config()
    records = load_records(
        days=days,
        key_name=key_name or "",
        route=cfg_route if route is None else route,
    )

    total = _new_bucket()
    models: dict[str, dict[str, int]] = {}
    keys: dict[str, dict[str, int]] = {}
    days_seen: set[str] = set()

    for record in records:
        _add(total, record)
        day = str(record.get("time", ""))[:10]
        if day:
            days_seen.add(day)
        _add(models.setdefault(str(record.get("model") or "unknown"), _new_bucket()), record)
        _add(keys.setdefault(str(record.get("keyName") or "unknown"), _new_bucket()), record)

    ordered = sorted(days_seen)
    return {
        "available": bool(records),
        "dir": _usage_dir(),
        "key": key_name or cfg_key,
        "days": len(ordered),
        "start": ordered[0] if ordered else "",
        "end": ordered[-1] if ordered else "",
        "total": total,
        "models": models,
        "keys": keys,
    }
