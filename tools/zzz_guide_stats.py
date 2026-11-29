"""读养成指南「属性&等级」页 —— 每个关键属性的「当前 → 目标」进度条。

## 这一页为什么最有用（截图看出来的）

```
属性&等级
  穿透率        17.3% →  70.4%   ★★★
  能量自动回复   1.2  →   2.1    ★★★
  异常精通      92    →  155     ★★★

驱动盘
  当前装备驱动盘：尚未装备驱动盘
```

**这是整份养成指南里最可执行的一页** —— 它把「还差多少」量化成了数字：

· 当前值、目标值都在
· 星级表示这个属性的重要程度（★★★ = 核心）
· 右边的「当前装备驱动盘」顺便告诉你有没有装盘

之前我只用了「养成材料计算」那一个子页（算材料），
**完全没用到这一页 —— 而它直接给出「属性差多少」，比材料更接近目标。**

## 读取布局（实测）

每行是：`属性名` + `当前值(蓝色)` + `目标值(白/灰)` + `星级`
· 属性名 x ≈ 490
· 当前值 x ≈ 640，蓝色进度条的左端
· 目标值 x ≈ 800
· 星级 x ≈ 870

按 y 聚类成行，每行取「最左的中文」「两个数值」。
"""
from __future__ import annotations
from core import atomic as _aw

import re
import sys
from pathlib import Path
from core.cli import Parser as _Parser  # noqa: E402  —— 参数错误 exit 9（BUG-220）

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

BASE = HERE.parent

# 左竖排标签的位置（实测）
TAB_REGION = (150, 180, 420, 760)


def open_tab(ui, name: str) -> bool:
    """点左边的标签。"""
    import time
    vs, inp = ui.vs, ui.inp
    vs.frame(force=True)
    hit = vs.find(name, TAB_REGION)
    if not hit:
        return False
    inp.move(hit["cx"], hit["cy"])
    time.sleep(0.25)
    inp.click(hit["cx"], hit["cy"], wait=2.2)
    try:
        vs.wait_still(quiet=0.5, timeout=3.0)
    except Exception:
        time.sleep(0.4)
    vs.frame(force=True)
    return True


def read_stat_gaps(ui) -> list[dict]:
    """读「属性&等级」页的属性进度条。

    Returns `[{"属性": "穿透率", "当前": "17.3%", "目标": "70.4%"}, ...]`
    """
    vs = ui.vs
    vs.frame(force=True)
    items = vs.items((420, 180, 1500, 420))

    def t(it):
        return (it.get("text") or "").strip()

    def cx(it):
        return int(it.get("cx") or 0)

    def cy(it):
        return int(it.get("cy") or 0)

    # **用「属性名列」做行锚点，不靠 y 容差聚类。**
    #
    # 踩过：`能量自动回复 1.2 → 2.1` 那一行和上一行的 y 差在 20px 内，
    # 被合并成一行，于是那条属性丢了。
    #
    # 现在先找出所有「纯中文 2~8 字、不含『属性』」的条目当行首，
    # 再按 x 取同一行的数值。
    NUM = re.compile(r"^[\d.]+%?$")
    out = []
    anchors = [it for it in items
               if re.fullmatch(r"[\u4e00-\u9fa5]{2,8}", t(it))
               and "属性" not in t(it)
               and cx(it) < 700]
    for a in sorted(anchors, key=cy):
        ay, ax = cy(a), cx(a)
        # **同一行的数值：先找「最近的一行」，再在那行里取**（BUG-011，2026-11-29）。
        #
        # 原来是 `abs(cy(x) - ay) <= 30` —— 而**相邻两行的 y 差只有 ~20px**
        # （上面那段注释自己写着：「能量自动回复 那一行和上一行的 y 差在 20px 内」）。
        #
        # **±30px 的窗口比一行还高** -> 会把**上一行**的数值也收进来 ->
        # 「当前」和「目标」分别来自两行 -> 进度算出来是错的。
        #
        # 现在分两步：
        #   1 找离锚点最近的那些数值（`near`）
        #   2 只在 `near ± 6px` 里取 —— 半个行高，跨不到邻行
        cands = [(cy(x), cx(x), t(x)) for x in items
                 if cx(x) > ax + 40 and NUM.fullmatch(t(x))]
        if not cands:
            continue                      # 这一行没有数值（不是属性行）
        near = min(abs(y - ay) for y, _, _ in cands)
        if near > 14:
            # 最近的数值都在 14px 之外 —— 说明这不是「属性 + 数值」的一行
            continue
        nums = sorted((x, tt) for y, x, tt in cands if abs(y - ay) <= near + 6)
        vals = [v for _, v in nums]
        ent = {"属性": t(a)}
        if len(vals) >= 2:
            ent["当前"], ent["目标"] = vals[0], vals[1]
        elif len(vals) == 1:
            # **只有一个数时不许猜它是哪个**（BUG-012，2026-11-29）。
            #
            # 原来 `当前 = vals[0], 目标 = ""` —— 而**下游算进度会把目标当
            # 已达成**（差 0）。如果漏读的正好是「当前」，那就成了
            # 「这个属性已经满了」——**和事实相反**。
            #
            # 现在：值照存，但**标出来「缺一个」**，让下游知道不能当完整数据。
            ent["当前"], ent["目标"] = vals[0], ""
            ent["_不完整"] = "只有一个数值，分不清是当前还是目标"
        else:
            continue
        out.append(ent)
    return out


def read_disc_equipped(ui) -> str:
    """读「当前装备驱动盘」那一块的状态。

    实测：没装盘时显示「尚未装备驱动盘」。
    """
    vs = ui.vs
    vs.frame(force=True)
    txt = vs.text((900, 420, 1600, 1080))
    if "尚未装备驱动盘" in txt:
        return "尚未装备驱动盘"
    if "当前装备驱动盘" in txt:
        return "有装备（具体盘面要另读）"
    return ""


def read_wengine(ui) -> dict:
    """读「音擎」节。

    实测布局：
    ```
    当前音擎
      ✓ 啜泣摇篮 Lv.20
        基础属性  基础攻击力 +231
        高级属性  穿透率 +12.5%
    音擎推荐
      [啜泣摇篮 推荐1]   [时光切片 推荐2]
      • 建议将音擎提升至Lv.60
    ```
    """
    vs = ui.vs
    vs.frame(force=True)
    out: dict = {"当前": "", "等级": "", "推荐": [], "建议": ""}

    import re
    txt = vs.text((430, 100, 1650, 1080))

    # 「建议将音擎提升至Lv.60」
    m = re.search(r"建议将音擎提升至\s*(Lv\.\d+)", txt)
    if m:
        out["建议"] = f"提升至 {m.group(1)}"

    # 当前音擎名 + 等级
    for it in vs.items((430, 150, 1650, 600)):
        s_ = (it.get("text") or "").strip()
        mm = re.fullmatch(r"(Lv\.\d+)", s_)
        if mm and not out["等级"]:
            out["等级"] = mm.group(1)

    # 推荐1/推荐2
    for it in vs.items((430, 150, 1650, 900)):
        s_ = (it.get("text") or "").strip()
        if s_.startswith("推荐"):
            out["推荐"].append(s_)

    return out


def main() -> int:
    # **先解析参数，再碰任何东西**（安全闸）。
    #
    # 原来这个工具**没有 argparse** —— 命令行传 `--help` 会被完全无视，
    # 然后它照常往下走：`Vision()` → `Input()` → `ui.start()` → 开始点游戏。
    # 也就是说「我只是想看看帮助」会变成「它动我的号」。
    #
    # 更糟的是它自己的重试循环：打开养成指南 → 某步失败 →
    # `reset_to_world()` 按 ESC 关掉 → 再来一遍。看起来就是
    # 「一直点开又关上」，而且只有 Alt+F4 游戏才能停。
    #
    # 现在：`argparse` 放在**第一行**，`--help` 在这里就退出，
    # 下面的 `Vision()/Input()/Ui()` 一行都不会执行。
    import argparse as _argparse
    _Parser(
        description="读养成指南的属性&等级页（**会点游戏**，加 --help 只看说明，不会动）"
    ).parse_args()

    import json
    from core import Vision, Input, Ui, anchors
    import zzz_guide

    vs, inp = Vision(), Input()
    ui = Ui(vs, inp)
    ui.start()

    for _ in range(4):
        inp.key("esc", wait=1.4)
        vs.frame(force=True)
        if anchors.describe(vs) == "世界":
            break
    if not zzz_guide.open_guide(ui):
        print("进不去养成指南")
        # **4 = 到不了目标界面**，不是 3（选不中角色）（BUG-018，2026-11-29）。
        #
        # 这两个码处理方式**相反**：
        #   3 选不中角色 -> 换个角色名再试（有用）
        #   4 到不了界面 -> 换名字没用，得看路径/界面（重试一万次也没用）
        #
        # 原来报 3，自动化会去**换角色名重试** —— 方向完全错。
        return 4

    if not open_tab(ui, "属性&等级"):
        print("找不到「属性&等级」标签")
        return 4

    gaps = read_stat_gaps(ui)
    discs = read_disc_equipped(ui)

    print(f"角色：{zzz_guide.current_agent(ui) or '?'}")
    print()
    print("属性缺口：")
    for g in gaps:
        print(f"  {g['属性']:<10} {g['当前']:>8} → {g['目标']:>8}")
    print()
    print(f"驱动盘：{discs or '?'}")

    out = BASE / "state" / "guide_stats.json"
    # **一个属性都没读到就别写**（BUG-013，2026-11-29）。
    #
    # 原来无条件 `write_json(...)` —— 页面没切过去 / 还在加载 / OCR 空转，
    # 都会写一个 `{"属性": []}` **把上一次的好数据覆盖掉**。
    #
    # 而 `open_tab()` 找到文字点一下就 `return True`，**不验证页面真的切了** ——
    # 所以「没切过去」是常态，不是意外。
    if not gaps:
        print()
        print("  ✘ **一个属性都没读到** —— 不写盘（会覆盖上一次的好数据）")
        print("     可能原因：页面没切到「属性&等级」/ 还在加载 / 认错了区域")
        print(f"     `{out.name}` 保持原样，没有被动过。")
        return 8                      # 8 = 读不到数据
    out.parent.mkdir(parents=True, exist_ok=True)
    _aw.write_json(out, {"角色": zzz_guide.current_agent(ui),
                               "属性": gaps, "驱动盘": discs})
    _n_incomplete = sum(1 for g in gaps if g.get("_不完整"))
    if _n_incomplete:
        print(f"\n  ⚠ 有 {_n_incomplete} 行只有一个数值（分不清当前/目标）"
              f"—— 已在 JSON 里标 `_不完整`")
    print(f"\n已写入 {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
