"""受限工作区文件工具。"""
from __future__ import annotations

from pathlib import Path, PurePosixPath
from typing import Any

from joha.config.paths import WORKSPACE_DIR
from joha.tools.base import Tool, ToolPolicy, ToolResult

WORKSPACE_ROOT = Path(WORKSPACE_DIR)


def _resolve_path(relative_path: str) -> Path:
    normalized = str(relative_path or "").strip().replace("\\", "/")
    path = PurePosixPath(normalized)
    if not normalized or path.is_absolute() or ".." in path.parts:
        raise ValueError("路径必须是 data/output/abc 内的相对文件路径")

    root = WORKSPACE_ROOT.resolve()
    target = (root / Path(*path.parts)).resolve()
    if target == root or root not in target.parents:
        raise ValueError("路径必须指向 data/output/abc 内的文件")
    return target


def write_workspace_file(
    relative_path: str,
    content: str,
    mode: str = "overwrite",
    **_: Any,
) -> ToolResult:
    """在 data/output/abc 沙箱内写入 UTF-8 文本文件。"""
    try:
        target = _resolve_path(relative_path)
        target.parent.mkdir(parents=True, exist_ok=True)
        file_mode = "a" if mode == "append" else "w"
        with target.open(file_mode, encoding="utf-8", newline="") as file:
            file.write(content)
        relative = target.relative_to(WORKSPACE_ROOT.resolve()).as_posix()
        return ToolResult(
            ok=True,
            content=f"已{'追加' if mode == 'append' else '写入'} data/output/abc/{relative}",
            data={"path": relative, "mode": mode, "characters": len(content)},
            artifacts=[str(target)],
        )
    except (OSError, ValueError) as exc:
        return ToolResult(
            ok=False,
            content=f"写入失败：{exc}",
            error_code="WORKSPACE_WRITE_FAILED",
        )


workspace_write_tool = Tool(
    name="workspace_write",
    description=(
        "在 data/output/abc 工作区内创建或更新文本文件，可建立子目录。"
        "适合保存便签、清单、草稿、状态和其他小巧思；不能访问该目录之外。"
    ),
    parameters={
        "type": "object",
        "properties": {
            "relative_path": {
                "type": "string",
                "description": "data/output/abc 内的相对文件路径，例如 notes/idea.txt",
                "minLength": 1,
            },
            "content": {
                "type": "string",
                "description": "要写入的完整文本内容",
            },
            "mode": {
                "type": "string",
                "enum": ["overwrite", "append"],
                "default": "overwrite",
                "description": "覆盖写入或追加写入",
            },
        },
        "required": ["relative_path", "content"],
        "additionalProperties": False,
    },
    handler=write_workspace_file,
    policy=ToolPolicy(
        filesystem_write=True,
        side_effect=True,
    ),
    category="workspace",
    aliases=["写文件", "记下来"],
)

TOOLS = [workspace_write_tool]
