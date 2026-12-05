"""长期记忆存取与显式提取测试。"""
from joha.memory.long_term import LongTermMemory, extract_explicit_memory


def test_remember_and_recall_by_keyword(tmp_path):
    memory = LongTermMemory(path=str(tmp_path / "long_term.json"))
    memory.remember("周五要交季度报告", scope="group", scope_id="100")

    items = memory.recall("报告什么时候交", group_id="100")
    assert len(items) == 1
    assert "报告" in items[0]["content"]


def test_scope_isolation(tmp_path):
    memory = LongTermMemory(path=str(tmp_path / "long_term.json"))
    memory.remember("我叫小明", scope="user", scope_id="1")
    memory.remember("本群周五开黑", scope="group", scope_id="100")

    # 同群其他用户能看到群约定，但看不到用户 1 的偏好
    other = memory.recall("周五开黑", group_id="100", user_id="2")
    assert [item["content"] for item in other] == ["本群周五开黑"]

    # 用户 1 在另一个群仍能召回自己的身份记忆
    own = memory.recall("我叫什么", group_id="200", user_id="1")
    assert [item["content"] for item in own] == ["我叫小明"]

    # 换群后群约定不可见
    assert memory.recall("开黑", group_id="200", user_id="2") == []


def test_duplicate_updates_instead_of_append(tmp_path):
    memory = LongTermMemory(path=str(tmp_path / "long_term.json"))
    memory.remember("周五要交季度报告", scope="group", scope_id="100")
    memory.remember("周五要交季度报告", scope="group", scope_id="100")

    items = memory.list_items(group_id="100")
    assert len(items) == 1


def test_build_block_contains_scope_label(tmp_path):
    memory = LongTermMemory(path=str(tmp_path / "long_term.json"))
    memory.remember("我叫小明", scope="user", scope_id="1")

    block = memory.build_block("我叫什么", group_id="100", user_id="1")
    assert "相关长期记忆" in block
    assert "用户1：我叫小明" in block


def test_forget_and_clear_group(tmp_path):
    memory = LongTermMemory(path=str(tmp_path / "long_term.json"))
    memory.remember("本群周五开黑", scope="group", scope_id="100")
    memory.remember("我叫小明", scope="user", scope_id="1")

    assert memory.forget("开黑", group_id="100", user_id="1") == 1
    assert memory.clear_group("100") == 0

    memory.remember("本群周日聚餐", scope="group", scope_id="100")
    assert memory.clear_group("100") == 1
    # 用户级条目不受群清理影响
    assert memory.list_items(group_id="100", user_id="1")[0]["content"] == "我叫小明"


def test_extract_explicit_memory_patterns():
    assert extract_explicit_memory("记住 周五要交报告") == {
        "content": "周五要交报告", "kind": "fact", "scope": "group",
    }
    assert extract_explicit_memory("记住 我下周三考试") == {
        "content": "我下周三考试", "kind": "fact", "scope": "user",
    }
    assert extract_explicit_memory("我叫小明") == {
        "content": "我叫小明", "kind": "fact", "scope": "user",
    }
    assert extract_explicit_memory("我喜欢吃辣的") == {
        "content": "我喜欢吃辣的", "kind": "preference", "scope": "user",
    }
    assert extract_explicit_memory("你记住了吗？") is None
    assert extract_explicit_memory("今天天气不错") is None
    assert extract_explicit_memory("我爱你们") is None
    assert extract_explicit_memory("我叫小明一起吃饭") is None
