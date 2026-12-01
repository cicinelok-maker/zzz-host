"""给 `zzz_daily` 的步骤表加一条「key 必须唯一」的守卫。

## 为什么（2026-12-01 修的真 bug）

`main()` 里有一张步骤表：

```python
steps = [
    ("角色等级", "level",    [...]),
    ("音擎养成", "wengine",  [...]),
    ("材料转化", "skill",    [...]),   # <- 借了 skill
    ("技能升级", "skill",    [...]),   # <- 原主
    ("核心技",   "core",     [...]),
    ...
]
for label, key, cmd, timeout in steps:
    if key in skip:
        continue
```

**两步共用 `"skill"`** —— 于是 `--skip skill` 把「材料转化」和「技能升级」
**一起跳过**。两个不相干的步骤共用一个键，`--skip` 就没法单独控制任何一个。

**用户实测的后果**：想「今天不刷技能，只转化材料」是做不到的。

## 这条测试守什么

**不是「当前表里有什么」**（那会随功能增加而过时），
**而是「key 不许重复」这个不变量。**

谁以后加步骤时复制粘贴忘了改 key，这里会红。
"""
import ast
import pathlib
import sys
import unittest

_ROOT = pathlib.Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(_ROOT / "tools"))


class TestDailyStepKeysAreUnique(unittest.TestCase):
    """`zzz_daily` 的步骤表里，每个 key 只能用一次。"""

    def _steps_literal(self):
        """从源码里把 `steps = [...]` 那个列表字面量解出来（不执行它）。"""
        src = (_ROOT / "tools" / "zzz_daily.py").read_text(encoding="utf-8")
        tree = ast.parse(src)
        for node in ast.walk(tree):
            if not isinstance(node, ast.Assign):
                continue
            if not any(getattr(t, "id", "") == "steps" for t in node.targets):
                continue
            if not isinstance(node.value, ast.List):
                continue
            return node.value
        return None

    def test_steps_list_is_found(self):
        """先确认解析得到 —— 否则后面那条会在「没测到」的情况下绿。"""
        lit = self._steps_literal()
        self.assertIsNotNone(lit, "在 zzz_daily.py 里找不到 `steps = [...]`")
        self.assertGreaterEqual(len(lit.elts), 5, "步骤表少于 5 条，解析可能错了")

    def test_keys_are_unique(self):
        """**每个 key 只能用一次。** 重复会让 `--skip <key>` 跳掉两个步骤。"""
        lit = self._steps_literal()
        self.assertIsNotNone(lit)

        keys = []
        for el in lit.elts:
            # 每条是 (label, key, cmd, timeout) 四元组
            if not isinstance(el, ast.Tuple) or len(el.elts) < 2:
                continue
            k = el.elts[1]
            if isinstance(k, ast.Constant) and isinstance(k.value, str):
                keys.append(k.value)

        self.assertGreaterEqual(len(keys), 5, "解出来的 key 太少，解析可能错了")

        dup = sorted({k for k in keys if keys.count(k) > 1})
        self.assertEqual(
            dup, [],
            f"这些 key 重复了：{dup}\n"
            f"    全部 key：{sorted(keys)}\n"
            f"    **重复会让 `--skip <key>` 一次跳掉两个步骤** —— "
            f"这是 2026-12-01 修过的真 bug（材料转化借用了 skill）。")

    def test_convert_key_exists(self):
        """「材料转化」必须有自己的 key `convert`，不许再借别人的。"""
        lit = self._steps_literal()
        self.assertIsNotNone(lit)

        pair = {}
        for el in lit.elts:
            if not isinstance(el, ast.Tuple) or len(el.elts) < 2:
                continue
            lab, k = el.elts[0], el.elts[1]
            if (isinstance(lab, ast.Constant) and isinstance(lab.value, str)
                    and isinstance(k, ast.Constant) and isinstance(k.value, str)):
                pair[lab.value] = k.value

        self.assertIn("材料转化", pair, "步骤表里没有「材料转化」")
        self.assertEqual(
            pair["材料转化"], "convert",
            "「材料转化」的 key 应该是 convert —— "
            "借 skill 会让 `--skip skill` 连同「技能升级」一起跳掉")

    def test_skip_valid_set_covers_all_keys(self):
        """`_VALID_SKIP` 必须覆盖步骤表里**可以单独跳过**的 key。

        ## 为什么不是「覆盖全部」

        步骤表里有一个 key **故意**不进 `_VALID_SKIP`：`core_read`。

        「核心技读取」是「核心技」的**子步骤**（升完再读一次，把 A~F 写进
        `state/core_status_<agent>.json`）—— **它不该能单独跳过**：
        只升级不读，状态文件就停在旧值，而 `zzz_daily` 的缺口分析会拿旧数据算。

        **所以下面这个白名单是「设计决定」，不是「待办」。**
        往这里加东西之前先问：这一步能不能脱离它的主步骤单独存在？

        后果（如果不覆盖）：`--skip <那个key>` 会被校验当成「认不出的键」
        直接 exit 9，而用户看步骤表时明明能看到那一步。
        """
        #: **故意**不可单独跳过的 key -> 它属于哪个主步骤
        NOT_INDEPENDENT = {
            "core_read": "core",   # 读完才能让状态文件跟上；单独跳过会让缺口分析用旧数据
        }

        import re
        src = (_ROOT / "tools" / "zzz_daily.py").read_text(encoding="utf-8")
        m = re.search(r"_VALID_SKIP\s*=\s*\{([^}]*)\}", src)
        self.assertIsNotNone(m, "找不到 _VALID_SKIP 的定义")
        valid = set(re.findall(r'"([a-z_]+)"', m.group(1)))

        lit = self._steps_literal()
        self.assertIsNotNone(lit)
        keys = set()
        for el in lit.elts:
            if isinstance(el, ast.Tuple) and len(el.elts) >= 2:
                k = el.elts[1]
                if isinstance(k, ast.Constant) and isinstance(k.value, str):
                    keys.add(k.value)

        missing = keys - valid - set(NOT_INDEPENDENT)
        self.assertEqual(
            missing, set(),
            f"步骤表里有这些 key，但 `_VALID_SKIP` 没收录：{sorted(missing)}\n"
            f"    要么把它加进 `_VALID_SKIP`（能单独跳过），\n"
            f"    要么加进这里的 `NOT_INDEPENDENT` 并写清它属于哪个主步骤。")

        # 白名单里写的东西必须真的还在步骤表里 —— 防止它变成僵尸条目
        stale = {k for k in NOT_INDEPENDENT if k not in keys}
        self.assertEqual(
            stale, set(),
            f"NOT_INDEPENDENT 里这些 key 步骤表里已经没有了：{sorted(stale)}\n"
            f"    删掉它们，别留僵尸条目。")


if __name__ == "__main__":
    unittest.main(verbosity=2)
