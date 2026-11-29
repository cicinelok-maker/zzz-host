"""按**显示宽度**对齐的中文表格小工具（BUG-155）。

## 病

`f"{'角色':<8}"` 是按**字符数**补空格 —— 而中文是**两列宽**。
于是 `'角色'`（2 字符 = 4 列）补到 8 字符 = **16 列**，
而 `'认证章'`（3 字符 = 6 列）补到 6 字符 = **12 列** ——
表头自己就先不对齐了，数字列跟着整体右移。

`str.ljust()` 同理。全项目有十几处这样写，而只有 `zzz_cost` 那张表会被人看。

## 做法

`unicodedata.east_asian_width()` 返回 `W`/`F`（宽）/ `A`（歧义，按宽算）——
把它们按 2 列算，其余按 1 列。
"""
from __future__ import annotations

import unicodedata


def disp_width(s: str) -> int:
    """这个字符串在等宽终端里占几列。"""
    n = 0
    for ch in str(s):
        n += 2 if unicodedata.east_asian_width(ch) in ("W", "F", "A") else 1
    return n


def pad(s, width: int, align: str = "left") -> str:
    """按**显示宽度**补到 `width` 列。

    ```
    pad("角色", 8)      -> "角色" + 4 个空格    # 4 列 + 4 = 8
    pad("abc", 8)       -> "abc" + 5 个空格
    pad("角色", 8, ">") -> 4 个空格 + "角色"
    ```

    超宽就不补（宁可挤掉也不能截断 —— 截断会丢信息）。
    """
    s = str(s)
    gap = width - disp_width(s)
    if gap <= 0:
        return s
    # 认 `>`/`right` 和 `<`/`left` 两种写法（和 f-string 的 `:>` 对齐）
    return (" " * gap + s) if align in (">", "right") else (s + " " * gap)


def row(*cells, align: str = "left") -> str:
    """`row(("角色", 8), ("等级", 4))` —— 每格是 (文本, 列宽)。"""
    return " ".join(pad(t, w, align) for t, w in cells)

def render(headers, rows, aligns=None, gap: int = 1) -> list[str]:
    """把 (表头, 数据行) 渲成对齐的文本行。

    **列宽从表头和数据一起算** —— 只按写死的宽度补是错的：
    `角色` 4 列、`佩洛伊斯` 8 列，写死 8 的话前者补到 8、后者正好 8，
    看着一样；但名字一长（`星徽·比利` = 10 列）就整列错位。

    ```
    render(["角色", "电量"], [["佩洛伊斯", 3200], ["星徽·比利", 800]])
    ```

    `aligns` 是每列的 `"<"` / `">"`，默认全左对齐。
    """
    headers = [str(h) for h in headers]
    rows = [[str(c) for c in r] for r in rows]
    n = len(headers)
    aligns = list(aligns or ["<"] * n)
    widths = []
    for i in range(n):
        cells = [headers[i]] + [r[i] for r in rows if i < len(r)]
        widths.append(max(disp_width(c) for c in cells))
    out = []
    allrows = [headers] + rows
    for ri, r in enumerate(allrows):
        parts = []
        for i in range(n):
            cell = r[i] if i < len(r) else ""
            parts.append(pad(cell, widths[i], aligns[i]))
        line = (" " * gap).join(parts)
        out.append(line.rstrip())
        if ri == 0:
            # **分隔线要按「显示宽度」画，不是字符数**（BUG-054，2026-11-29）。
            #
            # 原来 `"-" * len(" ".join(parts))` —— 而「角色 等级」是 **5 个字符**、
            # **显示宽度 13**。于是分隔线只有 9 个横线，比表头短一截，
            # 中文表头**必短**。`disp_width` 就在上面，却没用在这里。
            out.append("-" * disp_width(line))
    return out
