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

import re
import unicodedata


#: ANSI 转义序列（颜色等）—— **不占任何列**（BUG-063）。
_ANSI = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")

#: `east_asian_width` 的 `A`（ambiguous）在**中日韩环境**里算双宽的那些区段。
#:
#: `A` 类**同时包含**两种字符（BUG-062，2026-11-30）：
#:   · 拉丁字母带重音：`é` / `ñ`      -> 在哪都是**一列**
#:   · 中日韩标点：`·` / `「」` / `、` -> 在**中日韩环境**里是**两列**
#:
#: 原来一律当双宽 -> `disp_width("é")` = 2（错），
#: 改成一律当窄   -> 表格里 `星徽·比利` 会歪。
#:
#: 所以按**区段**判：落在这些范围里才算双宽。
_WIDE_AMBIGUOUS = (
    # **`·` 就是 0x00B7**（2026-11-30 补）—— 角色名 `星徽·比利` 用的是它。
    # 我第一次漏了这条，还在注释里写「0x00B7 不在内」，结果测试直接抓出来。
    (0x00B7, 0x00B7),    # · 间隔号
    (0x2010, 0x2027),    # 破折号 / 引号
    (0x2030, 0x205E),    # 千分号 / 各种标点
    (0x2500, 0x257F),    # 制表符（进度条的 ─）
    (0x25A0, 0x25FF),    # 几何图形（进度条的 █ ░）
    (0x1100, 0x115F),    # 韩文字母
    (0x2E80, 0x303E),    # CJK 部首 / 标点
    (0x3041, 0x33FF),    # 假名 / CJK 兼容
    (0x3400, 0x4DBF),    # CJK 扩展 A
    (0x4E00, 0x9FFF),    # CJK 基本区
    (0xA000, 0xA4CF),    # 彝文
    (0xAC00, 0xD7A3),    # 韩文音节
    (0xF900, 0xFAFF),    # CJK 兼容表意
    (0xFE30, 0xFE6F),    # CJK 兼容形式
    (0xFF00, 0xFF60),    # 全角形式
    (0xFFE0, 0xFFE6),    # 全角符号
    (0x20000, 0x3FFFD),  # CJK 扩展 B+
)


def _is_wide_ambiguous(ch: str) -> bool:
    o = ord(ch)
    return any(lo <= o <= hi for lo, hi in _WIDE_AMBIGUOUS)


def disp_width(s: str) -> int:
    """这个字符串在等宽终端里占几列。

    ## 三条规则（BUG-062 / 063，2026-11-30）

    1. **ANSI 转义序列不占列** —— `\x1b[31m红\x1b[0m` 是 2 列，不是 11
    2. **组合字符不占列** —— `e\u0301`（e + 组合重音）是 1 列，不是 3
    3. **`A`（ambiguous）按区段判** —— `é` 是 1 列、`·` 是 2 列

    第 3 条是最麻烦的：`east_asian_width` 把 `é` 和 `·` **都归成 `A`**，
    而它们该占的列数**不同**（拉丁字母 vs 中日韩标点）。
    一刀切成 1 或 2 都会错一半。
    """
    s = _ANSI.sub("", str(s))
    n = 0
    for ch in s:
        # 组合字符（重音、变音符）叠在前一个字符上，**不额外占列**
        if unicodedata.combining(ch):
            continue
        w = unicodedata.east_asian_width(ch)
        if w in ("W", "F"):
            n += 2
        elif w == "A":
            n += 2 if _is_wide_ambiguous(ch) else 1
        else:
            n += 1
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
    # **列数取表头和数据里最多的那个**（BUG-064，2026-11-30）。
    #
    # 原来 `n = len(headers)` —— 数据行比表头多出来的列**被静默丢掉**：
    #
    #     render(["角色"], [["佩洛伊斯", "60"]])   ->  只显示「角色」那一列
    #
    # 「静默丢掉」在表格里是最坏的一种：读的人以为**那就是全部数据**。
    # 表头不够就**补空表头**（下面会打出来），数据一列都不能少。
    _ncol = max([len(headers)] + [len(r) for r in rows]) if rows else len(headers)
    if _ncol > len(headers):
        headers = headers + [""] * (_ncol - len(headers))
    n = _ncol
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
