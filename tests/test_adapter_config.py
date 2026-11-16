"""多实例（同后端多账号）配置解析测试。"""
import shutil
from pathlib import Path

import yaml

from joha.adapter.adapter_config import ConfigManager

_TMP = Path(__file__).resolve().parent / ".tmp_instances"


def _write(cfg: dict) -> Path:
    shutil.rmtree(_TMP, ignore_errors=True)
    _TMP.mkdir(parents=True, exist_ok=True)
    path = _TMP / "connection.yaml"
    path.write_text(yaml.safe_dump(cfg, allow_unicode=True, sort_keys=False), encoding="utf-8")
    return path


def test_single_instance_backward_compatible():
    path = _write({
        "adapter": "napcat",
        "napcat": {"ws_uri": "ws://127.0.0.1:3002", "ws_token": "t0"},
    })
    cm = ConfigManager(str(path))
    assert cm.get_instances() == {}
    assert cm.get_active_instance_name() == ""
    assert cm.get_ws_uri() == "ws://127.0.0.1:3002"
    assert cm.get_ws_token() == "t0"
    assert cm.get_instance_bt_uin() == ""
    shutil.rmtree(_TMP, ignore_errors=True)


def test_multi_instance_active_resolution():
    path = _write({
        "adapter": "snowluma",
        "bt_uin": "111",
        "snowluma": {
            "active_instance": "second",
            "instances": {
                "main": {"label": "主号", "ws_uri": "ws://127.0.0.1:3001", "ws_token": "a"},
                "second": {
                    "label": "小号",
                    "ws_uri": "ws://127.0.0.1:3011",
                    "ws_token": "b",
                    "bt_uin": "222",
                },
            },
        },
    })
    cm = ConfigManager(str(path))
    assert set(cm.get_instances()) == {"main", "second"}
    assert cm.get_active_instance_name() == "second"
    assert cm.get_ws_uri() == "ws://127.0.0.1:3011"
    assert cm.get_ws_token() == "b"
    assert cm.get_instance_bt_uin() == "222"
    shutil.rmtree(_TMP, ignore_errors=True)


def test_multi_instance_fallback_to_first():
    path = _write({
        "adapter": "snowluma",
        "snowluma": {
            "instances": {
                "main": {"ws_uri": "ws://127.0.0.1:3001"},
                "second": {"ws_uri": "ws://127.0.0.1:3011"},
            },
        },
    })
    cm = ConfigManager(str(path))
    # 未指定 active_instance 时回退到第一个实例
    assert cm.get_active_instance_name() == "main"
    assert cm.get_ws_uri() == "ws://127.0.0.1:3001"
    shutil.rmtree(_TMP, ignore_errors=True)


def test_set_active_instance_persists():
    path = _write({
        "adapter": "snowluma",
        "snowluma": {
            "active_instance": "main",
            "instances": {
                "main": {"ws_uri": "ws://127.0.0.1:3001"},
                "second": {"ws_uri": "ws://127.0.0.1:3011"},
            },
        },
    })
    cm = ConfigManager(str(path))
    assert cm.set_active_instance("second") is True

    reloaded = ConfigManager(str(path))
    assert reloaded.get_active_instance_name() == "second"
    assert reloaded.get_ws_uri() == "ws://127.0.0.1:3011"

    assert cm.set_active_instance("nope") is False
    shutil.rmtree(_TMP, ignore_errors=True)
