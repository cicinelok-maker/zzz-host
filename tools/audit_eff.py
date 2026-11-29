"""逐行审计所有「算有效值」的代码，确认口径统一。"""
from core.audit_util import should_scan  # BUG-122：样本库不是生产代码
import pathlib
import re
import enc  # noqa: E402,F401  —— 修控制台编码（BUG-111）

BASE = pathlib.Path(__file__).resolve().parent.parent
files = [f for f in (sorted((BASE / "tools").glob("*.py"))
                      + sorted((BASE / "tools" / "core").glob("*.py")))
         if should_scan(f)]

print("所有涉及 eff 累加的行：")
print("-" * 76)
by_file = {}
for f in files:
    s = f.read_text(encoding="utf-8", errors="replace")
    for i, line in enumerate(s.splitlines(), 1):
        if re.search(r"eff\s*\+=", line) or "sum(" in line and "eff" in line:
            by_file.setdefault(f.name, []).append((i, line.strip()))

# ======================================================================
# **判据一：同一段 `eff +=` 表达式**不许出现在两个文件里**（BUG-132，2026-11-30）
# ======================================================================
#
# 原来这里只判「有没有写 `1 +`」—— 而**真问题是同一公式被抄了两份**：
# `core/disc_cfg.py` 和 `zzz_disc_train.py` 各写一遍，**改一处忘一处**。
#
# 而这个脚本最「强硬」的一句话是
#     `print("  → 以上需要人工确认")`
# —— **exit 0**。于是「审计跑过了」被当成「没问题」。
#
# 现在：按**归一化后的表达式**分组，同一表达式出现在 **>=2 个文件** 就是重复。
import collections as _col
import sys as _sys

_exprs = _col.defaultdict(list)          # 归一化表达式 -> [(文件, 行号)]
for f in files:
    for i, line in enumerate(
            f.read_text(encoding="utf-8", errors="replace").splitlines(), 1):
        m = re.search(r"eff\s*\+=\s*(.+)$", line.split("#")[0].strip())
        if not m:
            continue
        # 归一化：去空白、统一引号、去可变名字
        e = re.sub(r"\s+", "", m.group(1))
        e = re.sub(r"[\"']", "", e)
        _exprs[e].append((f.name, i))

_dups = {e: where for e, where in _exprs.items() if len({w[0] for w in where}) >= 2}

print()
print("=" * 76)
print("判据一：同一段 eff 累加表达式出现在多个文件里？")
print("=" * 76)
if _dups:
    for e, where in sorted(_dups.items()):
        print(f"  ✘ 重复表达式：{e[:60]}")
        for name, ln in where:
            print(f"      {name}:{ln}")
    print()
    print(f"  **{len(_dups)} 段表达式被抄到了多个文件** —— 改一处会忘另一处。")
    print("  正确做法：抽成 `core/` 里的一个函数，两边都调它。")
else:
    print(f"  ✔ 没有重复（扫了 {len(_exprs)} 段不同的表达式）")

# ======================================================================
# 判据二（保留）：`eff +=` 里要带 `1 +`（存在 1 分）
# ======================================================================
ok, bad = 0, 0
for name, rows in sorted(by_file.items()):
    for i, line in rows:
        good = bool(re.search(r"\b1\s*\+", line)) or "+= 0" in line
        if good:
            ok += 1
        else:
            bad += 1

print()
print("=" * 76)
print("判据二：eff 累加里有没有 `1 +`（存在 1 分）")
print("=" * 76)
print(f"  带 1+ 的：{ok} 处　　不带的：{bad} 处")
if bad:
    print()
    print("  需要人工确认的（可能不是有效值计算，也可能是漏改）：")
    for name, rows in sorted(by_file.items()):
        for i, line in rows:
            if not (re.search(r"\b1\s*\+", line) or "+= 0" in line):
                print(f"    {name}:{i}  {line[:80]}")

# ======================================================================
# **判据一不过就 exit 1** —— 这是原来最缺的一步
# ======================================================================
if _dups:
    print()
    print("✘ 有重复表达式 —— 审计不通过（exit 1）")
    _sys.exit(1)
