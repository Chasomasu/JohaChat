"""文件 IO 工具。

集中提供「原子写入」能力，避免直接用 ``open(path, 'w')`` + ``json.dump``
原地截断写入：进程在写入过程中被强杀（机器人常被终止）会留下半截 JSON，
下次启动解析失败、数据损坏。原子写入先写同目录临时文件再 ``os.replace``，
同一文件系统上的 rename 是原子的，要么看到旧文件、要么看到完整新文件。
"""
from __future__ import annotations

import contextlib
import json
import os
import tempfile
import time
from pathlib import Path
from typing import Any

# Windows 上 os.replace 在目标文件被其它句柄短暂占用时会抛 [WinError 5]，
# 这类占用通常是瞬时（杀毒扫描 / 并发写入），重试可消除绝大多数误报。
_REPLACE_MAX_RETRIES = 5
_REPLACE_RETRY_INTERVAL = 0.05


def _atomic_replace(tmp_name: str, target: str) -> None:
    last_err: OSError | None = None
    for attempt in range(_REPLACE_MAX_RETRIES):
        try:
            os.replace(tmp_name, target)
            return
        except OSError as exc:  # Windows 文件锁/防病毒瞬时占用
            last_err = exc
            time.sleep(_REPLACE_RETRY_INTERVAL * (attempt + 1))
    assert last_err is not None
    raise last_err


def atomic_write_json(
    path: str | os.PathLike[str],
    data: Any,
    *,
    encoding: str = "utf-8",
    indent: int = 2,
    ensure_ascii: bool = False,
) -> None:
    """原子地写入 JSON 文件。

    Args:
        path: 目标文件路径。临时文件创建在同目录，完成后 ``os.replace`` 覆盖。
        data: 任意可 ``json`` 序列化的对象。
        encoding: 文本编码，默认 utf-8。
        indent: JSON 缩进，默认 2。
        ensure_ascii: 是否转义非 ASCII，默认 False（保留中文可读性）。

    Raises:
        原样透传 ``TypeError`` / ``OSError`` 等，由调用方处理。
    """
    path = Path(path)
    parent = path.parent
    parent.mkdir(parents=True, exist_ok=True)

    fd, tmp_name = tempfile.mkstemp(dir=str(parent), suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding=encoding) as f:
            json.dump(data, f, ensure_ascii=ensure_ascii, indent=indent)
            f.flush()
        _atomic_replace(tmp_name, str(path))
    finally:
        # replace 成功后临时文件已被移走；失败则清理残留，避免堆积 .tmp
        with contextlib.suppress(OSError):
            os.remove(tmp_name)
