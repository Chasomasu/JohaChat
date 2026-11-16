"""存储路径契约测试。"""
import os

from joha.config import paths


def test_state_dir_under_data_root():
    # 单实例：data/state；多实例：data/instances/<name>/state
    assert os.path.dirname(paths.STATE_DIR) == paths.DATA_ROOT
    assert paths.STATE_DIR.replace("\\", "/").endswith("state")


def test_state_files_live_under_state_dir():
    assert paths.COOLDOWN_FILE == os.path.join(paths.STATE_DIR, "cooldown.json")
    assert paths.GROUP_STATES_FILE == os.path.join(paths.STATE_DIR, "group_states.json")


def test_isolated_dirs_follow_data_root():
    for d in (
        paths.CONFIG_DIR,
        paths.STATE_DIR,
        paths.USERS_DIR,
        paths.CONVERSATIONS_DIR,
        paths.MEMORY_DIR,
        paths.LEGACY_DIR,
    ):
        assert d.startswith(paths.DATA_ROOT)


def test_shared_dirs_stay_under_shared_root():
    for d in (paths.LOG_DIR, paths.OUTPUT_DIR, paths.SYSTEM_DIR):
        assert d.startswith(paths.SHARED_DATA_ROOT)
