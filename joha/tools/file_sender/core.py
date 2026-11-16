"""
文件发送工具核心逻辑
- 限定 data/output/abc 目录（与 workspace_write 同一沙箱）
- 路径穿越防护
- 返回文件标记供 message_handler 发送
"""
from __future__ import annotations

import os

from joha.config.paths import WORKSPACE_DIR

# 允许的目录：data/output/abc（绝对路径，防止路径穿越）
_ALLOWED_DIR = os.path.normpath(WORKSPACE_DIR)

# 不允许发送的文件扩展名
_BLOCKED_EXTS = {".py", ".sh", ".bat", ".exe", ".dll", ".so"}

# 单个文件大小上限（MB）
_MAX_SIZE_MB = 50


class FileSender:
    """文件发送工具核心类"""

    @staticmethod
    def resolve_safe(filename: str) -> str | None:
        """解析并校验沙箱内相对路径，返回绝对路径或 None（不安全/不存在/被禁止）。"""
        raw = (filename or "").strip().replace("\\", "/").lstrip("/")
        if not raw or ".." in raw.split("/"):
            return None
        parts = [p for p in raw.split("/") if p]
        if not parts or any(p.startswith(".") for p in parts):
            return None
        abs_path = os.path.normpath(os.path.join(_ALLOWED_DIR, *parts))
        if not abs_path.startswith(_ALLOWED_DIR + os.sep):
            return None
        if not os.path.isfile(abs_path):
            return None
        if os.path.splitext(abs_path)[1].lower() in _BLOCKED_EXTS:
            return None
        if os.path.getsize(abs_path) > _MAX_SIZE_MB * 1024 * 1024:
            return None
        return abs_path

    @staticmethod
    def _rel(abs_path: str) -> str:
        return os.path.relpath(abs_path, _ALLOWED_DIR).replace(os.sep, "/")

    @staticmethod
    def list_files() -> tuple[bool, str, list[dict]]:
        """列出 data/output/abc 下可发送的文件（含子目录，最多展示 100 个）。"""
        if not os.path.isdir(_ALLOWED_DIR):
            return True, "暂无可发送的文件", []
        files = []
        for root, dirs, names in os.walk(_ALLOWED_DIR):
            dirs[:] = sorted(d for d in dirs if not d.startswith("."))
            for name in sorted(names):
                if name.startswith("."):
                    continue
                full = os.path.join(root, name)
                if not os.path.isfile(full):
                    continue
                ext = os.path.splitext(name)[1].lower()
                if ext in _BLOCKED_EXTS:
                    continue
                size_kb = round(os.path.getsize(full) / 1024, 1)
                files.append({"name": FileSender._rel(full), "size_kb": size_kb})
        if not files:
            return True, "暂无可发送的文件", []
        shown = files[:100]
        listing = "\n".join(f"  {f['name']} ({f['size_kb']}KB)" for f in shown)
        if len(files) > len(shown):
            listing += f"\n  …共 {len(files)} 个文件，仅显示前 {len(shown)} 个"
        return True, f"可用文件：\n{listing}", files

    @staticmethod
    def send_file(filename: str) -> tuple[bool, str, str | None]:
        """校验文件并返回发送标记。成功时返回 (True, marker, abs_path)。"""
        filename = (filename or "").strip()
        if not filename:
            return False, "缺少文件名参数，可先列出文件再指定要发送的名称", None
        abs_path = FileSender.resolve_safe(filename)
        if abs_path is None:
            return False, f"文件不存在或不允许发送: {filename}", None
        return True, f"📎FILE:{abs_path}", abs_path
