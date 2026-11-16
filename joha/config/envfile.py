"""极简 .env 加载器（零依赖）。

- 读取项目根目录 `.env`，把 `KEY=VALUE` 写入 `os.environ`
- 已存在的环境变量不覆盖（系统环境优先）
- 支持 `#` 注释、空行、值两侧引号
"""
from __future__ import annotations

import os
from pathlib import Path

_LOADED = False


def _strip_quotes(value: str) -> str:
    if len(value) >= 2 and value[0] == value[-1] and value[0] in ('"', "'"):
        return value[1:-1]
    return value


def load_env_file(path: str | os.PathLike | None = None) -> int:
    """加载 .env 文件，返回新写入的环境变量条数。

    同一进程内只执行一次（重复调用直接返回 0）。
    """
    global _LOADED
    if _LOADED:
        return 0
    _LOADED = True

    env_path = Path(path) if path else None
    if env_path is None or not env_path.is_file():
        return 0

    count = 0
    try:
        for raw_line in env_path.read_text(encoding="utf-8").splitlines():
            line = raw_line.strip()
            if not line or line.startswith("#"):
                continue
            if line.startswith("export "):
                line = line[len("export "):].lstrip()
            if "=" not in line:
                continue
            key, value = line.split("=", 1)
            key = key.strip()
            if not key:
                continue
            value = _strip_quotes(value.strip())
            if key not in os.environ:
                os.environ[key] = value
                count += 1
    except OSError:
        return 0
    return count
