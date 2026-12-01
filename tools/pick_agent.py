"""代理人选择：按「等级标签」定位头像，不猜坐标。

## 为什么改

旧版用硬编码的候选坐标网格逐点试，遇到网格右下角（猫又在 1824,1003）
或角色数量变化就选不中。

## 新做法（数据驱动）

代理人列表里每个头像下方都有「等级N」标签，OCR 能直接读到。
所以：

    1. OCR 找出屏幕上所有「等级N」标签的坐标
    2. 头像中心 = 标签上方约 40px
    3. 逐个点击 + 读左下角名字，命中就停
    4. 把「名字 → 坐标」记到缓存，下次先查缓存

这样完全不需要猜网格布局，角色数量变化、滚动都不影响。

## 缓存

state/agent_positions.json：{名字: [x, y]}
命中的位置记下来，下次直接点，失败再从 OCR 重扫。
"""
from __future__ import annotations

import json
import re
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
BASE = HERE.parent
sys.path.insert(0, str(HERE))

from core import Vision, Input, Ui, anchors  # noqa: E402
from core.machine import Machine  # noqa: E402
from core.cli import Parser as _Parser  # noqa: E402  —— 参数错误 exit 9（BUG-220）

R_NAME = (80, 880, 620, 1030)
R_GRID = (900, 60, 1920, 1080)
AGENT_LABEL_DY = -40
CACHE = BASE / "state" / "agent_positions.json"


def load_cache() -> dict:
    """读 `state/agent_positions.json`，**逐条校验值的形状**（E18）。

    ## 原来

    直接返回 `json.loads(...)` 的结果，什么都不看。而消费方是：

        if name in cache:
            order.append(tuple(cache[name]))     # <- 这里
        ...
        inp.click(pt[0], pt[1], wait=1.3)

    值是下面任何一种都会炸，而文件看起来「是合法 JSON」：

        {"佩洛伊斯": null}          -> TypeError: 'NoneType' is not iterable
        {"佩洛伊斯": [1439]}        -> IndexError: tuple index out of range
        {"佩洛伊斯": "1439,1004"}   -> 变成 ('1','4',...) 逐字符，点到天上

    **12 个调用方全部走这一条路** —— 一个手改坏的文件能让所有工具崩在选人。

    现在：只保留「两个数字」的条目，坏的丢掉并报一行。
    """
    if not CACHE.exists():
        return {}
    try:
        raw = json.loads(CACHE.read_text(encoding="utf-8"))
    except Exception as e:
        print(f"  ⚠ {CACHE.name} 读不了（{e}）—— 按空缓存继续")
        return {}
    if not isinstance(raw, dict):
        print(f"  ⚠ {CACHE.name} 的内容是 {type(raw).__name__}，不是对象 —— 按空缓存继续")
        return {}

    good: dict = {}
    bad: list[str] = []
    for k, v in raw.items():
        if (isinstance(v, (list, tuple)) and len(v) == 2
                and all(isinstance(x, int) and not isinstance(x, bool) for x in v)):
            good[str(k)] = [int(v[0]), int(v[1])]
        else:
            bad.append(f"{k}={v!r}")
    if bad:
        print(f"  ⚠ {CACHE.name} 里有 {len(bad)} 条位置不合法，已忽略："
              f"{bad[:3]}{'…' if len(bad) > 3 else ''}")
        print(f"     位置应该是 [x, y] 两个整数。删掉这个文件可以重新扫。")
    return good


def save_cache(d: dict) -> None:
    CACHE.parent.mkdir(parents=True, exist_ok=True)
    from core import atomic as _atomic
    _atomic.write_json(CACHE, d)


def _read_name_raw(vs: Vision) -> str:
    """读左下角的当前角色名。

    ## 踩过的三个坑（都是实测证据）

**1 只允许纯中文 2~6 字 → 带「·」的名字全丢**
       `简·杜` / `星徽·比利` / `妮可·德玛拉` 的 `·` 不在 `[\u4e00-\u9fa5]`。

**2 OCR 在名字后面带等级符号 → 整条被拒**
       实测原文：`'简☆ | 2'`、`'凯撒 | ☆'`、`'比利 | ☆双'`。
       `☆` 不在允许集里，`fullmatch` 直接失败。

**3 单字名 + 回退正则要求 `{2,8}` → 单字名救不回来**
       「简」就一个字，`re.findall(r"[\u4e00-\u9fa5]{2,8}")` 捞不到。
       **这就是「简·杜」扫不到的真正原因** （诊断脚本打出 `'简☆ | 2'` 才发现的）。

    ## 现在的做法

    1. **先剥掉等级符号和数字**：`☆★◇◆○●` + 数字 + 空白
    2. 允许 **1~12 个中文字**（单字名存在：简 / 雅 / 西）
    3. 用 UI 词黑名单挡噪音（`非` `山` `人` `友` `目` 这种纯图标碎片）
    4. 整行拼接兜底（OCR 可能把名字拆成多段）
    """
    vs.frame(force=True)
    t = vs.text(R_NAME)

    BAD = ("等级", "UID", "装备", "技能", "基础", "面板", "WIKI", "代理人")
    # 纯图标/界面碎片，不是名字
    NOISE = {"非", "山", "人", "友", "目", "具", "力", "口", "十", "土"}

    def _clean(x: str) -> str:
        """剥掉等级符号和**尾随**数字。

        BUG-026：原来是无条件 `re.sub(r"\\d+", "", x)`，把 `11号` 剥成 `号` ——
        名字里的数字是名字的一部分，不是等级噪音。

        现在只剥「跟在非数字后面」的数字（等级尾巴 `简☆2` → `简☆`），
        开头的数字保留（`11号` 保持完整）。
        """
        x = re.sub(r"[☆★◇◆○●◯◎✦✧＊*]", "", x)
        x = re.sub(r"(?<=[^\d])\d+", "", x)
        x = x.replace(" ", "").strip()
        return x

    cands: list[str] = []
    for part in t.split("|"):
        p = part.strip()
        if not p or any(b in p for b in BAD):
            continue
        c = _clean(p)
        if c:
            cands.append(c)

    # BUG-026：补 `&`（奥菲丝&鬼火）和数字（11号）。
    # 仍然要求至少一个汉字 —— 由下面的 `re.search(r"[\u4e00-\u9fa5]", p)` 守卫。
    NAME_RE = re.compile(r"^[\u4e00-\u9fa5·・.‧•∙&＆\d]{1,12}$")

    # ① 单段匹配（允许单字名）
    for p in cands:
        if NAME_RE.fullmatch(p) and p not in NOISE and re.search(r"[\u4e00-\u9fa5]", p):
            return p

    # ② 整行拼接（OCR 把名字拆成多段时）
    joined = _clean("".join(cands))
    if joined and NAME_RE.fullmatch(joined) and joined not in NOISE:
        return joined

    # ③ 取最长中文段（允许单字）
    # BUG-026：兜底也要认 `·` / `&` / 数字 —— 否则
    # `星徽·比利` 会被切成「星徽」和「比利」两段，取长的那个反而错。
    best = ""
    for p in cands:
        for seg in re.findall(r"[\u4e00-\u9fa5·&＆\d]{1,12}", p):
            if len(seg) > len(best) and seg not in NOISE:
                best = seg
    if not best:
        # **读不出名字要说出来**，别让上层把它当成「不是这个角色」
        # （审计 BUG-026：这会把「选不中」伪装成「账号上没有」）。
        print(f"    [pick_agent] 读不出角色名（原始 OCR：{t[:60]!r}）")
    return _snap_to_library(best)


def _snap_to_library(name: str) -> str:
    """把 OCR 读残的名字**纠正到角色库里的真名**。

    ## 为什么需要（实测）

    扫出来的名单里有个「西」，但用户说那是「露西」——**OCR 把「露」截掉了。**

    ## 规则

    1. 精确命中库里某个名字 → 原样返回
    2. 否则找「包含这个名字」的库内候选，**取丢失字数最少的**
       - 「西」⊂「露西」（丢 1 字）和「西」⊂「卢西娅」（丢 2 字）
       - → 选「露西」，因为截断通常只丢 1 个字
    3. 有多个候选且丢失字数相同 → **不猜**，原样返回（交给上层处理）
    4. 库里找不到 → 原样返回
    """
    if not name:
        return name
    try:
        import json
        from pathlib import Path as _P
        meta = json.loads((_P(__file__).parent / "disc_meta.json")
                          .read_text(encoding="utf-8"))
        chars = list((meta.get("角色") or {}).keys())
    except Exception:
        return name

    if name in chars:
        return name

    cands = [c for c in chars if name != c and name in c]
    if not cands:
        return name

    # 按「多出来的字数」排序，取最少的
    cands.sort(key=lambda c: len(c) - len(name))
    if len(cands) >= 2 and (len(cands[0]) - len(name)) == (len(cands[1]) - len(name)):
        return name                    # 平局不猜
    return cands[0]


# `_describe_stable()` 已删除（2026-11-27）：它唯一的调用者
# `reset_to_world` 改成转发到 `core.recovery` 之后就没有用户了。
# 而且它的判法（取第一个非「未知界面」）恰恰是「过渡画面当真」那个毛病，
# 现在统一走 `core.anchors.at()` 的三帧取两帧。


def current_name(vs: Vision) -> str:
    if not anchors.is_(vs, "代理人列表"):
        return ""
    return _read_name(vs)


def reset_to_world(ui: Ui, max_esc: int = 6) -> bool:
    """退回大世界。

    ## **实现统一在 `core/recovery.py`，这里只做转发**

    原来有两份独立实现：
    · `pick_agent.reset_to_world`（这份）——
      **9 个工具在用**（zzz_resource / zzz_mark / zzz_material / read_elements …）
    · `core.recovery.reset_to_world` —— 我修 bug 时改的是这份

    于是「代理人详情页 ESC/B 都无效，要点左上角返回箭头」那个修复
    **对 9 个工具一个都没生效**。

    实测后果：`zzz_resource check` 停在装备页上，
    这份实现在那儿连按 6 次手柄 B 都没用，白等 **228 秒**
    （正常 106 秒）。

    **同一个函数写两遍，改一份等于没改。** 现在只留一处。
    """
    from core.recovery import reset_to_world as _impl
    return _impl(ui, limit=max(6, max_esc * 2))


def _scan_portraits(vs: Vision) -> list[tuple[int, int]]:
    """OCR 读所有「等级N」标签，返回头像中心坐标列表（按 y 再 x 排序）"""
    vs.frame(force=True)
    pts = []
    for it in vs.items(R_GRID):
        if not it["text"].startswith("等级"):
            continue
        x = int(it["cx"])
        y = int(it["cy"]) + AGENT_LABEL_DY

        # **必须夹在屏幕内** —— 实测「等级1」的标签在 y=31，
        # 减掉 AGENT_LABEL_DY(-40) 之后是 y=-9，点到屏幕外去了。
        # 屏幕上沿那一行的角色因此永远点不到
        # （新抽到的低级角色往往就排在那儿 → 「简·杜」就是这么漏的）。
        y = max(4, min(1076, y))
        x = max(4, min(1916, x))
        pts.append((x, y))

    # 去重（夹取后可能产生重复点）
    seen = set()
    uniq = []
    for p in pts:
        if p in seen:
            continue
        seen.add(p)
        uniq.append(p)
    uniq.sort(key=lambda p: (p[1], p[0]))
    return uniq


def _select_once(ui: Ui, m: Machine, name: str, verbose: bool) -> bool:
    vs, inp = ui.vs, ui.inp
    if not m.go_to("代理人列表"):
        if verbose:
            print("  到不了代理人列表")
        return False
    vs.frame(force=True)   # go_to 后必须刷新帧再读画面
    if not anchors.is_(vs, "代理人列表"):
        if verbose:
            print("  不在代理人列表页")
        return False

    # 归一化比较：OCR 读出来的可能是繁体/多个空格，裸 == 会误判
    from core.agent_name import lenient_match
    if lenient_match(current_name(vs), name):
        if verbose:
            print(f"  已经是「{name}」")
        return True

    # 1) 先查缓存
    cache = load_cache()
    order: list[tuple[int, int]] = []
    if name in cache:
        order.append(tuple(cache[name]))
    # 2) 再用 OCR 扫出来的实际位置
    for p in _scan_portraits(vs):
        if p not in order:
            order.append(p)

    if verbose:
        print(f"  候选位置 {len(order)} 个")

    for pt in order:
        inp.click(pt[0], pt[1], wait=1.3)
        vs.frame(force=True)
        got = _read_name(vs)
        if not got:
            continue
        if lenient_match(got, name):
            cache[name] = [pt[0], pt[1]]
            save_cache(cache)
            if verbose:
                print(f"  找到「{name}」@ {pt}")
            return True

    # 3) 当前屏没有，滚动再找（实测网格会滚动，第一屏只有 9 个）
    if verbose:
        print("  第一屏没找到，开始滚动")
    for key in (-3, -3, 3, 3):
        inp.wheel(key, wait=1.5)
        vs.frame(force=True)
        if not anchors.is_(vs, "代理人列表"):
            continue
        for pt in _scan_portraits(vs):
            inp.click(pt[0], pt[1], wait=1.3)
            vs.frame(force=True)
            got = _read_name(vs)
            if lenient_match(got, name):
                cache[name] = [pt[0], pt[1]]
                save_cache(cache)
                if verbose:
                    print(f"  滚动后找到「{name}」@ {pt}")
                return True

    if verbose:
        print(f"  没找到「{name}」（滚动了 4 次）")
    return False


def _read_plate(vs) -> str:
    """读一次左下角名字牌。**不做时间处理**（那是 `shown_agent` 的事）。"""
    try:
        items = vs.items((150, 895, 430, 995))
    except Exception:
        return ""
    if not items:
        return ""
    items = sorted(items, key=lambda it: len((it.get("text") or "")),
                   reverse=True)
    try:
        from zzz_guide import _match_known_name
        for it in items:
            t = (it.get("text") or "").strip()
            nm = _match_known_name(t)
            if nm:
                return nm
    except Exception:
        pass
    for it in items:
        t = (it.get("text") or "").strip()
        if t and len(t) <= 12:
            return t
    return ""


def shown_agent(vs) -> str:
    """读**左下角那个名字牌**上的角色名 —— 「当前选中的是谁」最直接的信号。

    ## 为什么需要（2026-12-01）

    实测 `select_agent(凯撒)` 返回 True，**而屏幕上是丽娜**。
    逐头像扫描会 OCR「等级N」标签定位头像，**任何一环偏了就点到相邻的卡**，
    而它**没有任何「点完是不是切过去了」的验证**。

    ## 为什么要「等稳 + 连读两次」

    代理人列表页点了角色之后：

    · **大图（splash art）会渐变切换**
    · **左下角名字牌跟着变，但慢半拍**

    实测同一次调用里 `shown_agent` 读到 `'凯撒'`，
    **紧接着的 OCR dump 却是 `'丽娜'`** —— 两次读数落在过渡窗口的两侧。

    **所以：等画面停住，然后连读两次；不一致就返回空。**

    **「不知道」比「猜一个」好** —— 下游看到空会走完整流程，
    看到错值会把别人的数据当成自己的。
    """
    try:
        from core import vision as _v
        vs.wait_still(quiet=0.4, timeout=2.5)
    except Exception:
        pass
    try:
        vs.frame(force=True)
    except Exception:
        pass
    a = _read_plate(vs)

    try:
        vs.wait_still(quiet=0.4, timeout=2.5)
    except Exception:
        pass
    try:
        vs.frame(force=True)
    except Exception:
        pass
    b = _read_plate(vs)

    return a if a == b else ""


def select_agent(ui: Ui, m: Machine, name: str, verbose: bool = True) -> bool:
    """选中指定角色。**先用快的（养成指南网格），失败才退回老路**。

    ## 为什么改（2026-11-30，朋友实测反馈）

    朋友的原话：

    > 「不会升级技能和天赋和驱动盘，疯狂点esc又关掉，
    >   每次找佩洛伊斯都要重看一遍全部基础，技能，装备，效率慢的一批」

    量化之后：

    · `zzz_daily` 一轮 = 5 个子工具
    · **12 个工具用这份 `pick_agent.select_agent`**，它走「逐头像扫描」
    · **只有 `zzz_guide_disc` 用 `zzz_guide.select_agent`**，那是网格查找
    · 实测 `zzz_level` 光导航 **288 秒、一轮都没跑**

    ## 和 `reset_to_world` 是同一个病

    `reset_to_world` 也曾经有两份实现，改一份等于没改（见那个函数的 docstring）。
    `select_agent` 现在是「快的那份只有 1 个工具在用」。

    ## 现在

    ① 先 `open_guide` + `zzz_guide.select_agent`（网格，快）
    ② 不行才走原来的 `_select_once`（逐头像，慢但覆盖面广）
    ③ 原来那句「失败就退大世界重来」保留 —— 但**只在两个都快失败之后**

    这样：**能走网格就走网格**，走不通的（还没进过养成指南之类）仍能靠老路。
    """
    # ============================================================
    # **不要走养成指南那条快路**（2026-12-01 回退）
    # ============================================================
    #
    # 我一度在这里先 `open_guide` + 网格选中，理由是它快（一次点中 vs 9 个偏移）。
    #
    # 真跑一轮立刻暴露：
    #
    #     ✔ 已切到「凯撒」（养成指南网格）
    #     到不了技能页
    #     技能页打开失败（重试 3 次）
    #
    # **因为养成指南是内置网页面板，技能页不在那儿。**
    # 用养成指南「选中」之后，`zzz_skill` / `zzz_core` 面对的是一个网页 ——
    # 它们要的是**代理人详情页**（基础/技能/装备三个标签）。
    #
    # 而 `_select_once` 走的是代理人列表/详情那一路，**落点是对的**。
    #
    # **速度换不来正确性。** 那条快路只对「本来就要读养成指南」的工具成立
    # （比如 `zzz_guide_disc`），而那种工具直接调 `zzz_guide.select_agent` 就行，
    # 不需要经过这里。
    #
    # ---- 老路 ----

    # **点完要验证「左下角真的变成它了」**（2026-12-01）。
    #
    # `_select_once` 自己没这个验证 —— 实测它返回 True 而屏幕停在丽娜。
    if _select_once(ui, m, name, verbose):
        _now = shown_agent(ui.vs)
        if not _now or _now == name or name in _now or _now in name:
            return True
        if verbose:
            print(f"  ✘ `_select_once` 说成功了，但左下角是「{_now}」"
                  f"（要的是「{name}」）—— 不算成功")
    else:
        return False
    if verbose:
        print("  第一次没选中，退回大世界重试")
    if not reset_to_world(ui):
        return False
    return _select_once(ui, m, name, verbose)


def set_hide_owned(ui: Ui, m: "Machine", hide: bool) -> bool:
    """把代理人筛选里的「隐藏未拥有」开关设成 hide。

    `hide=True`  → 只看已拥有
    `hide=False` → 显示全部（未拥有的也列出来）

    ## 为什么这段代码看起来啰嗦（踩了很久的坑）

**点开关会弹一个确认框：**
```
是否隐藏未拥有的代理人？
隐藏后未拥有的代理人不会出现在列表中
取消隐藏可重新恢复显示未拥有的代理人
  ○ 不再提示
  [✕ 取消]        [✓ 确认]
```

**我一直没点那个「确认」，所以每次看起来都「点了没反应」。**
而且弹框会把整个屏幕压暗 —— 我一开始以为「面板变暗 = 点空了」。

→ 所以流程必须是：**点开关 → 等弹框 → 点确认 → 再读状态。**

## 开关的真实坐标

`隐藏未拥有` 的 OCR 位置是 (1374, 237)，而**开关图形在它右边、略低一点**：
实测药丸在 x 1700~1840、y 250~265。
**点 (1770, 257) 才能命中。**
    """
    vs, inp = ui.vs, ui.inp
    if not m.go_to("代理人筛选"):
        return False
    vs.frame(force=True)

    lbl = vs.find("隐藏未拥有", (1250, 180, 1900, 300))
    if not lbl:
        print("  找不到「隐藏未拥有」")
        return False
    row_y = int(lbl["cy"])

    def read_state() -> str:
        vs.frame(force=True)
        for it in vs.items((1600, row_y - 40, 1920, row_y + 60)):
            t = (it.get("text") or "").strip().upper()
            if t in ("ON", "OFF"):
                return t
        return ""

    def confirm_dialog() -> bool:
        """如果有确认框，点「确认」。返回是否点了。"""
        vs.frame(force=True)
        hit = vs.find("确认", (0, 500, 1920, 780))
        if not hit:
            return False
        print(f"    弹确认框了，点「确认」@({hit['cx']},{hit['cy']})")
        inp.move(hit["cx"], hit["cy"])
        time.sleep(0.25)
        inp.click(hit["cx"], hit["cy"], wait=2.2)
        try:
            vs.wait_still(quiet=0.4, timeout=2.5)
        except Exception:
            time.sleep(0.4)
        vs.frame(force=True)
        # **点完要看确认框关没关**（BUG-045 收尾）。
        #
        # `wait_still` 只是「等画面不动」，不是「确认生效了」——
        # 弹窗卡住不动它也会返回。所以这里补一次真读屏。
        if vs.find("确认", (600, 400, 1500, 900)):
            print("    ✘ 点了「确认」但弹窗还在 —— 没生效")
            return False
        return True

    want = "ON" if hide else "OFF"
    state = read_state()
    if state == want:
        print(f"  「隐藏未拥有」已经是 {want}")
    else:
        print(f"  「隐藏未拥有」现在 {state or '?'}，要点成 {want}")
        # 开关图形在「文字右边、略低」：实测 (1770, 257)
        for (dx, dy) in ((1770, 257), (1770, row_y + 21), (1820, 257), (1720, 257)):
            inp.move(dx, dy)
            time.sleep(0.25)
            inp.click(dx, dy, wait=1.4)
            # **每点一次都要处理确认框**
            confirm_dialog()
            state = read_state()
            if state == want:
                print(f"    点 ({dx},{dy}) 成功，现在是 {state}")
                break
        if state != want:
            print(f"    ✘ 还是 {state or '?'}")

    inp.key("esc", wait=1.6)
    vs.frame(force=True)
    return state == want


def _read_name(vs: Vision) -> str:
    """读左下角角色名，**并纠正到角色库里的真名**。

    ## 为什么要包一层（踩过）

    `_read_name_raw` 里有三条 return 路径（① 单段匹配 / ② 整行拼接 / ③ 取最长中文段）。
    我第一版只把「纠正」接在 ③ 的 return 上，
    **结果 ① 先返回了，纠正压根没执行** —— 扫描输出里还是「西」不是「露西」。

    → 正确做法：**raw 只负责读，纠正放在唯一的出口。**
    """
    return _snap_to_library(_read_name_raw(vs))


def list_agents(ui: Ui, m: Machine) -> dict[str, str]:
    """扫一遍代理人列表（含滚动），返回 {名字: 等级}"""
    vs, inp = ui.vs, ui.inp
    reset_to_world(ui)
    if not m.go_to("代理人列表"):
        return {}
    out: dict[str, str] = {}

    # **最小改动**：只把「固定 4 轮」换成「没有新角色就停」。
    #
    # 原来 `range(4)` 是硬上限 —— 14 个角色要滚 6~8 轮才到底，4 轮必然漏。
    # 但步长必须保持 `wheel(-3)`：试过改成 -5，行会被跳过（14 → 13 个，丢了波可娜）。
    #
    # 所以：**步长不动（实测 -3 不跳行），只放开轮数上限。**
    # **先滚回顶部** —— 列表是有滚动位置的，如果上次停在中间，
    # 上面的角色永远看不到（截图确认：顶部两行会被切掉）。
    # 这一步是「简·杜」漏掉的直接原因之一。
    # **滚到画面不再变化为止**（BUG-071，2026-11-30）。
    #
    # 原来是固定 12 次 —— 「12 x 0.5 秒 = 6 秒」是**猜的**。
    # 角色多、或者哪天滚轮步长变了，12 次就到不了顶，
    # 顶部那两行角色**永远看不到**（注释里写的「简·杜漏掉」就是这个）。
    #
    # 现在：一边滚一边比画面，**不变了就停**；30 次是安全上限。
    _top_prev, _top_cnt = None, 0
    for _ in range(30):
        _top_cur = vs.text(R_GRID)
        if _top_prev is not None and _top_cur == _top_prev:
            _top_cnt += 1
            if _top_cnt >= 2:      # 连续两次不变才算到顶（防抖）
                break
        else:
            _top_cnt = 0
        _top_prev = _top_cur
        inp.wheel(6, wait=0.5)
    vs.frame(force=True)
    vs.frame(force=True)

    MAX_ROUNDS = 15
    _last_sig = ""
    for round_i in range(MAX_ROUNDS):
        if round_i > 0:
            inp.wheel(-3, wait=1.5)
            vs.frame(force=True)
            if not anchors.is_(vs, "代理人列表"):
                break

        # **画面没变 = 滚到底了**（用网格区域的 OCR 文本当指纹）
        # **先等画面停稳再取指纹**（BUG-070，2026-11-30）。
        #
        # 滚完立刻 `vs.text()` 可能读到**滚动惯性中的半截画面** ——
        # 那样 `_sig` 每轮都不一样，`_sig == _last_sig` 永远不成立，
        # 于是**跑满 MAX_ROUNDS=15**（慢，而且最后是靠轮数停的，不是靠到底）。
        #
        # `wait_still` 是项目里已有的正确做法（`zzz_guide_agents` 也用它）。
        try:
            vs.wait_still(quiet=0.3, timeout=3.0)
        except Exception:
            pass
        _sig = vs.text(R_GRID)
        if round_i > 0 and _sig == _last_sig:
            break
        _last_sig = _sig

        # **滚到底的判断：画面根本没变**，不是「没有新角色」。
        #
        # 踩过的坑：用「这一轮没新角色就停」会提前退出 ——
        # `wheel(-3)` 滚动时上下两屏重叠很多，第二轮看到的还是同一批人，
        # 于是误判到底（14 个角色扫成 13 个，丢了波可娜）。
        #
        # 正确信号：**滚动前后网格区域的 OCR 文本完全一样** = 真的滚不动了。
        for pt in _scan_portraits(vs):
            inp.click(pt[0], pt[1], wait=1.2)
            vs.frame(force=True)
            nm = _read_name(vs)
            if not nm or nm in out:
                continue
            lv = ""
            for it in vs.items(R_GRID):
                if it["text"].startswith("等级") and abs(it["cx"] - pt[0]) < 60:
                    lv = it["text"]
                    break

            # **只留已拥有的** —— 判据是「`等级N` 左边有没有 S/A 彩色徽章」
            # （用户确认：带锁 = 未解锁，显示 S/A = 已解锁）。
            #
            # 这是「正向检测」：找到彩色徽章就算拥有。
            # 前面试过「看饱和度」「看通道差」都不行 —— 深色系角色和灰的挤在一档，
            # 阈值定不下来。徽章就有没有，界限很清楚（实测 36~43% vs 0%）。
            #
            # **只有明确「没有徽章」才排除**；读不到（None）当拥有处理，
            # 宁可多留一个，也不要把有的角色漏掉。
            try:
                from core import portrait as _pf
                _owned = _pf.is_owned(vs, pt)
                if _owned is False:
                    continue
            except Exception:
                pass

            out[nm] = lv

    # **单字残段过滤** —— OCR 有时只读到名字的最后一个字，
    # 变成一个独立的「角色」（实测：「西」是「露西」的残段，用户确认账号里没有「希格莉德」）。
    #
    # 规则：单字名如果是**另一个已扫到的名字的子串**，就当残段丢掉。
    #        「西」⊂「露西」 → 丢
    #        「简」不在别的名字里 → 保留
    if len(out) > 1:
        names = list(out.keys())
        for nm in names:
            if len(nm) != 1:
                continue
            if any(nm != other and nm in other for other in names):
                out.pop(nm, None)

    # **白名单校验**：扫到的名字必须在角色库里（或者能纠正到库里）。
    #
    # 实测（2026-11-27）：账号 18 个角色扫出来第 10 个叫 **「2」** ——
    # 真名是「11号」，OCR 把名字读残了。而原来的单字残段过滤只处理
    # **单个汉字**（「西」⊂「露西」），数字残段完全逃过：
    # `'2' in '11号'` 是 False，于是它被当成一个真角色留在了名单里。
    #
    # 用户看到的菜单会是「10. 2　强攻·?」，完全没法用。
    #
    # 现在：认不出的名字先试着纠正（`suggest` 唯一候选就直接换），
    # 纠正不了就**从名单里去掉并打一行警告** —— 让用户知道扫描有遗漏，
    # 而不是拿到一个假角色。
    try:
        from core.agent_cfg import meta as _meta
        _known = set((_meta().get("角色") or {}).keys())
        from core.agent_name import canonical_agent as _canon
        _fixed, _dropped = {}, []
        for _nm, _lv in out.items():
            if _nm in _known:
                _fixed[_nm] = _lv
                continue
            _c = _canon(_nm)
            if _c in _known:
                _fixed[_c] = _lv
                continue
            _dropped.append(_nm)
        if _dropped:
            print(f"  ⚠ 扫描到 {len(_dropped)} 个认不出的名字，已从名单去掉：{_dropped}")
            print(f"     （多半是 OCR 读残了；要补的话用「python tools/zzz_status.py <角色>」手动盘点）")
        out = _fixed
    except Exception as _e:
        print(f"  （白名单校验跳过：{_e}）")

    return out


if __name__ == "__main__":
    import argparse
    ap = _Parser()
    ap.add_argument("name", nargs="?")
    ap.add_argument("--list", action="store_true")
    args = ap.parse_args()

    vs, inp = Vision(), Input()
    ui = Ui(vs, inp)
    ui.start()
    m = Machine(ui, verbose=False)

    if args.list or not args.name:
        roster = list_agents(ui, m)
        print(f"共 {len(roster)} 个角色：")
        for nm, lv in roster.items():
            print(f"  {nm:<8} {lv}")
    else:
        ok = select_agent(ui, m, args.name)
        print(f"选中「{args.name}」: {'✔' if ok else '✖'}  当前={current_name(vs)}")
