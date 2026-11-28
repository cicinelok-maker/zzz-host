"""按 OCR 定位可点元素，代替写死坐标。

## 为什么

同一批坐标在不同上下文里会漂：
    技能格标签实测在 1007/1181/1353/1527/1699，我写死的是 984/1158/...
    （偏 23px，格子宽所以点中了，但这是运气不是正确）

凡是 OCR 能读到的元素，就不该写死坐标。

## 提供的能力

    find_above(vs, text, dy)       某个文字上方 dy 像素的元素中心
    find_all_above(vs, pred, dy)   批量版，按 x 排序
    skill_cells(vs)                技能页五个格子（按「xx12」标签推）
    core_nodes(vs)                 核心技 A~F 六个圈
    tune_ring(vs)                  调律定向的六个分区

找不到时返回 None / 空，调用方自己决定是退回坐标还是报错。
"""
from __future__ import annotations

import re

# 代理人技能页：底部五个格子，标签形如「1012」（OCR 把「10 12」粘起来）
R_SKILL_ROW = (900, 690, 1800, 800)

# 技能行的「当前/上限」编号（1012 = 当前 10 / 上限 12）。
# **这是「我在技能页」的正向唯一证据**（RT-05）—— 底部「技能」标签
# 三个 tab 上都有，靠它判会抢注。
# 锚点和 `skill_cells()` **共用这一个**，别写两份。
SKILL_LEVEL_PAT = r"\d{2}12"
SKILL_LABEL_DY = -58          # 格子图标中心相对标签

# 核心技 A~F
R_CORE = (950, 180, 1750, 560)
CORE_LABEL_DY = 0             # 字母本身就在圈中央

# **`R_RING` 也删了**（BUG-107）：它只被 `tune_ring()` 用，
# 那个函数同样零调用，一起删掉了。环的坐标在 `core/slots.py`。






# 技能格的标准 x（1920x1080 标定），用来把 OCR 读到的格子归位
SKILL_SLOTS_X = [984, 1158, 1332, 1503, 1679]

def skill_cells(vs) -> list[tuple[int, int]]:
    """技能页五个格子。

    标签是「当前/上限」粘在一起的形式（1012、0812、0612），
    所以按 `SKILL_LEVEL_PAT`（`当前/上限` 四位数）匹配，取前五个，按 x 排序。
    """
    vs.frame(force=True)
    cells = []
    for it in vs.items(R_SKILL_ROW):
        if re.fullmatch(SKILL_LEVEL_PAT, it["text"].strip()):
            cells.append((it["cx"], it["cy"] + SKILL_LABEL_DY))
    cells.sort()

    # **按 x 就近归到「第几格」，不要靠列表下标**（BUG-94）。
    #
    # 原来直接返回 `cells[:5]` —— 少读一格就整体错位：
    # 读到 4 个时，下标 2（第 3 格）拿到的是第 3 个**被认出的**格子，
    # 而它可能其实是第 4 格。
    #
    # 现在用「离标准槽位 x 最近」来定身份，少读格子也不会串位。
    slots_x = SKILL_SLOTS_X
    if not slots_x:
        return cells[:5]
    by_slot: dict[int, tuple[int, int]] = {}
    for cx, cy in cells:
        k = min(range(len(slots_x)), key=lambda i: abs(slots_x[i] - cx))
        by_slot.setdefault(k + 1, (cx, cy))
    # 按槽位号顺序返回（保持和以前一样的「列表」形状，但没有错位风险）
    return [by_slot[k] for k in sorted(by_slot)]


def core_nodes(vs) -> dict[str, tuple[int, int]]:
    """核心技 A~F 六个圈。

    圈里印着字母 A~F，OCR 能读到（虽然常被过滤成单字符）。
    读不到就返回空，调用方退回坐标。
    """
    vs.frame(force=True)
    out = {}
    for it in vs.items(R_CORE):
        t = it["text"].strip()
        if re.fullmatch(r"[ABCDEF]", t):
            out[t] = (it["cx"], it["cy"] + CORE_LABEL_DY)
    return out


# **这四个函数删掉了**（BUG-107）：
#     find_above / find_all_above / tune_ring / click_first
#
# 实测**零外部调用**。而 `click_first` 还和 `core/click.py` 里的同名函数
# **意思不一样** —— 有人按名字找过来会用错。
#
# 留着死代码的害处不是「占地方」，是**让人以为它是能用的入口**。
