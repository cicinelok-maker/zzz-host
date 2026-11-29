"""角色升级（代理人培训）。

## 界面（实测，用猫又 等级10 验证）

基础页的等级显示是「当前 / 上限」，右边有个绿色 `>>>` 按钮：
```
等级10 / 20  >>>       ← >>> 在 (1355, 472)
```
点它打开「代理人培训」面板：
```
代理人培训
生命值 1767      攻击力 249      防御力 136
等级10 → 等级11
0/1800
0/3    0/8    0/153        ← 三种材料（拥有/需要）
长按连续添加材料
[自动添加] (830,822)   [升级] (1181,822)
```

**注意**：材料数量为 0 时，材料图标不显示，读不到来源。
要等有材料才能像技能材料那样点图标看「[获取]XXX」。

    python tools/zzz_level.py read                  # 读等级和升级需求
    python tools/zzz_level.py up --auto             # 自动添加材料并升级
    python tools/zzz_level.py roster                # 列出所有角色的等级
"""
from __future__ import annotations

import argparse
from core.cli import Parser as _Parser  # noqa: E402  —— 参数错误 exit 9（BUG-220）
import json
import re
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
BASE = HERE.parent
sys.path.insert(0, str(HERE))

from core import Vision, Input, Ui, Journal  # noqa: E402
from core.machine import Machine  # noqa: E402
from pick_agent import reset_to_world, current_name  # noqa: E402

LV_ARROW = (1355, 472)          # 等级右边的绿色 >>> 按钮
R_LEVEL = (1000, 400, 1300, 520)
R_PANEL = (300, 200, 1400, 900)
BTN_AUTO = (830, 822)
BTN_UP = (1181, 822)


def goto_base(ui: Ui, m: Machine) -> bool:
    if not m.go_to("装备页"):
        return False
    ui.vs.frame(force=True)   # go_to 后必须刷新，否则读到导航前的旧帧
    h = ui.vs.find("基础", (900, 940, 1500, 1080))
    if h:
        ui.inp.click(h["cx"], h["cy"], wait=2.0)
    return True


def read_level(vs: Vision) -> str:
    for it in vs.items(R_LEVEL):
        if it["text"].startswith("等级"):
            return it["text"]
    # 有些页会把「等级10 / 20」拆成两块
    t = vs.text(R_LEVEL)
    m = re.search(r"等级\s*(\d+)", t)
    return f"等级{m.group(1)}" if m else ""


def find_arrow(vs: Vision) -> tuple[int, int] | None:
    """动态找等级右边的 >> 按钮。

    等级文字「等级30」在 (1122,471)，>> 在它右边约 210px。
    硬编码 (1355,472) 偏右 23px，正好擦边点不到，所以改成算出来的。
    """
    for it in vs.items((900, 420, 1500, 530)):
        m = re.match(r"等级(\d+)", it["text"])
        if m:
            return (it["cx"] + 210, it["cy"] + 6)
    return None


def open_panel(ui: Ui) -> str:
    """点等级右边的 >> 打开面板。

    返回面板类型：
        "培训"  → 代理人培训（没到等级上限时显示）
        "晋升"  → 职级晋升（**等级卡上限时显示这个**，不是培训）
        ""      → 打不开

    这就是为什么莱卡恩（30/30 卡上限）以前一直报「打不开」——
    工具在找「代理人培训」，游戏显示的是「职级晋升」。
    """
    vs, inp = ui.vs, ui.inp
    vs.frame(force=True)
    t = vs.text((0, 0, 1920, 1080))
    if "代理人培训" in t:
        return "培训"
    if "职级晋升" in t:
        return "晋升"

    xy = find_arrow(vs)
    for cand in ([xy] if xy else []) + [LV_ARROW, (1332, 477), (1320, 477)]:
        if not cand:
            continue
        inp.click(cand[0], cand[1], wait=2.2)
        vs.frame(force=True)
        t = vs.text((0, 0, 1920, 1080))
        if "代理人培训" in t:
            return "培训"
        if "职级晋升" in t:
            return "晋升"
    return ""


def read_material(vs: Vision) -> tuple[int, int]:
    """从面板读认证章数量。返回 (拥有, 已选)，读不到返回 (-1,-1)。

    **拥有量是分母。** 面板约定 `0/3` = 已选 0 / 仓库拥有 3
    （`parse_panel()` 的 docstring 里也写了这条）。

    先去掉「LV30/30」「LV30/40」这种等级显示，否则会被误当成材料。
    """
    t = vs.text((0, 0, 1920, 1080))
    t_clean = re.sub(r"LV\d+\s*/\s*\d+", "", t)
    pairs = [(int(a), int(b)) for a, b in re.findall(r"(\d+)\s*/\s*(\d+)", t_clean)]
    for a, b in pairs:
        if 1 <= b <= 500:
            # **面板约定是「已选 / 拥有」**（见 parse_panel 的 docstring）：
            #   `0/3` = 已选 0，仓库拥有 3
            # 所以「拥有几个」是**分母**，不是分子。
            # 原来返回 (分子, 分母) 让上层拿 `have < req` 比，
            # 而分子恒 0 → 恒真 → 每次都点「转化获取」吃材料（BUG-007）。
            return b, a
    return -1, -1


def read_ascend_material(vs: Vision) -> tuple[int, int]:
    """**职级晋升面板**的 (已选, 需要)。读不到返回 (-1, -1)。

    ## 和培训面板的约定**相反**（真机 2026-11-29）

    ```
    培训面板   0/4680 = 已选 0 / 经验上限 4680
               0/3    = 已选 0 / **拥有** 3     <- 分母是「拥有」
    晋升面板   0/4    = 已选 0 / **需要** 4     <- 分母是「需要」
    ```

    **拥有量在晋升面板上根本读不到** —— 面板只显示 `已选/需要`，
    不够时打「物品不足」。想知道「仓库里到底有几个」得读养成指南
    （`zzz_gap.py` 就是干这个的）。

    ## 原来这里用的是 `read_material`

    它一律按「分母 = 拥有」解 —— 在培训面板上对，在晋升面板上**反了**。
    实测后果（凯撒，已选 0 / 需要 4 / 拥有 0）：

    ```
    read_material -> (4, 0)          = (拥有 4, 已选 0)   <- 假的
    if have < req -> 4 < 0  = False  <- 于是跳过「转化获取」
    if have < req -> False           <- 于是直接点灰掉的「晋升」
    结果：「点了确认但材料没变化（4/0）」   <- 报错信息本身也是错的
    ```
    """
    t = vs.text((0, 0, 1920, 1080))
    t_clean = re.sub(r"LV\d+\s*/\s*\d+", "", t)
    for a, b in re.findall(r"(\d+)\s*/\s*(\d+)", t_clean):
        have, need = int(a), int(b)
        # **`N/M` = 拥有 N / 需要 M**（真机两次实测）：
        #     材料不够：`0/4` + 「物品不足」
        #     材料够了：`6/4` + 「职级晋升后可解锁新的等级上限」
        # 两次都是 **分子=拥有、分母=需要**。
        #
        # 所以**不能**用 `x <= y` 过滤（够的时候 6 > 4 会被误排）。
        # 用「分母是需求」来认：需求不会超过几百；
        # 丁尼那种 `3756364/24000` 分母 24000 超了，会被排除。
        if 1 <= need <= 500:
            return have, need
    return -1, -1


def do_ascend(ui: Ui, allow_convert: bool = False) -> tuple[bool, str]:
    """职级晋升。

    ## allow_convert（BUG-007）

    「转化获取」会**吃掉低阶材料**合成认证章，是不可逆动作。
    原来无条件做，而 `cmd_read`（文档写「只读」）也调这个函数 ——
    于是「读一下状态」就把材料吃了。

    现在默认 `allow_convert=False`：只有 `cmd_up`（用户明确要升）才传 True。
    `cmd_read` 根本不调这个函数了。

    **关键：先点「转化获取」自动合成**（用户指出的）。
    转化获取会消耗低阶材料合成认证章；如果还是不够，游戏会显示材料不足。

    流程：
        1. 读材料 X/Y
        2. X < Y 就点「转化获取」自动合成
        3. 重新读
        4. 够了就点「晋升」，不够就报不足

    返回 (成功?, 说明)
    """
    vs, inp = ui.vs, ui.inp

    # **用晋升面板自己的约定读**（已选 / 需要），不是 `read_material`
    # 那套「分母=拥有」——那是**培训面板**的约定，见 `read_ascend_material`。
    have, req = read_ascend_material(vs)
    if have < 0:
        return False, "读不到材料数量"

    # 材料不够 → 先转化获取（自动合成）
    # BUG-007：这一步会吃低阶材料，必须由调用方明确允许
    if have < req:
        if not allow_convert:
            return False, (f"认证章不足（已选 {have} / 需要 {req}），"
                           f"未开启自动转化；"
                           f"仓库里到底有几个要跑 zzz_gap.py 看")
        btn = vs.find("转化获取", (600, 700, 1600, 950))
        if not btn:
            return False, f"认证章不足 {have}/{req}，且找不到「转化获取」"
        print(f"    认证章 {have}/{req}，点「转化获取」自动合成…")
        inp.click(btn["cx"], btn["cy"], wait=4.5)
        vs.frame(force=True)
        # 可能弹确认
        c = vs.find("确认", (600, 500, 1400, 900))
        if c:
            inp.click(c["cx"], c["cy"], wait=2.5)
            vs.frame(force=True)
        for _ in range(3):
            have2, req2 = read_ascend_material(vs)
            if have2 >= req2:
                break
            vs.frame(force=True)
            time.sleep(1.0)
        if have2 >= 0:
            have, req = have2, req2
        print(f"    合成后：{have}/{req}")

    if have < req:
        return False, f"认证章仍不足 {have}/{req}（已尝试自动合成）"

    # 晋升按钮在面板底部按钮行，实测约 (1175, 824)
    # 注意：不能从 y=850 开始搜，会漏掉
    btn = vs.find("晋升", (900, 770, 1500, 880))
    if not btn:
        btn = vs.find("晋升", (600, 700, 1700, 950))
    if not btn:
        return False, f"材料够（{have}/{req}）但没找到「晋升」按钮"
    inp.click(btn["cx"], btn["cy"], wait=2.5)
    vs.frame(force=True)
    c = vs.find("确认", (600, 500, 1400, 900))
    if c:
        inp.click(c["cx"], c["cy"], wait=2.5)
        vs.frame(force=True)
    # **要重新读一次材料，不能用点之前那组数**（BUG-045 的 10 处之一）。
    #
    # 原来 `return True, f"已晋升（{have}/{req}）"` —— `have`/`req` 是
    # **点之前**读的。于是「点了确认但没升成」（材料被别的流程吃掉、
    # 等级已满、点偏了）也照样返回 True 并报一组旧数字。
    _have2, _req2 = read_ascend_material(vs)
    if _have2 == have and _req2 == req:
        return False, f"点了确认但材料没变化（{have}/{req}）—— 可能没升成"
    return True, f"已晋升（{have}→{_have2}/{_req2}）"


def parse_panel(vs: Vision, cur_level: int = -1) -> dict:
    """解析代理人培训面板。

    注意这个面板的数字约定和其他界面**相反**：
        0/4680 = 已选 0 / 经验上限 4680
        0/3    = 已选 0 / 仓库拥有 3
        0/246  = 已选 0 / 仓库拥有 246
    所以「能不能升」看的是分母（拥有量）> 0，不是分子>=分母。
    """
    t = vs.text(R_PANEL)
    costs = [[int(a), int(b)] for a, b in re.findall(r"(\d+)\s*/\s*(\d+)", t)]
    # 材料项（排除经验条：分子分母都很大或分母是 3 位数以上的经验）
    mats = [c for c in costs if c[1] <= 9999 and c[0] == 0] or costs[1:]
    have = [b for a, b in mats if b > 0]
    # 升级目标 = 当前等级 + 1（面板上的「20 → 20」是上下限，不是等级）
    lv_from = cur_level if cur_level > 0 else -1
    return {
        "from": lv_from,
        "to": (lv_from + 1) if lv_from > 0 else -1,
        "costs": costs,
        "materials_owned": have,
        "can": len(have) > 0 and all(b > 0 for a, b in mats if a == 0),
    }


def cmd_read(ui: Ui, m: Machine, agent: str) -> int:
    vs = ui.vs
    reset_to_world(ui)
    from pick_agent import select_agent
    if not select_agent(ui, m, agent):
        print(f"选不中「{agent}」")
        return 3
    if not goto_base(ui, m):
        print("到不了基础页")
        return 4
    lv_text = read_level(vs)
    m_lv = re.search(r"(\d+)", lv_text)
    cur_level = int(m_lv.group(1)) if m_lv else -1
    print(f"{agent}：{lv_text or '读不到等级'}")
    kind = open_panel(ui)
    if not kind:
        print("打不开面板")
        return 0
    if kind == "晋升":
        # **只读：绝不晋升、绝不转化**（BUG-007）
        #
        # 原来这里直接调 `do_ascend(ui)`，它会点「转化获取」（吃材料）
        # 再点「晋升」（真升职级）—— 而 `read` 的文档写的是「只读」。
        have, sel = read_material(vs)
        if have < 0:
            print("  职级晋升：读不到认证章数量")
        else:
            print(f"  职级晋升：拥有 {have} 个认证章（面板上是「已选 {sel} / 拥有 {have}」）")
            print(f"  {'够晋升' if have > 0 else '没有认证章，升不了'}"
                  f"　（本命令只读，不会晋升也不会转化）")
        t = vs.text((0, 0, 1920, 1080))
        print(f"  {t[:110]}")
        ui.inp.key("esc", wait=1.4)
        return 0
    info = parse_panel(vs, cur_level)
    print(f"  升级：{info['from']} → {info['to']}")
    print(f"  材料：{'  '.join(f'{a}/{b}' for a, b in info['costs'])}")
    print(f"  {'材料够，可以升' if info['can'] else '材料不足'}")
    ui.inp.key("esc", wait=1.4)
    return 0


def cmd_up(ui: Ui, m: Machine, agent: str, auto: bool, times: int) -> int:
    vs, inp = ui.vs, ui.inp
    log = Journal(f"升级_{agent}")
    reset_to_world(ui)
    from pick_agent import select_agent
    if not select_agent(ui, m, agent):
        print(f"选不中「{agent}」")
        return 3
    if not goto_base(ui, m):
        print("到不了基础页")
        return 4

    done = 0
    for i in range(times):
        # 每轮都重新读一次当前等级（上一轮升完会变）
        vs.frame(force=True)
        lv_text = read_level(vs)
        m_lv = re.search(r"(\d+)", lv_text)
        cur_level = int(m_lv.group(1)) if m_lv else -1
        kind = open_panel(ui)
        if not kind:
            print(f"第 {i + 1} 轮：打不开面板，停止")
            break
        if kind == "晋升":
            # 卡等级上限了，先晋升再继续培训
            # `up` 是用户明确要升，允许它自动转化材料
            ok, why = do_ascend(ui, allow_convert=True)
            if ok:
                print(f"第 {i + 1} 轮：✔ 职级晋升成功，继续")
                log.log(f"第{i + 1}轮", "晋升", ok=True)
                done += 1
                continue
            print(f"  职级晋升：{why}")
            log.log(f"第{i + 1}轮", "晋升", ok=False, detail=why)
            inp.key("esc", wait=1.4)
            break
        info = parse_panel(vs, cur_level)
        print(f"第 {i + 1} 轮：{info['from']} → {info['to']}  "
              f"材料 {'  '.join(f'{a}/{b}' for a, b in info['costs'])}")
        if not info["can"]:
            print("  材料不足，停止")
            log.log(f"第{i + 1}轮", "材料不足", ok=False)
            inp.key("esc", wait=1.4)
            break
        if auto:
            inp.click(BTN_AUTO[0], BTN_AUTO[1], wait=1.5)
        inp.click(BTN_UP[0], BTN_UP[1], wait=2.0)
        vs.frame(force=True)
        print(f"  ✔ 已点升级")
        log.log(f"第{i + 1}轮", "升级", ok=True, detail=f"{info['from']}→{info['to']}")
        done += 1
        inp.key("esc", wait=1.2)

    print(f"\n完成，升级 {done} 次")
    print(log.summary())
    # **一次都没升成功就不是成功**（BUG-087）。
    # 原来无条件 `return 0`，上层 `zzz_daily --from-targets` 看不出区别。
    if done == 0:
        print("  ✘ 一次都没升成（材料不足或面板打不开）")
        return 1
    return 0


def cmd_roster(ui: Ui, m: Machine) -> int:
    """列出代理人列表里所有角色的等级"""
    vs, inp = ui.vs, ui.inp
    reset_to_world(ui)
    if not m.go_to("代理人列表"):
        print("到不了代理人列表")
        return 3
    vs.frame(force=True)
    lv = [(x["text"], x["cx"], x["cy"]) for x in vs.items((0, 0, 1920, 1080))
          if x["text"].startswith("等级")]
    print(f"本屏 {len(lv)} 个角色：")
    for t, x, y in lv:
        inp.click(x, y - 40, wait=1.5)
        vs.frame(force=True)
        nm = current_name(vs)
        print(f"  {nm or '?':<8} {t}")
    return 0


def main() -> int:
    ap = _Parser(destructive=True)    # **会改游戏数据**（BUG-206）：角色升级（花调查员记录 / 认证章）
    sub = ap.add_subparsers(dest="cmd", required=True)
    p1 = sub.add_parser("read"); p1.add_argument("--agent", required=True)
    p2 = sub.add_parser("up")
    p2.add_argument("--agent", required=True)
    p2.add_argument("--auto", action="store_true", help="先点「自动添加」")
    p2.add_argument("--times", type=int, default=5)
    sub.add_parser("roster")
    args = ap.parse_args()

    vs, inp = Vision(), Input()
    ui = Ui(vs, inp)
    ui.start()
    m = Machine(ui, verbose=False)

    if args.cmd == "read":
        return cmd_read(ui, m, args.agent)
    if args.cmd == "up":
        return cmd_up(ui, m, args.agent, args.auto, args.times)
    return cmd_roster(ui, m)


if __name__ == "__main__":
    sys.exit(main())
