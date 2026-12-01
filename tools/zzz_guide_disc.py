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
（`docs/archive/KNOWN-GAPS.md` 里把「我们库没记」当成「游戏里没人要」）。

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
#:
#: **左边界 620 会切掉字**（2026-11-30 实测）：橘福福的「山大王」被读成
#: 「大王」，(642, 417) 那个 x 贴着边界。留 60px 余量 -> 560。
#: 这和 live.py 的 MIN_W / 区域边界是同一类问题：**边界挨着文字就会切字**。
OVERVIEW_BODY_REGION = (470, 120, 1880, 1060)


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


#: 同一行判定的 y 容差。**和 `zzz_guide_stats` 那次的 30px 是同一个教训** ——
#: 容差比行距大就会取到上一行。这里行距 ~57px，取 12。
ROW_DY = 12

#: 「主属性」标签右边多远开始是值。标签本身 3 个字约 60px 宽，留余量。
LABEL_DX = 60

#: **左栏的右边界**（2026-11-30 真机实测）。
#:
#: 这个界面是**左右两栏**：
#:
#: ```
#: 左栏（x 470~1250）   驱动盘推荐 / 4件套 / 2件套 / 主属性×3 / 词条推荐
#: 右栏（x 1300~1880）  属性推荐 / 音擎推荐 / 技能推荐
#: ```
#:
#: **两栏的 y 是交错的** —— 橘福福那屏：
#:
#: ```
#: (1349, 667)  音擎推荐         <- 右栏，y 比词条推荐**还小**
#: ( 951, 712)  攻击力百分比暴击率暴击伤害   <- 左栏，词条推荐的值
#: ( 602, 736)  词条推荐
#: (1430, 747)  燃狱齿轮          <- 右栏，音擎名
#: ```
#:
#: 所以**只按 y 找会串到音擎那一栏**（第一版就串了，读出来是
#: 「燃狱齿轮」「人为刀俎」—— 那是武器不是词条）。必须同时卡 x。
LEFT_COL_X = 1250


def _near(rows, y: int, tol: int = ROW_DY) -> list:
    """和 y 同一行的所有行（按 x 排序）。"""
    return sorted((r for r in rows if abs(r[1] - y) <= tol), key=lambda r: r[0])


def _right_of(row_list, x: int, dx: int = LABEL_DX) -> list:
    """同一行里、在 x 右边足够远、**而且还在左栏里**的那些，返回文字。"""
    return [t for (rx, _ry, t) in row_list
            if x + dx <= rx <= LEFT_COL_X]


def parse_recommend(rows: list) -> dict:
    """把「驱动盘推荐」的原始 OCR 拆成 4件套 / 2件套 / 主属性 / 词条推荐。

    ## 排版（2026-11-30 真机实测，三个角色一致）

    ```
    (543, 348)  驱动盘推荐          <- 左边这一列的标签，**y 会变**
    (625, 417)  山大王    (1022, 417)  激素朋克     <- y = 标签 + ~69
    (621, 451)  4件套     (1005, 451)  2件套        <- y = 标签 + ~103
    (595, 522)  主属性    (796, 522)  攻击力/暴击率  <- 之后每行 +56
    (594, 579)  主属性    (742, 578)  攻击力
    (594, 636)  主属性    (740, 635)  攻击力
    (602, 736)  词条推荐  (951, 712)  攻击力百分比暴击率暴击伤害
    ```

    **锚点用「驱动盘推荐」这个标签的 y**，不用绝对坐标 —— 不同角色这一节
    的 y 不一样（橘福福 348、佩洛伊斯/安比 311）。

    ## 为什么不用「4件套」当锚点

    因为要先知道「驱动盘推荐」在哪，才能确定下面这些行**属于这一节**
    而不是「音擎推荐」或「技能推荐」。实测「音擎推荐」在 y≈667，
    **和主属性最后一行只差 30px** —— 不卡边界会读串。
    """
    out = {"4件套": "", "2件套": "", "主属性": [], "词条推荐": [], "_锚点y": None}

    # ① 找「驱动盘推荐」标签
    anchor = next((r for r in rows if r[2].startswith("驱动盘推荐")), None)
    if anchor is None:
        return out
    ax, ay, _ = anchor
    out["_锚点y"] = ay

    # ② 「4件套」/「2件套」两个标签 —— 它们比套装名低一行
    lab4 = next((r for r in rows
                 if abs(r[1] - (ay + 103)) <= ROW_DY and r[2].strip() == "4件套"), None)
    if lab4 is None:
        # 容差放宽到「在锚点下面 80~130px 之间任意一行」
        lab4 = next((r for r in rows
                     if 80 <= r[1] - ay <= 130 and r[2].strip() == "4件套"), None)
    if lab4 is not None:
        set_y = lab4[1] - 34                      # 套装名那一行
        line = _near(rows, set_y)
        # 4 件套在左、2 件套偏右，但**两个都在左栏里**
        left = [t for (x, _y, t) in line if x < 900]
        right = [t for (x, _y, t) in line if 900 <= x <= LEFT_COL_X]
        if left:
            out["4件套"] = left[-1]
        if right:
            out["2件套"] = right[0]

    # ③ 主属性 —— 每一行一个「主属性」标签，值在它右边
    mains = sorted((r for r in rows
                    if r[2].strip() == "主属性" and 100 <= r[1] - ay <= 400),
                   key=lambda r: r[1])
    for lab in mains:
        line = _near(rows, lab[1])
        vals = _right_of(line, lab[0])
        if vals:
            out["主属性"].append(vals[0])

    # ④ 词条推荐 —— 标签以「推荐」结尾、在最下面几行、x 偏左
    last_main_y = mains[-1][1] if mains else ay
    cands = [r for r in rows
             if r[2].rstrip().endswith("推荐") and r[1] > last_main_y + 20
             and r[0] < 700 and not r[2].startswith("驱动盘推荐")]
    if cands:
        lab = min(cands, key=lambda r: r[1])
        # **OCR 的 y 会漂**（橘福福：标签 y=736、值 y=712，差 24px）——
        # 所以窗口要宽，但**必须同时卡 x**，否则会抓到右栏的音擎。
        line = _near(rows, lab[1], tol=30)
        vals = _right_of(line, lab[0])
        # **值可能是三个词粘在一起**（"攻击力百分比暴击率暴击伤害"）——
        # 不硬拆，原样留着；下游要拆再按「已知词条表」切。
        if vals:
            out["词条推荐"] = vals[0] if len(vals) == 1 else vals

    return out


def main() -> int:
    from core.cli import Parser as _Parser

    ap = _Parser(
        description="读游戏内「养成指南 -> 方案概览 -> 驱动盘推荐」（官方推荐）")
    ap.add_argument("agent", nargs="?", default="",
                    help="角色名（不给就读当前选中的）")
    ap.add_argument("--json", action="store_true", help="输出原始 OCR 行 JSON")
    ap.add_argument("--out", default="", help="写到文件")
    ap.add_argument("--raw", action="store_true",
                    help="不解析，只输出原始 OCR 行")
    ap.add_argument("--all", action="store_true",
                    help="扫角色库里的全部角色（复用同一个 Ui，比一个个跑快）")
    ap.add_argument("--limit", type=int, default=0,
                    help="--all 时最多扫几个（0 = 全部）")
    ap.add_argument("--skip", type=int, default=0,
                    help="--all 时跳过前 N 个（从头扫太慢时用）")
    ap.add_argument("--only", default="",
                    help="--all 时只跑这几个（逗号分隔的角色名）")
    ap.add_argument("--check-drift", type=int, default=0, metavar="N",
                    help="抽查 N 个角色，和 disc_meta.json 比，不一致就 exit 1")
    ap.add_argument("--seed", type=int, default=20261130,
                    help="--check-drift 的抽样种子（固定种子 = 可复现）")
    args = ap.parse_args()

    vs, inp = Vision(), Input()
    ui = Ui(vs, inp)
    ui.start()

    print("进「养成指南」…")
    if not open_guide(ui):
        print(f"  ✘ 到不了养成指南（当前 {anchors.describe(vs)}）")
        return 4

    # ===== 漂移检测：抽 N 个角色读游戏，和 disc_meta.json 比 =====
    #
    # ## 为什么需要
    #
    # `disc_meta.json` 曾经**静默错了 12 个角色的四件套** —— 直到有人
    # （用户）说「有些角色还是要山大王的」，我去读游戏才发现。
    #
    # 游戏每版本都在加角色、改推荐，**我们的数据不会自己更新**。
    # 这条是「定期体检」：抽几个角色读一遍，不一致就报出来 + 非零退出。
    #
    # **不是精确校验**：只抽 N 个（默认你自己给），而且 OCR 会有变体
    # （`搖摆爵士` vs `摇摆爵士`）。所以用 `canonical_set` 归一后再比。
    #
    # ## 为什么固定 seed
    #
    # 固定种子 = 同一次提交跑两次抽到同一批人 —— **结果可复现**，
    # 红了能拿到一样的信息。想换一批就 `--seed` 改。
    if args.check_drift and args.check_drift > 0:
        import random
        from core.zh import canonical_set as _cs

        meta_path = HERE / "disc_meta.json"
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        roles = meta.get("角色") or {}
        names = sorted(roles)
        k = min(args.check_drift, len(names))
        picked = random.Random(args.seed).sample(names, k)
        print(f"抽查 {k} 个角色（seed={args.seed}）：{picked}")

        def _norm(x):
            x = (x or "").strip().replace("搖", "摇").replace("／", "/")
            return (_cs(x) or x) if x else ""

        drift = []
        ok = 0
        for nm in picked:
            print(f"\n── {nm} ──")
            try:
                if not select_agent(ui, nm):
                    print("  ✘ 选不中，跳过（可能是预览角色/OCR 问题）")
                    continue
                if not switch_to_overview(ui) or not goto_disc_section(ui):
                    print("  ✘ 读不到驱动盘推荐，跳过")
                    continue
                rows = dump_body(vs)
                if not rows:
                    print("  ✘ 一块都没读到，跳过")
                    continue
                got = parse_recommend(rows)
            except Exception as e:
                print(f"  ✘ {type(e).__name__}: {e}")
                continue

            want = roles.get(nm) or {}
            diffs = []
            g4, w4 = _norm(got.get("4件套")), _norm(want.get("四件套"))
            if g4 and w4 and g4 != w4:
                diffs.append(f"四件套 库={w4} 游戏={g4}")
            g2 = _norm(got.get("2件套"))
            if g2 and g2 not in [_norm(x) for x in (want.get("两件套候选") or [])]:
                diffs.append(f"两件套 库={want.get('两件套候选')} 游戏={g2}")
            if diffs:
                drift.append((nm, diffs))
                for d in diffs:
                    print(f"  ✘ 漂移：{d}")
            else:
                ok += 1
                print("  ✔ 一致")

        print()
        print("=" * 76)
        print(f"抽查 {k} 个：一致 {ok}，漂移 {len(drift)}")
        if drift:
            print()
            print("**disc_meta.json 和游戏对不上了** —— 重跑一次全量：")
            print("    python tools/zzz_guide_disc.py --all")
            print("然后把差异按游戏改（游戏是权威源）。")
            return 1
        print("✔ 没有漂移")
        return 0

    # ===== 批量模式：扫角色库里的全部角色 =====
    if args.all:
        from zzz_guide import select_agent as _sel

        meta = json.loads((HERE / "disc_meta.json").read_text(encoding="utf-8"))
        names = sorted((meta.get("角色") or {}))
        if args.only:
            _want = [x.strip() for x in args.only.split(",") if x.strip()]
            names = [n for n in _want if n in names] or _want
        if args.skip:
            names = names[args.skip:]
        if args.limit and args.limit > 0:
            names = names[:args.limit]
        print(f"批量扫 {len(names)} 个角色…")
        results = {}
        failed = []
        for k, nm in enumerate(names, 1):
            print()
            print(f"── [{k}/{len(names)}] {nm} ──")
            try:
                # **每个角色之前强制回到已知状态**（2026-11-30，实测必需）。
                #
                # 第一版批量扫：第 11 个角色「卡芙卡」滚了 41 屏没找到，
                # 之后 **53 个连续失败**，全报「⊞ 没打开「选择代理人」」。
                #
                # 原因不是「这些角色没攻略」，是**界面被留在了别的地方** ——
                # 那时已经不在养成指南页，点 ⊞ 当然打不开网格。
                #
                # 第二版只判「网格开没开」不够：网格是**关着**的，
                # 而**点 ⊞ 也打不开**。必须先退出去再重新进。
                #
                # 代价：每角色多 ~11 秒（3 次 ESC + 重新导航）。
                # **比「53 个假失败」便宜得多。**
                for _ in range(3):
                    inp.key("esc", wait=0.9)
                vs.frame(force=True)
                if not open_guide(ui):
                    print("  ✘ 回不到养成指南，跳过")
                    failed.append((nm, "回不到养成指南"))
                    continue

                if not _sel(ui, nm):
                    print("  ✘ 选不中，跳过")
                    failed.append((nm, "选不中"))
                    continue
                if not switch_to_overview(ui):
                    print("  ✘ 切不到方案概览，跳过")
                    failed.append((nm, "切不到方案概览"))
                    continue
                if not goto_disc_section(ui):
                    print("  ✘ 找不到驱动盘推荐，跳过")
                    failed.append((nm, "找不到锚点"))
                    continue
                rows = dump_body(vs)
                if not rows:
                    print("  ✘ 一块都没读到，跳过")
                    failed.append((nm, "读不到"))
                    continue
                got = parse_recommend(rows)
                got.pop("_锚点y", None)
                results[nm] = got
                print(f"  4={got.get('4件套') or '?'}  "
                      f"2={got.get('2件套') or '?'}  "
                      f"主属性={got.get('主属性')}")
            except Exception as e:
                print(f"  ✘ {type(e).__name__}: {e}")
                failed.append((nm, f"{type(e).__name__}"))

        out = {"角色推荐": results,
               "失败": [{"角色": n, "原因": w} for n, w in failed],
               "_说明": "这全是**游戏内养成指南「方案概览 → 驱动盘推荐」**的原文，"
                        "不是推导的。"}
        dest = Path(args.out or (HERE.parent / "state" / "disc_recommend.json"))
        dest.parent.mkdir(parents=True, exist_ok=True)
        # **走原子写**（E6）—— `write_text(json.dumps(...))` 写到一半被杀就是半截
        # JSON，而读侧很多地方 `except: return {}`，一个半截文件就能让整份数据消失。
        from core import atomic as _aw
        _aw.write_json(dest, out)
        print()
        print(f"读到 {len(results)} 个，失败 {len(failed)} 个")
        print(f"已写入 {dest}")
        if args.json:
            print(json.dumps(out, ensure_ascii=False, indent=2)[:2000])
        return 0 if results else 8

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

    parsed = {} if args.raw else parse_recommend(rows)
    d = {
        "角色": args.agent or current_agent(ui) or "",
        "节": "驱动盘推荐",
        "4件套": parsed.get("4件套", ""),
        "2件套": parsed.get("2件套", ""),
        "主属性": parsed.get("主属性", []),
        "词条推荐": parsed.get("词条推荐", []),
        "_说明": ("4件套 / 2件套 / 主属性 / 词条推荐 是从 OCR 拆出来的；"
                  "加 --raw 只看原始行。"),
        "原始行": [{"x": x, "y": y, "text": t} for x, y, t in rows],
    }

    if args.json or args.out:
        s = json.dumps(d, ensure_ascii=False, indent=2)
        if args.out:
            # 同上：`s` 是 JSON 字符串，直接用 write_text 也是裸写
            from core import atomic as _aw2
            _aw2.write_text(Path(args.out), s)
            print(f"已写入 {args.out}")
        if args.json:
            print(s)
        return 0

    print()
    print(f"角色：{d['角色'] or '?'}    读到 {len(rows)} 行原始 OCR")
    if not args.raw:
        print()
        print(f"  4 件套：{d['4件套'] or '（没读到）'}")
        print(f"  2 件套：{d['2件套'] or '（没读到）'}")
        for k, v in zip(("4 号位", "5 号位", "6 号位"),
                        d["主属性"] + ["", "", ""]):
            print(f"  {k}主属性：{v or '（没读到）'}")
        wl = d["词条推荐"]
        print(f"  词条推荐：{wl if wl else '（没读到）'}")
    if args.raw:
        print("-" * 76)
        for x, y, t in rows:
            print(f"  ({x:>4},{y:>4})  {t}")
        print("-" * 76)
    return 0


if __name__ == "__main__":
    sys.exit(main())
