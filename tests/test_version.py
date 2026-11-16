"""版本一致性冒烟测试。"""
import joha


def test_joha_version():
    assert joha.__version__ == "4.5.0"


def test_adapter_version_matches_joha():
    from joha.adapter import __version__ as adapter_version

    assert adapter_version == joha.__version__


def test_lazy_export_contract():
    # 顶层延迟导出不应破坏 __version__ 访问
    assert isinstance(joha.__version__, str)
    assert "__version__" in joha.__all__
