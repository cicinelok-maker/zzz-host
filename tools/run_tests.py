"""跑所有单元测试。

## 用法

```
python tools/run_tests.py            # 简洁输出
python tools/run_tests.py -v         # 每个用例都列出来
```

## 为什么要有这个

`smoke_test` 只跑 `--help`，`audit_*` 只做静态扫描。
**判盘逻辑、止损线、调律预算这些算法原本一条测试都没有。**

这个跑 `tools/tests/` 下的 unittest 用例。
**不碰游戏、不碰 OCR**，所以任何机器上都能跑。
"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path
# **修控制台编码**（BUG-111 / BUG-170）。
#
# 中文 Windows 默认控制台是 **cp936（GBK）**，编不了 `✔ ✘ ⚠ █ ░ ▲`。
# 而本文件会打印这些 —— 在没设 `PYTHONIOENCODING=utf-8` 的机器上，
# **第一次打印就 `UnicodeEncodeError` 崩掉，exit 1**。
#
# 它原本是 71 个 tools/*.py 里**没修编码的 3 个之一**，
# 而 `run_tests` 正好是八项自检之一 —— 崩了就是「假红」。
import enc  # noqa: E402,F401  —— 只要 import，副作用就是修好编码

HERE = Path(__file__).resolve().parent
TESTS = HERE / "tests"


def main() -> int:
    if not TESTS.is_dir():
        print(f"✘ 没有测试目录：{TESTS}")
        return 2

    verbose = "-v" in sys.argv or "--verbose" in sys.argv

    # 让 tests/ 能 import core.*
    sys.path.insert(0, str(HERE))
    sys.path.insert(0, str(HERE.parent))

    loader = unittest.TestLoader()
    suite = loader.discover(str(TESTS), pattern="test_*.py",
                            top_level_dir=str(HERE))

    if suite.countTestCases() == 0:
        print("✘ 一个用例都没找到")
        return 2

    runner = unittest.TextTestRunner(verbosity=2 if verbose else 1)
    result = runner.run(suite)

    print()
    print("=" * 60)
    total = result.testsRun
    bad = len(result.failures) + len(result.errors)
    skipped = len(getattr(result, "skipped", []))

    # **`unexpectedSuccesses` 必须算失败**（RT / A4，2026-11-29）。
    #
    # `@unittest.expectedFailure` 标的是「这个用例**应该**失败」。
    # 如果它**通过了**，说明「那个 bug 已经被修掉了」——
    # 那是一条**该删掉的标记**，不是好消息：
    #
    #   · 标记留着 -> 以后这个 bug **复发也不会红**（预期失败嘛）
    #   · 于是这一条就成了「静默的失效防护」
    #
    # `unittest` 把它单列在 `result.unexpectedSuccesses` 里，
    # **既不在 failures 也不在 errors** —— 所以原来 `bad` 数不到它，
    # 测试会一路绿着报「全部通过」。
    _unexpected = len(getattr(result, "unexpectedSuccesses", []))
    bad += _unexpected

    # **全 skip 不等于通过**（BUG-046）。
    #
    # 原来只看 failures/errors —— 如果每个用例都被 skip（缺依赖、
    # 平台不匹配、环境变量没设），testsRun 照样是 N、failures 是 0，
    # 于是打印「✔ 全部通过：N 个用例」并返回 0。
    # **一整套测试被静默跳过，看日志完全看不出来。**
    if total > 0 and skipped == total:
        print(f"✘ {total} 个用例全部被 skip —— 这不是通过")
        print("   检查 skip 条件（依赖/平台/环境变量）")
        print("=" * 60)
        return 2

    if skipped:
        print(f"（其中 {skipped} 个被 skip）")

    if bad == 0:
        print(f"✔ 全部通过：{total - skipped} 个用例"
              + (f"（另有 {skipped} 个 skip）" if skipped else ""))
        print("=" * 60)
        return 0
    print(f"✘ {total} 个用例里 {bad} 个失败")
    print("=" * 60)
    return 1


if __name__ == "__main__":
    sys.exit(main())
