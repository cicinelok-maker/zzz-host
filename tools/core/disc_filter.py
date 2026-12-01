"""驱动盘筛选 —— 把「找盘」从「一张张滚」变成「查表 + 点几下」。

## 为什么要有这个（2026-12-01）

用户：「左上方那个筛选键也很有帮助」「筛选面板能往下滚，能筛选有效词条」。

实测（本账号 24 张盘）：

    未筛选          24 张
    「已装备」       4 张
    「其他」        20 张   <- 可换的候选池

**所以「找一块能用的盘」从「滚 24 张、每张读全属性」变成
「筛到 4~10 张、只读这些」。**

## 它和仓库自己的判盘是什么关系

**用户问「是不是我们自己做的词条筛选就能退休了」—— 不能，但分工变了：**

    游戏筛选    缩小范围（有没有这个词条、有几条）
    我们的判盘  在剩下的里挑最好的并算分
                （主属性对这个角色 good/weak/bad、质量分、换上后总分会涨多少）

**游戏不给分、不排序、不知道角色需求。** 那三样是我们的价值。

## 用法

    from core.disc_filter import open_filter, pick_state, pick_set, reset

    open_filter(ui)                 # 点「筛选」
    pick_state(ui, "其他")           # 只看没装备的
    pick_set(ui, "震星迪斯科")        # 只看这个套装
    cards = read_cards(ui)          # 读筛完的网格
    reset(ui)                       # 重置
"""
from __future__ import annotations

import sys
import time

HERE = __import__("pathlib").Path(__file__).resolve().parent
if str(HERE.parent) not in sys.path:
    sys.path.insert(0, str(HERE.parent))

from core.ui_driver import Page  # noqa: E402

PAGE = "驱动盘筛选面板"


def open_filter(ui) -> bool:
    """从「驱动盘定制」点左上「筛选」。"""
    from core import anchors as A
    vs, inp = ui.vs, ui.inp
    vs.frame(force=True)
    if A.describe(vs) == PAGE:
        return True
    p = Page(ui, PAGE)
    ent = (p.map or {}).get("入口") or {}
    xy = ent.get("点") or [315, 51]
    inp.click(int(xy[0]), int(xy[1]), wait=2.5)
    vs.frame(force=True)
    return A.describe(vs) == PAGE


def scroll_to_bottom(ui) -> bool:
    """把筛选面板滚到底 —— **不滚就看不到词条那三项。**

    鼠标必须先移到落点，否则 wheel 无效（实测过）。
    """
    p = Page(ui, PAGE)
    r = p.region("筛选面板")
    if not r:
        return False
    vs, inp = ui.vs, ui.inp
    spot = r.get("落点") or [1600, 800]
    step = int(r.get("步长") or 3)
    wait = float(r.get("等待") or 1.2)
    box = tuple(r.get("区域") or (1120, 100, 1920, 1050))

    inp.move(int(spot[0]), int(spot[1]))
    time.sleep(0.2)
    last = None
    for _ in range(int(r.get("最多滚") or 12)):
        vs.frame(force=True)
        sig = "|".join((it.get("text") or "").strip()
                       for it in vs.items(box)
                       if (it.get("text") or "").strip())
        if sig == last:
            return True
        last = sig
        inp.wheel(-step, wait=wait)
        time.sleep(0.2)
    return True


def pick_state(ui, name: str) -> bool:
    """点「驱动盘状态」里的一个开关：已弃置 / 已装备 / 已锁定 / 其他。

    **「其他」= 可换的候选池**（没装、没锁、没弃置）。
    """
    vs, inp = ui.vs, ui.inp
    h = vs.find(name, (1200, 380, 1920, 560))
    if not h:
        return False
    inp.click(h["cx"], h["cy"], wait=2.0)
    vs.frame(force=True)
    return True


def pick_set(ui, set_name: str) -> bool:
    """按套装筛。**需要先点「点击选择」再选套装** —— 列表长什么样还没测。

    **没测过的分支**：这里只做「点开选择列表」并返回 True，
    真正的选择留给调用方（或者下一轮补测）。
    """
    vs, inp = ui.vs, ui.inp
    h = vs.find("点击选择", (1200, 250, 1920, 400))
    if not h:
        return False
    inp.click(h["cx"], h["cy"], wait=2.0)
    vs.frame(force=True)
    h2 = vs.find(set_name, (1000, 100, 1920, 1080))
    if not h2:
        return False
    inp.click(h2["cx"], h2["cy"], wait=2.0)
    vs.frame(force=True)
    return True


def reset(ui) -> bool:
    """点「重置」把筛选清空。"""
    vs, inp = ui.vs, ui.inp
    h = vs.find("重置", (1150, 900, 1450, 1080))
    if not h:
        return False
    inp.click(h["cx"], h["cy"], wait=2.0)
    vs.frame(force=True)
    return True


def count_cards(ui) -> int:
    """数**当前一屏**左侧网格里有几张盘（「等级N」标签个数）。

    **只是一屏。** 实测一屏 20 张、全量 24 张 —— 差的那 4 张在下面一排。

    **但这个数够用了**：筛选的目的是「把候选缩到一屏以内」。
    一屏 ≤ 20 就说明筛得够细，可以直接读；还是 20 说明还要加条件。
    """
    vs = ui.vs
    vs.frame(force=True)
    return sum(1 for it in vs.items((30, 100, 560, 1050))
               if (it.get("text") or "").strip().startswith("等级"))


def _grid(ui):
    """取「驱动盘网格」这个可滚区域的配置和矩形。"""
    r = Page(ui, PAGE).region("驱动盘网格")
    return (r or {}), tuple((r or {}).get("区域") or (30, 100, 560, 1050))


def scroll_grid_to_top(ui) -> None:
    """把网格滚回最上面。

    **每次筛选之后都要调用** —— 否则上一轮的滚动位置会带过来，
    你会以为「筛完只有这么几张」，其实是滚到中间了。
    """
    r, _box = _grid(ui)
    vs, inp = ui.vs, ui.inp
    spot = (r or {}).get("落点") or [280, 600]
    inp.move(int(spot[0]), int(spot[1]))
    time.sleep(0.2)
    for _ in range(int((r or {}).get("最多滚") or 20)):
        inp.wheel(3, wait=0.35)
    vs.frame(force=True)


def find_card(ui, predicate) -> dict:
    """在网格里滚着找一屏满足 `predicate(items)` 的内容。

    `predicate` 收到当前一屏的 `[(y, x, text), ...]`，自己判断「这一屏里有没有我要的」。

    ## 为什么接口这么笨

    **「找什么样的盘」是业务判断（要什么套装、几条有效词条），
    驱动层不该知道。** 驱动层只负责「滚 + 把看见的给你」。

    ## 返回

    `{"found": bool, "screen": 第几屏, "items": 那一屏的元素}`  ——
    具体是哪张卡由调用方从 `items` 里再定位。
    """
    r, box = _grid(ui)
    vs, inp = ui.vs, ui.inp
    spot = (r or {}).get("落点") or [280, 600]
    step = int((r or {}).get("步长") or 3)
    wait = float((r or {}).get("等待") or 1.0)
    limit = int((r or {}).get("最多滚") or 20)

    inp.move(int(spot[0]), int(spot[1]))
    time.sleep(0.2)

    last = None
    for i in range(limit):
        vs.frame(force=True)
        items = [(int(it.get("cy") or 0), int(it.get("cx") or 0),
                  (it.get("text") or "").strip())
                 for it in vs.items(box)]
        items = [x for x in items if x[2]]
        if predicate(items):
            return {"found": True, "screen": i, "items": items}
        sig = "|".join(sorted(t for _y, _x, t in items))
        if sig == last:
            break
        last = sig
        inp.wheel(-step, wait=wait)
        time.sleep(0.2)
    return {"found": False, "screen": -1, "items": []}
