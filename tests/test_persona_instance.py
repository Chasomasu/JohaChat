"""人设按实例(账号)分组的注册表读写测试。"""
import json
import shutil
from pathlib import Path

from joha.managers.persona_manager import PersonaManager

_TMP = Path(__file__).resolve().parent / ".tmp_persona"


def _make_registry(cfg: dict) -> str:
    shutil.rmtree(_TMP, ignore_errors=True)
    _TMP.mkdir(parents=True, exist_ok=True)
    path = _TMP / "persona_registry.json"
    path.write_text(json.dumps(cfg, ensure_ascii=False), encoding="utf-8")
    return str(path)


def test_instance_persona_roundtrip():
    path = _make_registry({
        "a": {"display_name": "A"},
        "b": {"display_name": "B"},
        "_active": "a",
        "_bindings": {},
    })
    pm = PersonaManager(registry_file=path)
    assert pm.get_active_persona_name() == "a"
    assert pm.get_instance_persona("main") == ""

    assert pm.set_instance_persona("main", "b") is True
    assert pm.get_instance_persona("main") == "b"

    # 重新加载后仍保留（持久化）
    pm2 = PersonaManager(registry_file=path)
    assert pm2.get_instance_persona("main") == "b"

    # 未知人设 / 未知实例
    assert pm2.set_instance_persona("main", "nope") is False
    assert pm2.get_instance_persona("ghost") == ""


def test_instance_persona_isolated_per_instance():
    path = _make_registry({
        "a": {"display_name": "A"},
        "b": {"display_name": "B"},
        "_active": "a",
        "_instance_persona": {"main": "a", "second": "b"},
    })
    pm = PersonaManager(registry_file=path)
    assert pm.get_instance_persona("main") == "a"
    assert pm.get_instance_persona("second") == "b"

    # 切换全局活跃人设不影响实例记录
    assert pm.switch_persona("b") is True
    assert pm.get_instance_persona("main") == "a"
    shutil.rmtree(_TMP, ignore_errors=True)


def test_instance_group_bindings_isolated():
    path = _make_registry({
        "a": {"display_name": "A"},
        "b": {"display_name": "B"},
        "_active": "a",
        "_bindings": {"100": "a"},                    # 旧全局绑定（兼容）
        "_instance_bindings": {"main": {"100": "b"}},
    })
    pm = PersonaManager(registry_file=path)

    # 未设置实例：走全局绑定
    assert pm.get_group_persona_name("100") == "a"
    # 切到实例 main：走实例绑定
    pm.set_active_instance("main")
    assert pm.get_active_instance() == "main"
    assert pm.get_group_persona_name("100") == "b"
    # 未绑定的群回退活跃人设
    assert pm.get_group_persona_name("999") == "a"

    # 写入只影响当前实例
    assert pm.set_group_persona("200", "a") is True
    assert pm.get_instance_bindings("main")["200"] == "a"
    pm.set_active_instance("second")
    assert "200" not in pm.get_instance_bindings("second")
    assert pm.get_group_persona_name("200") == "a"  # 回退活跃

    # 持久化后仍可读
    pm2 = PersonaManager(registry_file=path)
    assert pm2.get_instance_bindings("main")["200"] == "a"
    assert pm2.get_instance_bindings("main")["100"] == "b"
    shutil.rmtree(_TMP, ignore_errors=True)
