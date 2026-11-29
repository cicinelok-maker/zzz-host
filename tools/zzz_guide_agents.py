"""枚举养成指南覆盖的角色（⊞ → 选择代理人 → 滚动读全）。

## 用户纠正（2026-11-26 12:27）

> 网格是能鼠标滚动的

**我上一轮说「养成指南只覆盖 6 个角色」—— 错的。**
那只是第一屏，没滚动。

实测滚动之后：

```
第一屏   挽昼 知更鸟 诺姆 赛维里安 丽娜 简                     (6)
滚 4     妮可 露西 派派 安比 苍角 真斗 可琳 比利 安东 本 波可娜 潘引壶  (12)
滚 8     格莉丝 艾莲 悠真 柳 朱鸢 青衣                        (6)
滚 12    「扳机」仪玄 零号·安比 橘福福 爱丽丝 柚叶 叶瞬光 卢西娅…  (13)
滚 16    爱芮 南宫羽 希希芙 星徽·比利 普罗米娅 希格莉德…        (10)
```

**加起来约 47 个 —— 覆盖面和 disc_meta 的 64 个基本相当。**

## 所以「养成指南能当攻略来源」这个判断**重新成立**

（但要注意：它覆盖的是「有这个版本攻略的」，不是全角色。
 具体缺谁要靠这个工具和 roster 对比。）

## 用法

```powershell
python tools/zzz_guide_agents.py            # 列出养成指南覆盖的角色
python tools/zzz_guide_agents.py --diff     # 和 roster 对比，看缺谁
```

## 顺带：这个网格比顶部那条斜排选择条好用

· 名字和等级都是**水平文字**，OCR 稳（顶部那条是斜的）
· **可以直接点名字切角色**，不用箭头循环、不会进空槽
"""
from __future__ import annotations
from core import atomic as _aw

import argparse
from core.cli import Parser as _Parser  # noqa: E402  —— 参数错误 exit 9（BUG-220）
import json
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

BASE = HERE.parent
OUT = BASE / "state" / "guide_agents.json"

# ⊞ 网格图标（养成指南右上角）
P_GRID = (1715, 55)
# 网格中央（滚轮落点）
P_GRID_CENTER = (900, 600)

SKIP = {"前瞻", "UP", "S", "A", "B", "☆", "★", "NEW"}
# **OCR 噪声黑名单** —— 实测滚完之后混进来这些碎字：
#   中 / 你 / 山世 / 芜业勺 / 苯上因
# 它们是「等级」「已选」这类小标签被读残的结果，不是角色名。
NOISE = {"中", "你", "我", "的", "山世", "芜业勺", "苯上因", "位T++期7",
         "x1", "SO", "4T+++期7"}


def _names(vs) -> list[str]:
    """读当前屏的角色名（排除标签/等级/碎字）。"""
    import re
    out = []
    for it in vs.items((200, 250, 1700, 1000)):
        t = (it.get("text") or "").strip()
        if not t or t in SKIP:
            continue
        if t.startswith("Lv.") or t.startswith("等级"):
            continue
        if not re.fullmatch(r"[\u4e00-\u9fa5·「」]{1,12}", t):
            continue
        if t in NOISE:
            continue
        out.append(t)
    return out


def names_look_like_agents(names, known) -> tuple[bool, str]:
    """名单**像不像角色名**。返回 `(能用, 原因)`。

    ## 为什么需要这个（BUG-014，2026-11-29）

    点 ⊞ 之后**不验证面板真的开了** —— 而面板没开时，OCR 从正文里
    读到的是一堆 2~8 字的中文（「攻击力」「穿透率」「暴击率」…），
    那些会被当成角色名**写进 `guide_agents.json`**。

    而这个文件是「哪些角色有攻略」的唯一来源 —— 写脏了，
    `--diff` / `zzz_agent_plan` 全部跟着错。

    ## 为什么抽成函数

    第一版我把检查**写死在 `main()` 里**，测试只能看「字符串在不在」——
    **拆掉那句 `if` 测试还是绿的**（这正是 BUG-102 说的假测试）。

    抽出来之后可以直接喂数据测行为。

    ## 判据

    · `names` 空 -> 不写（面板没开 / 还在加载）
    · `known` 非空、但 `names` 里**一个都不认识** -> 不写（读到的不是角色名）
    · `known` 为空（角色库读不到）-> **放行**（没法判，不能因此卡住）
    """
    if not names:
        return False, "一个角色都没读到 —— ⊞ 网格可能没打开，或者停在加载中"
    if known:
        hit = [x for x in names if x in known]
        if not hit:
            head = "、".join(str(x) for x in names[:6])
            return False, (
                f"读到 {len(names)} 个「名字」，但**一个都不是已知角色**"
                f"（前几个：{head}）—— 这不是角色名单，"
                f"多半是正文里的词条（攻击力/穿透率…）")
    return True, ""


def enumerate_agents(ui, max_scroll: int = 40) -> list[str]:
    """打开 ⊞ 网格，滚到底，收集所有角色名（去重保持顺序）。"""
    vs, inp = ui.vs, ui.inp

    # 打开网格
    inp.move(P_GRID[0], P_GRID[1])
    time.sleep(0.2)
    inp.click(P_GRID[0], P_GRID[1], wait=2.5)
    try:
        vs.wait_still(quiet=0.4, timeout=3.0)
    except Exception:
        pass
    vs.frame(force=True)

    # 先滚回顶部
    inp.move(P_GRID_CENTER[0], P_GRID_CENTER[1])
    time.sleep(0.2)
    for _ in range(15):
        inp.wheel(6, wait=0.35)
    vs.frame(force=True)

    seen: list[str] = []
    last_sig = ""
    for i in range(max_scroll + 1):
        if i > 0:
            inp.move(P_GRID_CENTER[0], P_GRID_CENTER[1])
            # **`-2` 不是 `-4`，而且必须等画面真的停住**（BUG-004，2026-11-29）。
            #
            # 这个坑 `zzz_guide.py:557-567` 已经踩过一次并写下了完整结论：
            #
            #   「原来 `inp.wheel(-4, wait=1.0)`：
            #     · 一次 4 格 —— 网格一行大概 2~3 格，**一次就跳过一整行**，
            #       那一行里的角色**永远不会被读到**
            #     · 只等 1.0 秒 —— 列表还在惯性滚动时 `frame()` 截到的是**花屏**，
            #       OCR 出来是残字或噪音
            #    用户实测：佩洛伊斯**在面板里**，但工具报「网格里没找到」。」
            #
            # **而这里一直没改** —— 同一个坑第二次踩，连注释都没搬过来。
            # `--diff` 会把漏读的角色当成「养成指南没攻略」，整份名单是错的。
            inp.wheel(-2, wait=1.0)
            try:
                vs.wait_still(quiet=0.25, timeout=4.0)
            except Exception:
                pass
            vs.frame(force=True)

        sig = vs.text((200, 250, 1700, 1000))
        if i > 0 and sig == last_sig:
            break                      # 滚到底
        last_sig = sig

        for n in _names(vs):
            if n not in seen:
                seen.append(n)
    return seen


def main() -> int:
    ap = _Parser(description="枚举养成指南覆盖的角色")
    ap.add_argument("--diff", action="store_true",
                    help="和 state/agent_roster.json 对比")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    from core import Vision, Input, Ui, anchors
    import zzz_guide

    vs, inp = Vision(), Input()
    ui = Ui(vs, inp)
    ui.start()

    # 回大世界
    for _ in range(4):
        inp.key("esc", wait=1.4)
        vs.frame(force=True)
        if anchors.describe(vs) == "世界":
            break

    print("进养成指南…")
    if not zzz_guide.open_guide(ui):
        print("✘ 进不去")
        # **4 = 到不了目标界面**，不是 3（选不中角色）（BUG-018，2026-11-29）。
        #
        # 这两个码处理方式**相反**：
        #   3 选不中角色 -> 换个角色名再试（有用）
        #   4 到不了界面 -> 换名字没用，得看路径/界面（重试一万次也没用）
        #
        # 原来报 3，自动化会去**换角色名重试** —— 方向完全错。
        return 4

    print("打开 ⊞ 网格并滚动枚举…")
    names = enumerate_agents(ui)
    print(f"✔ 养成指南覆盖 {len(names)} 个角色")
    print()
    for i, n in enumerate(names, 1):
        print(f"  {i:>2}. {n}")

    # **落盘前先验一遍名单**（BUG-014，2026-11-29）。
    #
    # 点 ⊞ 之后**不验证面板真的开了** —— 而面板没开时，OCR 从正文里
    # 读到的是一堆 2~8 字的中文（「攻击力」「穿透率」「暴击率」…），
    # 那些会被当成角色名**写进 `guide_agents.json`**。
    #
    # 而这个文件是「哪些角色有攻略」的唯一来源 —— 写脏了，
    # `--diff` / `zzz_agent_plan` 全部跟着错。
    #
    # 检查方式：名单里**至少有一个**是已知角色（`disc_meta` 的角色库
    # 或 `AGENT_ELEMENT` 里的属性映射）。一个都不认识 = 读到的不是角色名。
    _known: set[str] = set()
    try:
        _meta = json.loads((BASE / "tools" / "disc_meta.json").read_text(encoding="utf-8"))
        _known |= set((_meta.get("角色") or {}).keys())
    except Exception:
        pass
    try:
        import importlib as _il
        _gc = _il.import_module("core.game_cfg")
        _known |= set(getattr(_gc, "AGENT_ELEMENT", {}) or {})
    except Exception:
        pass

    _ok, _why = names_look_like_agents(names, _known)
    if not _ok:
        print()
        print(f"  ✘ {_why}")
        print(f"     **不写盘** —— `{OUT.name}` 保持原样，没有被动过。")
        return 8

    OUT.parent.mkdir(parents=True, exist_ok=True)
    _aw.write_json(OUT, {"agents": names})
    print()
    print(f"已写入 {OUT}")

    if args.diff:
        rp = BASE / "state" / "agent_roster.json"
        # **roster 不存在时要说出来**（BUG-015，2026-11-29）。
        #
        # 原来整个 `--diff` 块在 `if rp.exists():` 里面，**没有 else** ——
        # 于是 `--diff` 在没扫过账号时**什么都不打印**，
        # 看起来像「对比完了一个都不缺」。
        if not rp.exists():
            print()
            print("  ⚠ 没有 `state/agent_roster.json` —— **对比不了**")
            print("     这个文件是 `zzz_who --scan` 扫出来的账号角色名单。")
            print("     先跑：python tools/zzz_who.py --scan")
            print("     （这不是「一个都不缺」，是**没得比**。）")
            return 8
        if rp.exists():
            try:
                roster = json.loads(rp.read_text(encoding="utf-8"))
            except Exception:
                roster = {}
            rn = set(roster.keys()) if isinstance(roster, dict) else set(roster)
            gn = set(names)
            print()
            print("=== 和 roster 对比 ===")
            miss = sorted(rn - gn)
            print(f"  账号有、养成指南没攻略：{len(miss)} 个")
            for m in miss:
                print(f"    {m}")
            extra = sorted(gn - rn)
            if extra:
                print(f"  养成指南有、账号没扫到：{len(extra)} 个")
                for m in extra:
                    print(f"    {m}")

    if args.json:
        print()
        print(json.dumps({"agents": names}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
