"""实例数据作用域与迁移逻辑测试。"""
import os

from joha.config.paths import migrate_layout


def _touch(path: str, content: str = "{}"):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(content)


def test_migrate_moves_business_dirs_only(tmp_path):
    shared = tmp_path / "data"
    _touch(str(shared / "state" / "cooldown.json"))
    _touch(str(shared / "config" / "group_modes.json"))
    (shared / "logs").mkdir()
    (shared / "system").mkdir()

    moved = migrate_layout(str(shared), "main")

    assert set(moved) == {"state", "config"}
    inst = shared / "instances" / "main"
    assert (inst / "state" / "cooldown.json").exists()
    assert (inst / "config" / "group_modes.json").exists()
    # 共享目录留在根下
    assert (shared / "logs").exists()
    assert (shared / "system").exists()
    assert not (shared / "state").exists()


def test_migrate_is_idempotent(tmp_path):
    shared = tmp_path / "data"
    _touch(str(shared / "memory" / "group_1.json"))

    first = migrate_layout(str(shared), "main")
    second = migrate_layout(str(shared), "main")

    assert first == ["memory"]
    assert second == []


def test_migrate_skips_single_instance(tmp_path):
    shared = tmp_path / "data"
    _touch(str(shared / "state" / "cooldown.json"))

    assert migrate_layout(str(shared), "") == []
    assert (shared / "state" / "cooldown.json").exists()


def test_migrate_into_placeholder_dir(tmp_path):
    """模块 import 时可能先建了空壳目录，此时仍应把源数据迁入。"""
    shared = tmp_path / "data"
    _touch(str(shared / "memory" / "group_1.json"))
    (shared / "instances" / "main" / "memory").mkdir(parents=True)

    moved = migrate_layout(str(shared), "main")

    assert moved == ["memory"]
    assert (shared / "instances" / "main" / "memory" / "group_1.json").exists()
    assert not (shared / "memory").exists()


def test_migrate_keeps_existing_target_data(tmp_path):
    """目标已有数据时不覆盖，源目录保持原样。"""
    shared = tmp_path / "data"
    _touch(str(shared / "users" / "old" / "h.json"))
    _touch(str(shared / "instances" / "main" / "users" / "new" / "h.json"))

    assert migrate_layout(str(shared), "main") == []
    assert (shared / "users" / "old" / "h.json").exists()
    assert (shared / "instances" / "main" / "users" / "new" / "h.json").exists()


def test_migrate_creates_instance_dir_when_no_data(tmp_path):
    shared = tmp_path / "data"
    shared.mkdir()

    assert migrate_layout(str(shared), "main") == []
    assert (shared / "instances" / "main").is_dir()
