"""读游戏内「养成指南 → 方案概览 → 驱动盘推荐」——**官方**驱动盘推荐。

## 为什么需要它

`disc_meta.json` 里的角色配装是**手抄/推导**的，会过时：

- 「橘福福 用山大王还是震星迪斯科」这件事，我查了一圈网页才确认
- 而**游戏自己的养成指南里就写着每个角色的驱动盘推荐**

**游戏是唯一权威且永远最新的数据源。** 这个工具去读它。

## 这一版**只 dump 原始 OCR，不解析**

**为什么不做解析**：

「驱动盘推荐」那一块的排版我不知道 —— 几列、有没有套装图标、
4 件套和 2 件套是怎么放的、有没有「主词条推荐」。

**猜一版解析器写出来，读出来是垃圾还看不出是垃圾** —— 这一轮已经栽过一次
（`KNOWN-GAPS.md` 里把「我们库没记」当成「游戏里没人要」）。

**所以先 dump 原始 `(x, y, text)`，看过一次真实输出再写解析。**
这和 `zzz_status` 那片「先有真实 schema 再写解析」是同一个做法。

## 用法

```bash
python tools/zzz_guide_disc.py                  # 当前选中的角色
python tools/zzz_guide_disc.py 橘福福            # 先选角色再读
python tools/zzz_guide_disc.py 橘福福 --json     # 原始 OCR 行，JSON
```

## 退出码

```
0  读到东西
4  到不了养成指南 / 方案概览
8  一块都没读到（不是「没有推荐」，是读失败）
```
"""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import enc  # noqa: E402,F401  —— 修控制台编码（BUG-111）
import core.paths  # noqa: E402,F401  —— 缺 OneDragon 时给修复提示

from core import Input, Ui, Vision, anchors  # noqa: E402

from zzz_guide import (  # noqa: E402
    current_agent, open_guide, reset_view, select_agent,
)


#: **名字带 OVERVIEW_ 前缀** —— 全仓 `TAB_REGION` / `BODY_REGION` 别处已经在用，
#: 同名不同值会被 `TestRegionConstantCollisionsDoNotGrow` 拦（BUG-197）。
#: 「方案概览」主标签大致在哪 —— 左侧竖排三标签的最上面那个。
#: **区域给宽一点**：不猜方位，让 OCR 去找。
OVERVIEW_TAB_REGION = (250, 120, 700, 420)

#: 「驱动盘推荐」那一块在右侧。给整片右半屏 —— 同样不猜具体行高。
OVERVIEW_BODY_REGION = (620, 120, 1860, 1060)


def _click_label(vs, inp, label: str, region, wait: float = 2.0) -> bool:
    """点一个带文字的按钮/标签。**找不到就返回 False，不瞎点。**"""
    vs.frame(force=True)
    hit = vs.find(label, region)
    if not hit:
        return False
    inp.move(hit["cx"], hit["cy"])
    time.sleep(0.2)
    inp.click(hit["cx"], hit["cy"], wait=wait)
    try:
        vs.wait_still(quiet=0.4, timeout=2.5)
    except Exception:
        time.sleep(0.4)
    vs.frame(force=True)
    return True


def switch_to_overview(ui: Ui) -> bool:
    """切到「方案概览」。

    层级（`zzz_guide.switch_to_detail` 的 docstring 里记着）：

        方案概览        ← 属性&等级 / 驱动盘推荐 / 属性推荐 / 队伍 / 技能推荐
        养成材料计算     ← 需要获取的材料 / 养成材料明细
        补充建议

    **这三个是左侧竖排主标签。** 已经在方案概览上时（右侧有「属性&等级」
    这类锚点），就不再点。
    """
    vs, inp = ui.vs, ui.inp
    vs.frame(force=True)

    # 已经在方案概览 -> 右侧能看到它自己的节名
    for probe in ("属性&等级", "驱动盘推荐", "技能推荐", "属性推荐"):
        if vs.find(probe, OVERVIEW_BODY_REGION):
            print(f"  已经在「方案概览」（看到「{probe}」）")
            return True

    if not _click_label(vs, inp, "方案概览", OVERVIEW_TAB_REGION):
        print("  找不到「方案概览」主标签")
        return False

    # 点完确认一下真的切过去了
    for _ in range(6):
        vs.frame(force=True)
        for probe in ("属性&等级", "驱动盘推荐", "技能推荐"):
            if vs.find(probe, OVERVIEW_BODY_REGION):
                print(f"  切到「方案概览」了（看到「{probe}」）")
                return True
        time.sleep(0.8)
    print("  点了「方案概览」但右侧没出现它的节名")
    return False


def goto_disc_section(ui: Ui) -> bool:
    """滚到「驱动盘推荐」那一节。

    它是左侧的**跳转锚点**（`zzz_guide.current_agent` 的 docstring 写着
    「右边是一个长页面，左边那 7 个是跳转锚点」）。所以：

    1. 先滚回顶部
    2. 锚点就在视野里 -> 点它
    3. 点不到 -> 手动滚，边滚边找

    **不猜 y 坐标** —— 锚点本身是可点的文字。
    """
    vs, inp = ui.vs, ui.inp

    print("  滚回顶部…")
    reset_view(ui, verbose=False)

    # ① 锚点在视野里就点
    if _click_label(vs, inp, "驱动盘推荐", (250, 120, 700, 1000), wait=1.6):
        print("  点了左侧锚点「驱动盘推荐」")
        return True

    # ② 点不到 -> 一路往下滚，每屏找一次
    print("  锚点不在视野里，往下滚着找…")
    for k in range(12):
        vs.frame(force=True)
        if vs.find("驱动盘推荐", (250, 120, 700, 1000)):
            if _click_label(vs, inp, "驱动盘推荐", (250, 120, 700, 1000), wait=1.6):
                print(f"  滚到第 {k + 1} 屏，点了锚点")
                return True
        inp.wheel(-3, 900, 500)
        time.sleep(0.5)
    return False


def dump_body(vs) -> list:
    """把右侧那一块 OCR 成 `[(x, y, text), ...]`。

    **原样返回，不合并、不过滤** —— 这一版的价值就是「看清楚有什么」。
    只是把空行和单字符噪声去掉（那种多半是图标被读成 `·` `|`）。
    """
    vs.frame(force=True)
    rows = []
    for it in vs.items(OVERVIEW_BODY_REGION):
        t = (it.get("text") or "").strip()
        if not t or len(t) < 2:
            continue
        rows.append((int(it.get("cx") or 0), int(it.get("cy") or 0), t))
    rows.sort(key=lambda r: (r[1], r[0]))
    return rows


def main() -> int:
    from core.cli import Parser as _Parser

    ap = _Parser(
        description="读游戏内「养成指南 -> 方案概览 -> 驱动盘推荐」（官方推荐）")
    ap.add_argument("agent", nargs="?", default="",
                    help="角色名（不给就读当前选中的）")
    ap.add_argument("--json", action="store_true", help="输出原始 OCR 行 JSON")
    ap.add_argument("--out", default="", help="写到文件")
    args = ap.parse_args()

    vs, inp = Vision(), Input()
    ui = Ui(vs, inp)
    ui.start()

    print("进「养成指南」…")
    if not open_guide(ui):
        print(f"  ✘ 到不了养成指南（当前 {anchors.describe(vs)}）")
        return 4

    if args.agent:
        print(f"选角色「{args.agent}」…")
        if not select_agent(ui, args.agent):
            print("  ✘ 选不中这个角色")
            return 3
    else:
        got = current_agent(ui)
        print(f"  当前角色：{got or '读不到'}")

    print("切到「方案概览」…")
    if not switch_to_overview(ui):
        return 4

    print("找「驱动盘推荐」…")
    if not goto_disc_section(ui):
        print("  ✘ 滚了 12 屏也没找到「驱动盘推荐」这一个锚点")
        return 4

    print("读这一块…")
    rows = dump_body(vs)

    # **一块都没读到 = 读失败，不是「没有推荐」**（BUG-006 的同类）
    if not rows:
        print()
        print("  ✘ **一块都没读到** —— 这不是「没有驱动盘推荐」，是读失败")
        print("     可能原因：没真的切到方案概览 / 锚点点空了 / 区域不对")
        print("     重跑一次；连续失败就把当前截图发出来。")
        return 8

    d = {
        "角色": args.agent or current_agent(ui) or "",
        "节": "驱动盘推荐",
        "原始行": [{"x": x, "y": y, "text": t} for x, y, t in rows],
        "_说明": ("这是**原始 OCR**，没有解析。先看一次真实排版，"
                  "再决定怎么把「4 件套 / 2 件套 / 主词条」拆出来。"),
    }

    if args.json or args.out:
        s = json.dumps(d, ensure_ascii=False, indent=2)
        if args.out:
            Path(args.out).write_text(s, encoding="utf-8")
            print(f"已写入 {args.out}")
        if args.json:
            print(s)
        return 0

    print()
    print(f"角色：{d['角色'] or '?'}    读到 {len(rows)} 行原始 OCR")
    print("-" * 76)
    for x, y, t in rows:
        print(f"  ({x:>4},{y:>4})  {t}")
    print("-" * 76)
    print("**原始 OCR，未解析。** 把这段贴回来就能写解析器。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
