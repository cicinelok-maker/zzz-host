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

import re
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


#: 套装网格里「网格本体」的落点 —— **必须在卡片之间，不能在右边缘**
#:
#: 实测（2026-12-01）：卡片在 x ≈ 900/1060/1227/1390（间距 160），
#: 所以我先试的 `(1600,520)` **在最后一张卡右边、属于网格外沿** ——
#: 滚一下有效果是巧合；再试 `(1000,650)` **正落在卡片上**，滚不动。
#: **`(985,575)`（行间+列间）才稳。**
SET_GRID_SPOT = [985, 575]

#: 套装网格的可见区域
SET_GRID_BOX = (550, 420, 1550, 870)


def _set_names(ui) -> list:
    vs = ui.vs
    vs.frame(force=True)
    out = []
    for it in vs.items(SET_GRID_BOX):
        t = (it.get("text") or "").strip()
        if t and 2 <= len(t) <= 10 and all("\u4e00" <= c <= "\u9fff" for c in t):
            out.append(t)
    return out


def pick_set(ui, set_name: str) -> bool:
    """按套装筛。**三步：慢滚找 -> 点 -> 点「确认筛选」。**

    ## 为什么要滚（2026-12-01 用户指出两次）

    套装不是一屏能放下的。实测 **「原始朋克」在第 5 次滚动后才出现**：

        滚4次: … 月光骑士颂 拂晓生花 山大王 云省如我
                   法厄同之歌 如影相随 折枝剑歌 静听嘉音
        滚5次: … 混沛爵士 **原始朋克** 啄太鸟由音 河豚电音

    **不滚就以为「没有这个套装」—— 那是错的。**

    ## 落点为什么必须精确

    网格里的卡片在 x ≈ 900~1390，**间距 160**。
    试过两个错的落点：

        (1600, 520)  在最后一张卡右边 —— **网格外沿**，滚一下有效果是巧合
        (1000, 650)  正落在卡片上 —— **滚不动**

    **`(985, 575)` 是行间 + 列间的空档，才稳。**

    ## 返回

    `True` = 选中并确认了。
    `False` = 滚到底也没这个套装（**可能你真的没拥有它** —— 那是对的）。
    """
    vs, inp = ui.vs, ui.inp

    # ---- ① 打开套装网格 ----
    h = vs.find("点击选择", (1120, 0, 1920, 500))
    if h:
        inp.click(h["cx"], h["cy"], wait=2.5)
        vs.frame(force=True)
    if vs.find("套装筛选", (0, 0, 1920, 400)) is None:
        return False

    # ---- ② 慢滚着找 ----
    inp.move(SET_GRID_SPOT[0], SET_GRID_SPOT[1])
    time.sleep(0.3)
    hit = None
    last = None
    for _ in range(12):
        vs.frame(force=True)
        hit = vs.find(set_name, SET_GRID_BOX)
        if hit:
            break
        sig = "|".join(_set_names(ui))
        if sig == last:
            break                    # 到底了
        last = sig
        inp.wheel(-1, wait=1.5)      # **一次一格，慢**
        time.sleep(0.4)

    if not hit:
        return False

    inp.click(hit["cx"], hit["cy"], wait=1.4)
    vs.frame(force=True)

    # ---- ③ **必须点「确认筛选」** ----
    ok = vs.find("确认筛选", (0, 700, 1600, 1050))
    if not ok:
        return False
    inp.click(ok["cx"], ok["cy"], wait=2.5)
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

# ---------------------------------------------------------------------------
# 逐张读详情并打分
# ---------------------------------------------------------------------------

#: 主属性 / 副属性可能出现的词条名（读详情时用来把「词条名 + 值」配对）
_AFFIX_WORDS = (
    "生命值", "攻击力", "防御力", "暴击率", "暴击伤害", "穿透率", "穿透值",
    "属性伤害", "异常精通", "异常掌控", "冲击力", "能量自动回复",
    "物理伤害", "火属性伤害", "冰属性伤害", "电属性伤害", "以太伤害",
)


def card_positions(ui) -> list:
    """当前一屏里所有卡片的**可点坐标**。

    从「等级N」标签反推：卡片本体在标签上方约 60px。
    """
    vs = ui.vs
    vs.frame(force=True)
    out = []
    for it in vs.items((30, 100, 560, 1050)):
        t = (it.get("text") or "").strip()
        if not t.startswith("等级"):
            continue
        x = int(it.get("cx") or 0)
        y = int(it.get("cy") or 0)
        out.append({"点": [x, max(0, y - 60)], "等级": t})
    out.sort(key=lambda d: (d["点"][1], d["点"][0]))
    return out


def read_detail(ui) -> dict:
    """读中间详情区那块盘（**当前被点开的那块**）。

    返回 `{"名": str, "位号": int|None, "等级": str, "套装": str, "主": [名, 值], "副": [名, 值]...}`
    """
    vs = ui.vs
    vs.frame(force=True)
    rows = []
    for it in vs.items((600, 100, 1290, 1000)):
        t = (it.get("text") or "").strip()
        if t:
            rows.append((int(it.get("cy") or 0), int(it.get("cx") or 0), t))
    rows.sort()

    out = {"名": "", "位号": None, "等级": "", "套装": "", "主": [], "副": []}
    section = ""
    for y, _x, t in rows:
        if t == "主属性":
            section = "主"
            continue
        if t == "副属性":
            section = "副"
            continue
        if t == "套装效果":
            section = "套装"
            continue
        if not out["名"] and "[" in t and "]" in t:
            m = re.match(r"^(.+?)\[(\d)\]$", t)
            if m:
                out["名"] = m.group(1)
                out["位号"] = int(m.group(2))
                continue
        if t.startswith("等级") and not out["等级"]:
            out["等级"] = t
            continue
        if section == "套装":
            if not out["套装"]:
                out["套装"] = t
            continue
        # 主/副：词条名单独一个元素，值是同一行的另一个元素
        if section in ("主", "副"):
            if any(w in t for w in _AFFIX_WORDS) and len(t) <= 8:
                val = ""
                for y2, x2, t2 in rows:
                    if abs(y2 - y) <= 12 and x2 > 800 and t2 != t:
                        val = t2
                        break
                out[section].append([t, val])
    return out


def score_card(detail: dict, agent: str) -> dict:
    """用仓库已有的判盘逻辑给这块盘打分。

    **不重写算分** —— 主词条走 `disc_main.verdict`，副词条走 `disc_initial.judge_disc`。
    """
    try:
        from core import disc_main as DM
        from core import disc_initial as DI
        from core import agent_cfg
    except Exception as e:
        return {"错误": f"{type(e).__name__}: {e}"}

    # **不能静默降级**（2026-12-01 修的）。
    #
    # 第一版写的是 `want = agent_cfg.disc_want(agent)` —— 而那个函数不存在，
    # `getattr` 拿不到就走 `except: pass`，`want` 变成空字典。
    # 后果：good/half 都是空集合 -> **所有副词条都不算有效 -> 每块盘都得 0 分**。
    # **而程序不会报错，只会给我一堆 0 分的候选。**
    #
    # 这就是本仓最贵的那个病：**降级不报错**。
    #
    # 正确做法：用真实存在的 `cfg_of`，拿不到关键字段就**明确报错**，
    # 让调用方知道「这块盘我没法判」，而不是给一个假的 0 分。
    try:
        want = agent_cfg.cfg_of(agent) or {}
    except Exception as e:
        return {"错误": f"读不到「{agent}」的角色配置：{type(e).__name__}: {e}"}

    if not want.get("有效副词条"):
        return {"错误": f"「{agent}」的配置里没有「有效副词条」—— "
                        f"这块盘判不了，不是 0 分"}

    # **主词条判定的 `want` 形状**（2026-12-01 实测踩出来的）。
    #
    # `disc_main.expand_want(slot, want)` 里是 `want.get(str(slot))` ——
    # 所以它要的是**扁平的** `{"4": ["暴击率"], "5": [...], "6": [...]}`。
    #
    # 我第一版包了一层 `{"主词条": {...}}`，于是 `want.get("4")` 永远是 None
    # -> `wants` 空 -> **所有主词条都判 bad**。
    #
    # 实测对比（凯撒，元素=物理）：
    #     暴击率        slot4 -> bad   <- 错！
    #     物理伤害加成   slot5 -> good
    #     冲击力        slot6 -> bad   <- 错！
    # 而凯撒的配置明明是 {'4': ['暴击率'], '5': ['物理伤害加成'], '6': ['冲击力']}
    # —— **配置对、传参错**，所以三项里两项判错。
    _want_for_main = want.get("主词条") or {}

    main_name = (detail.get("主") or [[""]])[0][0]
    slot = detail.get("位号") or 0
    try:
        main_lv, main_note = DM.verdict(
            main_name, slot, _want_for_main,
            element=(want.get("属性") or ""))
    except Exception:
        main_lv, main_note = "unknown", "判不了"

    subs = [d[0] for d in (detail.get("副") or [])]
    good = set(want.get("有效副词条") or [])
    half = set(want.get("次选副词条") or [])
    try:
        sub = DI.judge_disc(subs, good, half,
                            main_ok=(main_lv in ("good", "weak")))
    except Exception as e:
        sub = {"错误": f"{type(e).__name__}: {e}"}

    return {
        "名": detail.get("名"), "位号": slot, "等级": detail.get("等级"),
        "套装": detail.get("套装"),
        "主": [main_name, main_lv, main_note],
        "副": subs, "副判": sub,
    }


def score_visible(ui, agent: str, limit: int = 20) -> list:
    """把当前一屏的卡逐张点开、读详情、打分。

    **慢** —— 每张一次点击 + 一次 OCR，约 2.5 秒。20 张要 50 秒。

    所以：**先筛选，把张数压到 ≤ 10 再来调这个。**
    """
    out = []
    for c in card_positions(ui)[:limit]:
        ui.inp.click(c["点"][0], c["点"][1], wait=1.6)
        d = read_detail(ui)
        out.append(score_card(d, agent))
    return out

# ---------------------------------------------------------------------------
# 副属性词条勾选 + 符合数量
# ---------------------------------------------------------------------------

#: 副属性词条展开后能勾的词条（实测 10 个，坐标见 `_sub_boxes`）
SUB_AFFIXES = (
    "攻击力百分比", "暴击率",
    "暴击伤害", "生命值",
    "生命值百分比", "攻击力",
    "防御力", "防御力百分比",
    "穿透值", "异常精通",
)

#: 实测坐标（点「点击展开」之后）
_SUB_BOXES = {
    "攻击力百分比": [1424, 668], "暴击率": [1705, 669],
    "暴击伤害": [1424, 726], "生命值": [1705, 727],
    "生命值百分比": [1425, 784], "攻击力": [1705, 785],
    "防御力": [1424, 842], "防御力百分比": [1705, 842],
    "穿透值": [1425, 900], "异常精通": [1704, 900],
}

#: 「符合副属性词条数量」的 1/2/3/4 + 排除筛选
_COUNT_BOXES = {1: [1334, 939], 2: [1428, 940],
                3: [1523, 939], 4: [1617, 939]}
_EXCLUDE_BOX = [1753, 939]


def expand_sub_affixes(ui) -> bool:
    """把「副属性词条」展开。**不展开就没有勾选框。**

    返回 True = 展开成功（面板里出现了「点击收起」）。
    """
    vs, inp = ui.vs, ui.inp
    scroll_to_bottom(ui)
    vs.frame(force=True)

    # **先定位「副属性词条」这个标题，再点它正下方那个「点击展开/收起」**
    # （2026-12-01 修的）。
    #
    # 第一版直接 `find("点击展开", (1200,600,1920,860))` —— 而面板每次滚到的位置
    # 不一样：实测两次进来看，坐标分别是 (1563,665) 和 (1563,824)。
    # 写死区域就会漏。
    #
    # 改用「相对定位」：标题的 y + 约 50px 就是它的展开按钮。
    _t = vs.find("副属性词条", (1120, 0, 1920, 1080))
    if not _t:
        # 词条那几项还没滚出来
        return False
    if "点击收起" in vs.text((1120, max(0, _t["cy"] - 20), 1920, _t["cy"] + 90)):
        return True                      # 已经展开了

    _btn = None
    for it in vs.items((1200, _t["cy"] + 10, 1920, _t["cy"] + 110)):
        if "点击" in (it.get("text") or ""):
            _btn = {"cx": int(it.get("cx") or 0), "cy": int(it.get("cy") or 0)}
            break
    if not _btn:
        return False
    inp.click(_btn["cx"], _btn["cy"], wait=2.0)
    vs.frame(force=True)
    return "点击收起" in vs.text((1120, max(0, _t["cy"] - 20), 1920, _t["cy"] + 110))


def pick_sub_affixes(ui, names) -> list:
    """勾选给定的副属性词条。**返回实际勾上的名单。**

    ## 为什么用实测坐标而不是「按文案找」（2026-12-01 改的）

    第一版是 `vs.find(name, region)` 一个个找 —— 实测三个词条里只勾上了中间那个：

        勾上: ['暴击伤害']        <- 暴击率和攻击力百分比都没勾上
        而屏幕上三个都在（1425,669 / 1705,669 / 1425,727）

    **点完第一下之后画面重绘，`vs.find` 拿到的是旧帧**，
    后面两次都找不到 -> 静默跳过。

    **而这一组坐标是从截图量的、10 个词条一次全量读出来的，可靠。**

    ## 幂等

    **不知道当前是勾着还是没勾**（勾上的按钮会变亮，但 OCR 读不出亮暗）。
    **连调两次可能把已勾的取消掉。**
    **所以调用前先 `reset(ui)`。**
    """
    vs, inp = ui.vs, ui.inp
    vs.frame(force=True)
    done = []
    for nm in names:
        xy = _SUB_BOXES.get(nm)
        if not xy:
            continue
        # **点之前验一下这个词条确实在屏幕上** —— 不在就别盲点
        hit = vs.find(nm, (1120, 500, 1920, 1000))
        if not hit:
            continue
        inp.click(hit["cx"], hit["cy"], wait=1.1)
        done.append(nm)
        vs.frame(force=True)          # **每点一次都刷帧**，别用旧数据找下一个
    return done


def set_match_count(ui, n: int) -> bool:
    """设「符合副属性词条数量」。`n` ∈ 1~4。

    **`n=2` 是常用的**（至少 2 条有效副词条才值得升）。
    """
    if n not in _COUNT_BOXES:
        return False
    xy = _COUNT_BOXES[n]
    ui.inp.click(xy[0], xy[1], wait=1.5)
    ui.vs.frame(force=True)
    return True


def set_exclude_filter(ui, on: bool = True) -> bool:
    """「排除筛选」—— 反过来：**排除掉符合的那些**。

    **用途**：找「不值得留」的盘（给拆解用）。
    """
    xy = _EXCLUDE_BOX
    ui.inp.click(xy[0], xy[1], wait=1.5)
    ui.vs.frame(force=True)
    return True


def filter_for_agent(ui, agent: str, min_count: int = 2) -> dict:
    """一条龙：按角色的有效副词条筛候选。

        重置 -> 展开副属性 -> 勾有效副词条 -> 设符合数量 -> 回滚顶部

    **这是给别的工具用的主入口。** 返回 `{"勾上": [...], "张数": int}`。
    """
    from core import agent_cfg
    cfg = agent_cfg.cfg_of(agent) or {}
    want = list(cfg.get("有效副词条") or [])
    if not want:
        return {"错误": f"「{agent}」没有配「有效副词条」", "勾上": [], "张数": 0}

    reset(ui)
    expand_sub_affixes(ui)
    done = pick_sub_affixes(ui, want)
    set_match_count(ui, min_count)
    scroll_grid_to_top(ui)
    return {"勾上": done, "张数": count_cards(ui)}
