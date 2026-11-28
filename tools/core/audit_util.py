"""审计工具的**统一排除规则**（BUG-122 的收尾）。

## 问题

`tools/` 下有一堆扫描器会 `glob("*.py")` 然后按规则找问题。
但 `tools/` 里还有三类文件**不是生产代码**：

    audit_*.py     审计工具自己（它们**故意**包含坏模式，比如正则）
    selftest_*.py  审计工具的**样本库**（里面全是故意写坏的例子）
    _*.py          已归档 / 内部helper

把样本库当生产代码扫，会报出一堆「这行有问题」——
**而那一行正是为了让审计抓到才写进去的**。

## 现状（2026-11-29 实测）

`audit_hardcode` / `audit_generic` / `audit_agent_ready` **已经**各自排除了；
`audit_conflict` / `audit_coords` / `audit_eff` / `audit_fresh` **没排除**，
但实测它们**没有**从 `selftest_audit.py` 报出东西 ——
因为那个文件里现在**没有**符合它们规则的样本
（`time.sleep` 0 处、硬编码路径 0 处）。

**所以这是个「暂时没炸」的隐患**：谁往样本库里加一条
`time.sleep(1)`，某个扫描器就会开始报「生产代码里有固定 sleep」。

## 这个模块解决什么

给一个 `should_scan(path)`，**一处定义、各处引用**。
再加一条测试：**任何 `glob("*.py")` 的 `audit_*.py` 都必须用到它**
（或有一个等价的排除）—— 否则新写的扫描器会忘了这件事。

**规则能被忘掉，测试不能。**
"""
from __future__ import annotations

import pathlib

#: 这些**文件名前缀**不是生产代码。
SKIP_STEM_PREFIXES = ("audit_", "selftest_", "_")

#: 这些**目录名**不是生产代码。
SKIP_DIR_NAMES = {"_legacy", "tests", "__pycache__", ".git", "od_test", "state"}


def should_scan(path) -> bool:
    """`path` 该不该被「找生产代码问题」的扫描器读。

    >>> should_scan("tools/zzz_daily.py")
    True
    >>> should_scan("tools/selftest_audit.py")
    False
    >>> should_scan("tools/audit_patterns.py")
    False
    """
    p = pathlib.Path(path)
    if p.stem.startswith(SKIP_STEM_PREFIXES):
        return False
    if any(part in SKIP_DIR_NAMES for part in p.parts):
        return False
    return True
