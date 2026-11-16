"""
基础测试运行器
"""
import unittest
import sys
import os

# 将项目根目录加入路径
PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, PROJECT_ROOT)


def run_all_tests():
    loader = unittest.TestLoader()
    # top_level_dir 必须指向项目根，使测试以 tests.* 包形式导入，
    # 否则 tests/__init__.py 的存储重定向引导不会执行，测试会写入真实 johadata
    suite = loader.discover(
        os.path.join(PROJECT_ROOT, "tests"),
        pattern="test_*.py",
        top_level_dir=PROJECT_ROOT,
    )
    runner = unittest.TextTestRunner(verbosity=2)
    result = runner.run(suite)
    return 0 if result.wasSuccessful() else 1


if __name__ == "__main__":
    sys.exit(run_all_tests())
