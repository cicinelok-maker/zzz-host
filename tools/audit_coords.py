"""审计坐标/阈值在多处重复定义的情况（冲突源）。"""
from core.audit_util import should_scan  # BUG-122：样本库不是生产代码
import pathlib
import re
from collections import defaultdict
import enc  # noqa: E402,F401  —— 修控制台编码（BUG-111）

BASE = pathlib.Path(__file__).resolve().parent.parent
files = [f for f in (sorted((BASE / "tools").glob("*.py"))
                      + sorted((BASE / "tools" / "core").glob("*.py")))
         if should_scan(f)]

# 1) 区域常量
REGIONS = defaultdict(list)
for f in files:
    s = f.read_text(encoding="utf-8", errors="replace")
    for m in re.finditer(r"^(\w*R_[A-Z_]+)\s*=\s*\(([^)]+)\)", s, re.M):
        REGIONS[m.group(1)].append((f.name, m.group(2).strip()))

# **同名区域常量值不同，不一定是 bug**（BUG-117）。
#
# 不同工具在不同的**面板**上取区域 —— `R_DETAIL` 在装备页、音擎详情、
# 技能详情里本来就是三块不同的地方。所以下面这 5 个是**已知的、正常的**。
#
# 但「已知 5 个」和「无脑放过」是两件事：
# 这份白名单让**新出现的**同名不同值直接报红（退出码 1），
# 逼写代码的人当场决定「这是另一个面板，加进白名单」还是「我复制错了」。
KNOWN_REGION_VARIANTS = {
    "R_BOTTOM": "各工具底部按钮区不同（装备页 / 调律页 / 强化面板）",
    "R_DETAIL": "各界面详情区不同（装备页 / 音擎详情 / 技能详情）",
    "R_GRID": "各网格区不同（代理人列表 / 特训网格 / 驱动盘仓库）",
    "R_PANEL": "各面板区不同（音擎推荐 / 驱动盘定制 / 强化）",
    "R_TOP": "各界面顶栏不同（标题 / 计数 / 分页）",
}

print("=" * 74)
print("一、同名区域常量在不同文件里的值")
print("=" * 74)
conflict = 0
for name, rows in sorted(REGIONS.items()):
    vals = {v for _, v in rows}
    if len(rows) > 1:
        flag = "  ⚠ 值不一致" if len(vals) > 1 else ""
        if len(vals) > 1:
            conflict += 1
        print(f"\n{name}{flag}")
        for fn, v in rows:
            print(f"    {fn:<28} {v}")
# **不在白名单里的才算真问题**
import sys as _sys
_unexpected = [nm for nm in REGIONS
               if len({v for _, v in REGIONS[nm]}) > 1
               and nm not in KNOWN_REGION_VARIANTS]
print(f"\n→ 同名但值不一致的常量：{conflict} 个"
      f"（其中 {len(KNOWN_REGION_VARIANTS)} 个是已知的不同面板）")
if _unexpected:
    print(f"  ✘ **新出现的**不一致（不在白名单里）：{sorted(_unexpected)}")
    print(f"     要么它们在别的面板上、加进 KNOWN_REGION_VARIANTS 并写清，")
    print(f"     要么就是复制粘贴时改漏了。")

# 2) 阈值常量
print()
print("=" * 74)
print("二、阈值常量")
print("=" * 74)
THRESH = defaultdict(list)
for f in files:
    s = f.read_text(encoding="utf-8", errors="replace")
    for m in re.finditer(r"^([A-Z][A-Z_]{2,})\s*=\s*([\d.]+)", s, re.M):
        THRESH[m.group(1)].append((f.name, m.group(2)))
for name, rows in sorted(THRESH.items()):
    if len(rows) > 1:
        vals = {v for _, v in rows}
        flag = "  ⚠ 不一致" if len(vals) > 1 else ""
        print(f"\n{name}{flag}")
        for fn, v in rows:
            print(f"    {fn:<28} {v}")

# 3) 硬编码坐标（直接写死的 xy=）
print()
print("=" * 74)
print("三、直接写死的关键坐标（应按用途归类）")
print("=" * 74)
DUPES = defaultdict(list)
for f in files:
    s = f.read_text(encoding="utf-8", errors="replace")
    for m in re.finditer(r"\((\d{3,4}),\s*(\d{2,4})\)", s):
        xy = f"({m.group(1)},{m.group(2)})"
        if f.name not in DUPES[xy]:
            DUPES[xy].append(f.name)
hot = [(k, v) for k, v in DUPES.items() if len(v) >= 3]
hot.sort(key=lambda x: -len(x[1]))
for xy, names in hot[:12]:
    print(f"  {xy:<12} 出现在 {len(names)} 个文件：{', '.join(names[:5])}")

# **有问题就返回非 0**（BUG-117，和 BUG-043 同一族）。
# 原来这个脚本从头到尾没有一处 `sys.exit` —— 打印了 5 处冲突，
# 退出码还是 0，于是任何按退出码判的调用方都以为「一切正常」。
_sys.exit(1 if _unexpected else 0)
