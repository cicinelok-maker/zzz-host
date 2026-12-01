"""读游戏内「养成指南 → 养成材料明细」—— 官方材料缺口表。

## 这不是估算，是游戏自己算好的

实测界面（2026-11-26，ESC → 更多 → 养成指南 → 养成材料明细）：

```
养成指南
养成材料计算    智能计算    智能计算设置
需要获取的材料 | 养成材料明细        ← 两个 tab
仓库数据计算存在10分钟左右延迟，请悉知   ← 它读真实库存

─────────────────────────────────────────
代理人升级&晋升              800,000（丁尼）
养成材料        所需    已有    仍需获取
初阶锋御认证章    4      10       0
高阶锋御认证章    32     0        32
执锋者认证章      30     0        30
资深调查员记录    300    181      119
─────────────────────────────────────────
代理人技能升级              1,780,000（丁尼）
养成材料        所需    已有    仍需获取
…
─────────────────────────────────────────
```

## 为什么这比我们自己的材料表好

**我们自己算的（`zzz_farm_plan`）：**
```
读 status → 查 materials.json → 算缺口 → 查副本
```
· 材料表要手维护，而且一直错（最高模块/电流/章层数）
· 库存要自己记（inventory.json 还得靠 material 顺手记）
· 缺口是「估算」（CHIP_PER_LEVEL=12 这种粗估）

**游戏算的：**
· 材料名——官方，不会错
· 所需 / 已有 / 仍需获取——**精确值，而且已经有真实库存**
· 分模块（升级&晋升 / 技能升级 / 核心技 / 音擎 / 驱动盘）
· 还会按「最高稀有度合成」自动折算

**所以正确做法是：读游戏算好的结果，不再自己算。**

## 顺带一个重要数据

**「执锋者认证章」** —— 锋御职业的专属认证章名，之前一直没查到。
（日文对照：ブレイカー/コマンダー/ガードナー…… 锋御是较新的职业）

## 用法

```powershell
python tools/zzz_guide.py                    # 进养成指南，打印当前角色的材料明细
python tools/zzz_guide.py --json             # 输出结构化 JSON
```
"""
import argparse
from core.cli import Parser as _Parser  # noqa: E402  —— 参数错误 exit 9（BUG-220）
import json
import re
import sys

# 顶部角色选择条的坐标（截图量的，1920x1080 口径）
# **这三个常量必须定义在使用它们的函数之前** —— 我漏定义过一次，
# 结果 reset_view / select_agent 一调用就 NameError。
P_SEL_PREV = (780, 72)      # 左箭头
P_SEL_NEXT = (1630, 72)     # 右箭头
P_SEL_GRID = (1715, 55)     # ⊞ 打开「选择代理人」网格
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from core import Vision, Input, Ui, anchors  # noqa: E402
import live  # noqa: E402

# 主菜单「更多」的位置（实测）
P_MORE_Y = 1040


def _to_world(ui: Ui, tries: int = 6) -> bool:
    """退回大世界。

    **注意：ESC 和手柄 B 在这里不能互换。**
    实测（2026-11-26）：
      · 养成指南全屏面板 —— `pad_tap("b")` **无效**，只有 ESC 能关
      · 主菜单 —— ESC 能关回大世界
      · 一般界面 —— 手柄 B 也能退

    所以顺序是：**先 ESC（对全屏面板唯一有效），ESC 不行再 B**。
    反过来（先 B）会在养成指南里死循环。
    """
    vs, inp = ui.vs, ui.inp
    for i in range(tries):
        vs.frame(force=True)
        if anchors.describe(vs) == "世界":
            return True
        if i < 3:
            inp.key("esc", wait=1.5)          # 全屏面板只有 ESC 能关
        else:
            try:
                inp.pad_tap("b", wait=1.1)    # 一般界面用 B（无副作用）
            except Exception:
                inp.key("esc", wait=1.4)
        time.sleep(0.6)
    vs.frame(force=True)
    return anchors.describe(vs) == "世界"


def open_guide(ui: Ui) -> bool:
    """进「养成指南」。**走 Machine.go_to**（状态机 + BFS 路径规划）。

    转移表在 `core/machine.py` 的 TRANSITIONS：
        大世界 → 主菜单（ESC）
        主菜单 → 更多功能（点「更多」）
        更多功能 → 养成指南（点「养成指南」）

    这样就不用在这里手写导航 —— 路径由状态机算。
    """
    # **已经在这页就别再导航一遍**（2026-11-30，实测 77 秒）。
    #
    # 计时结果：`select_agent` 花 77 秒，而真正的「选人」是瞬间
    # （角色已经选好了）。**77 秒全在 open_guide 的
    # 「世界→主菜单→更多功能→养成指南」那三步上。**
    #
    # 而这页有明显特征：「养成材料计算」那个面板标题，
    # 或者底部那排「基础/技能/装备」。
    # **判据只能用「养成指南独有」的字**（2026-12-01 修的大坑）。
    #
    # 第一版我写了三个：
    #
    #     if ("养成材料计算" in _t0 or **"代理人攻略" in _t0**
    #             or "方案概览" in _t0):
    #         return True
    #
    # **而「代理人攻略」是装备页上的一个按钮** —— 于是停在装备页时这条直接命中，
    # `open_guide` 返回 True，**实际压根没打开养成指南**。
    #
    # 用户问「你怎么确定养成指南选中的是凯撒」，我去截图为证，才发现：
    #
    #     open_guide: True
    #     锚点: **装备页**          <- 根本没进去
    #     current_agent() -> ''     <- 读不到名字
    #
    # **一个「快路径」返回了假成功，后面所有判断都建在沙上。**
    #
    # 现在只认「养成材料计算」和「方案概览」—— 那两个只在指南页出现。
    # 并且**再用锚点复核一次**：`describe()` 必须真是「养成指南」相关。
    try:
        _t0 = ui.vs.text((0, 0, 1920, 400))
        if "养成材料计算" in _t0 or "方案概览" in _t0:
            try:
                from core import anchors as _A0
                _pg = _A0.describe(ui.vs)
                if "养成指南" in _pg:
                    return True
            except Exception:
                return True       # 锚点不可用时退回文字判断
    except Exception:
        pass
    from core.machine import Machine

    vs, inp = ui.vs, ui.inp

    # 先回大世界（养成指南是全屏面板，B 无效，只能 ESC）
    if not _to_world(ui):
        # 退不回就再试 ESC 几次
        for _ in range(3):
            inp.key("esc", wait=1.5)
            vs.frame(force=True)
            if anchors.describe(vs) == "世界":
                break

    m = Machine(ui, verbose=True)
    cur = anchors.describe(vs)
    if cur == "养成指南":
        return True
    ok = m.go_to("养成指南")
    if not ok:
        # go_to 内部最后一次 state() 的 OCR 还在 TTL 缓存里，
        # 直接 describe 可能拿到旧结果 → 先强制刷帧
        vs.frame(force=True)
        print(f"  ✘ 到不了养成指南（当前 {anchors.describe(vs)}）")
        return False
    return True

def switch_to_detail(ui: Ui) -> bool:
    """把「养成材料计算」面板打开，并滚到「养成材料明细」那张表。

    ## 看截图才明白的事（2026-12-01）

    `state/failures/..._材料明细2_凯撒/frame.png` 上，那个面板长这样：

    ```
    ┌─ 养成材料计算 ───────────────────── X ─┐
    │ 需要获取的材料                            │
    │   [28] [71] [9] [60] [127] [已满足]       │  <- 第一区块
    │   [已满足]                                │
    │ 所需材料与仓库内材料按照最高稀有度合成计算   │
    ├───────────────────────────────────────────┤
    │ 养成材料明细            <- **这是区块标题** │  <- 第二区块
    │ 仓库数据计算存在10分钟左右延迟，请悉知       │
    │ 代理人升级&晋升                600,000     │
    └───────────────────────────────────────────┘
    ```

    **「养成材料明细」不是能点的子标签，是下面那个区块的标题。**
    原来的代码去 `click("养成材料明细")` —— **点一个标题，当然没反应**，
    而函数还在 True/False 之间来回变，把人误导了好一阵。

    ## 两条数据源

    · **第一区块「需要获取的材料」** —— 直接给「每项还差多少」+「已满足」，
      **不懂明细表也能回答「够不够」**
    · **第二区块「养成材料明细」** —— 四列表（所需/已有/仍需），
      **要滚下去才看得见**，能回答「差哪一项」

    ## 流程

    1. 面板没开 -> 点「养成材料计算」（全屏找），弹设置框就点「确定」
    2. 滚下去，直到看见真表头（「所需」+「仍需/已有」）
    3. 滚不到就返回 False（**诚实地失败**，不谎报成功）
    """
    vs, inp = ui.vs, ui.inp

    def _click_at(hit) -> None:
        inp.move(hit["cx"], hit["cy"])
        time.sleep(0.2)
        inp.click(hit["cx"], hit["cy"], wait=2.2)
        try:
            vs.wait_still(quiet=0.4, timeout=2.5)
        except Exception:
            time.sleep(0.4)
        vs.frame(force=True)

    vs.frame(force=True)
    flat = vs.text((0, 0, 1920, 1080))

    # ---- ① 面板开没开？看「需要获取的材料」这个区块标题 ----
    if "需要获取的材料" not in flat:
        # 没开 -> 点主标签（**全屏找**，不猜区域）
        hit = vs.find("养成材料计算", (0, 0, 1920, 1080))
        if not hit:
            print("  找不到「养成材料计算」主标签")
            return False
        _click_at(hit)
        # 会弹一个设置框，点「确定」关掉
        vs.frame(force=True)
        if vs.find("确定", (600, 800, 1400, 950)):
            print("  「养成材料计算」弹了设置框，点「确定」")
            _click_at(vs.find("确定", (600, 800, 1400, 950)))
        vs.frame(force=True)
        flat = vs.text((0, 0, 1920, 1080))
        if "需要获取的材料" not in flat:
            print("  点了主标签但没看到「需要获取的材料」区块")
            return False

    # ---- ② **慢慢**滚下去找真表头 ----
    #
    # **别滚太快**（2026-12-01，用户提醒）。
    #
    # 第一版是 `wheel(-3, wait=0.6)` —— 一次 3 格、只等 0.6 秒。
    # **滚太快会把内容甩出视野，OCR 直接漏掉那一屏**，于是「滚了还是找不到」。
    #
    # `select_agent` 里逐屏找名字用的是 `wheel(-1, wait=1.4)` ——
    # **一次一格、等 1.4 秒**，那是这轮里唯一稳定过的参数。
    #
    # 所以这里也照它来：**1 格 + 1.0 秒**，滚 20 次（20 格够滚到底）。
    #
    # 另外「滚过头」也是一种失败：表头滚出视野后，再滚多少次都看不到。
    # 所以每次滚完**先查一遍**，看到就停。
    for _k in range(20):
        vs.frame(force=True)
        t = vs.text((430, 380, 1800, 1080))
        if "所需" in t and ("仍需" in t or "已有" in t):
            return True
        try:
            inp.move(1200, 700)
            inp.wheel(-1, wait=1.0)      # 一格 + 等 1 秒
        except Exception:
            pass
        time.sleep(0.3)

    print("  慢慢滚了 20 格也没看到真表头（需要「所需」+「仍需/已有」）")
    return False


def current_agent(ui: Ui) -> str:
    """读养成指南当前选中的角色名。

    ## 必须先滚回顶部（这轮最大的教训）

养成指南右侧是**一个长页面**（不是标签页），左边那 7 个是跳转锚点。
滚到下面的「属性&等级」「技能」之后，**顶部角色牌不在视野里** ——
此时去读名字会读到正文（实测返回过 `'玩偶驻场时间较长'`）。

我一开始以为「区域不对」「OCR 不稳」，查了半天。
**实际是「名字在页面顶部，而页面被滚走了」。**

→ 每次读名字前都滚回顶部。代价是一次 wheel，但这是唯一可靠的办法。
    """
    vs, inp = ui.vs, ui.inp
    vs.frame(force=True)

    def _read_regions() -> str:
        SKIP = ("RANK", "WIKI", "前瞻", "UP", "推荐队伍", "养成指南",
                "养成材料计算", "代理人攻略", "方案概览", "补充建议",
                "属性", "驱动盘", "音擎", "技能", "切换方案", "方案来源",
                "养成材料", "STR", "EMPTY", "推荐", "等级")
        for region in ((640, 120, 1000, 200),      # 顶部角色牌（主要位置）
                       (250, 850, 660, 930)):      # 材料视图的左下角
            for it in vs.items(region):
                t = (it.get("text") or "").strip()
                if not t or any(k in t for k in SKIP):
                    continue
                # **先用角色库里的名字去这段话里找**（2026-11-30，
                # 「柳」那次定案的）—— 这一条必须放在 `fullmatch` **前面**。
                #
                # 实测证据（点中「柳」之后把顶部区域 dump 出来）：
                #
                # ```
                # (787, 176)  '柳'            <- 名字就在那
                # current_agent() -> '5柳'     <- 但读回来多了个 5
                # ```
                #
                # OCR 把名字读成了 `'5柳'`（前导数字混进来）。而
                # `fullmatch(r"(?=.*[\u4e00-\u9fa5])[\u4e00-\u9fa5·0-9]{1,12}", "5柳")`
                # **是能过的**（BUG-001 为了「11号」放开了数字）——
                # 于是它抢先 return 了 `'5柳'`，而 `'5柳'` 不在角色库里，
                # `_is_real_agent` 判假，调用方看到的就是「读到的是空」。
                #
                # **先过库名匹配**：`'5柳'.endswith('柳')` -> 返回规范的 `'柳'`。
                # 这样既保住「11号」（它在库里，能精确命中），又修好单字角色。
                _nm = _match_known_name(t)
                if _nm:
                    return _nm

                # 兜底：整段就是汉字/·/数字（允许「11号」这类还没进库的名字）。
                if re.fullmatch(r"(?=.*[\u4e00-\u9fa5])[\u4e00-\u9fa5·0-9]{1,12}", t):
                    return t
        return ""

    # ① 先直接试（可能已经在顶部）
    n = _read_regions()
    if _is_real_agent(n):
        return n

    # ② 滚回顶部再试
    inp.move(1000, 500)
    time.sleep(0.2)
    for _ in range(12):
        inp.wheel(6, wait=0.25)
    vs.frame(force=True)
    n = _read_regions()
    return n


def _match_known_name(text: str) -> str:
    """这段 OCR 文本里**有没有**角色库中的某个名字。返回**库里的规范名**。

    ## 为什么需要（2026-11-30）

    `current_agent` 原来只认「整段恰好是名字」。而角色牌上 OCR 常常是
    `"柳Lv.60"` 这种粘连 —— 于是**单字角色**（柳 / 雅 / 照）永远读不出来。

    日志证据：

    ```
    点 @(1064,523) 后网格关了 ✔      <- 角色真的选中了
    点了但读到的是「空」              <- 只是名字读不到
    ```

    ## 规则

    库名出现在文本的**开头或结尾**（允许两边有别的字），取**最长**的那个 ——
    「星徽·比利」要优先于「比利」，「零号·安比」要优先于「安比」。
    """
    try:
        import json
        from pathlib import Path as _P
        meta = json.loads((_P(__file__).parent / "disc_meta.json")
                          .read_text(encoding="utf-8"))
        names = sorted((meta.get("角色") or {}), key=len, reverse=True)
    except Exception:
        return ""
    t = (text or "").strip()
    if not t:
        return ""
    # ① 精确 / 开头 / 结尾 —— 先走一遍，这几种最不可能认错
    for nm in names:
        if t == nm or t.startswith(nm) or t.endswith(nm):
            return nm
    # ② **子串**（2026-11-30，`真斗` 那次定案的）
    #
    # 角色牌上的 OCR 会把名字**两头都包住**。实测：
    #
    # ```
    # items((640,120,1000,200)) -> {'text': 'A 真斗 ②'}
    # ```
    #
    # 前面是稀有度字母、后面是数字圈号 —— 开头和结尾都不是名字，
    # 只判前缀/后缀永远匹配不到。`真斗` 就是这么一直「读到的是空」的。
    #
    # `names` 已经按长度倒序排过，所以「零号·安比」会先于「安比」命中。
    for nm in names:
        if nm in t:
            return nm
    # ③ **前缀**（2026-11-30）：OCR 会把长名字截断 ——
    # `'奥菲丝&鬼火'` 在网格里被读成 `'奥菲丝&「'`，
    # 角色牌上也可能同样截断。前 3 个字对得上就算。
    for nm in names:
        if len(nm) >= 3 and len(t) >= 3 and nm[:3] == t[:3]:
            return nm
    return ""


def _is_real_agent(name: str) -> bool:
    """这个读到的名字是不是角色库里真的角色。

    ## 为什么需要（实测）

    `current_agent()` 会读到噪声 —— 实测返回过「中」「国」「章」这种单字碎片
    （是「等级」「已选」这类小标签被读残的结果）。

    只判 `bool(name)` 会把噪声当成功，导致 `reset_view` 明明在空槽也返回 True。

    ## 判据

    1. 在 `disc_meta.json` 的角色列表里 → 真的
    2. 能被 `pick_agent._snap_to_library` 纠正到库里某个名字 → 真的
    3. 其他 → 假的
    """
    if not name:
        return False
    try:
        import json
        from pathlib import Path as _P
        meta = json.loads((_P(__file__).parent / "disc_meta.json")
                          .read_text(encoding="utf-8"))
        chars = set((meta.get("角色") or {}).keys())
    except Exception:
        # **读不到角色库时不要猜**（BUG-020，2026-11-30）。
        #
        # 原来是 `return len(name) >= 2` —— 于是「中国」「等级」「暴击」
        # 这些**任意 2 字噪声**都被当成「真角色名」。
        #
        # 而调用方拿它过滤 OCR 结果 —— 噪声全过。
        #
        # `disc_meta.json` 是**随仓库发布**的文件，读不到说明它被删了/
        # 权限不对/JSON 坏了 —— 那是**环境问题**，不该靠猜兜底。
        print("  ⚠ 读不到 `disc_meta.json` —— **不猜角色名**（会是空结果）")
        print("     重装一份，或者检查文件权限。")
        return False

    if name in chars:
        return True
    try:
        import pick_agent
        return pick_agent._snap_to_library(name) in chars
    except Exception:
        return False


def reset_view(ui: Ui, verbose: bool = True) -> bool:
    """把养成指南恢复到一个「有有效角色被选中」的状态。

    ## 为什么需要（实测）

    选择条点右箭头超过末尾会进空槽 —— 左面板全黑，`current_agent()` 返回空。
    **而且面板会记住这个空状态**：关掉重开还是空的。

    所以恢复要分级：
    1. 左箭头 12 次（轻，多数情况够）
    2. 左箭头再 30 次（中，起点附近有多个空槽时）
    3. 关掉面板重开（重，状态彻底坏了）

    每步之后检查 `current_agent()`，读到就停。

    Returns 是否恢复成功。
    """
    vs, inp = ui.vs, ui.inp

    def has_agent(tries: int = 1) -> bool:
        """等一会儿再判 —— 面板重开后名字要过一阵才读得出来。

        实测：重开后立刻 `current_agent()` 读不到（OCR 还没稳定），
        等一两秒就能读到「挽昼」。所以轮询几次再下结论。
        """
        for k in range(max(1, tries)):
            if _is_real_agent(current_agent(ui)):
                return True
            if k + 1 < tries:
                time.sleep(0.8)
                vs.frame(force=True)
        return False

    vs.frame(force=True)
    if has_agent(tries=3):
        if verbose:
            print(f"  已经有角色：{current_agent(ui)}")
        return True

    # ---- 第 1 级：左箭头 12 次 ----
    if verbose:
        print("  空槽，试左箭头 12 次…")
    for _ in range(12):
        inp.click(P_SEL_PREV[0], P_SEL_PREV[1], wait=0.3)
    vs.frame(force=True)
    if has_agent(tries=3):
        if verbose:
            print(f"    恢复：「{current_agent(ui)}」")
        return True

    # ---- 第 2 级：再点 30 次 ----
    if verbose:
        print("    还是空，再点 30 次…")
    for _ in range(30):
        inp.click(P_SEL_PREV[0], P_SEL_PREV[1], wait=0.25)
    vs.frame(force=True)
    if has_agent(tries=3):
        if verbose:
            print(f"    恢复：「{current_agent(ui)}」")
        return True

    # ---- 第 3 级：关掉重开 ----
    if verbose:
        print("    还是空，关掉面板重开…")
    for _ in range(4):
        inp.key("esc", wait=1.4)
        vs.frame(force=True)
        if anchors.describe(vs) == "世界":
            break
    if not open_guide(ui):
        if verbose:
            print("    重开失败")
        return False
    vs.frame(force=True)
    ok = has_agent(tries=6)
    if verbose:
        print(f"    重开{'成功：「' + current_agent(ui) + '」' if ok else '后还是空'}")
    return ok


def find_in_grid(vs, name: str, region=(250, 150, 1700, 1050)):
    """在「选择代理人」网格里按**逐项**找名字。找不到返回 None。

    ## 为什么不用 `vs.find(name, region)`（2026-11-30，探针实测）

    这是「选不中」的**根因**。

    我写了个探针把网格逐屏 `items()` 全读出来：**59 个名字，一个不漏**。
    然后用同一套逻辑去查 20 个「选不中」的角色：

    ```
    在网格里（15 个）：叶瞬光 安东 希希芙 柳 格莉丝 比利 爱丽丝 真斗
                       知更鸟 耀嘉音 艾莲 莱卡恩 伊德海莉 悠真 星徽·比利
    不在网格里（ 5 个）：卡芙卡 11号 奥菲丝&鬼火 席德 扳机
    ```

    **15 个明明在，`select_agent` 却报「滚了 41 屏都没找到」。**

    差别就在这里：`vs.find(name, region)` 是把区域里的文本**合并后做子串匹配**，
    而卡片上名字旁边还有等级/属性/稀有度，OCR 很容易把「丽娜」和「Lv.60」
    连成一个 item —— 那时 `find("丽娜")` 仍然命中，但**如果反过来是先读到
    名字再加前缀（比如「⊞ 丽娜」），或者名字被拆成两段，就会漏**。

    `items()` 拿的是**每个 OCR 框自己的文本**，粒度对得上卡片。

    ## 匹配规则

    · 完全相等 -> 命中
    · 目标名是某个 item 的**前缀或后缀**，且 item 长不超过目标 +4 个字
      （容忍「丽娜Lv60」「↗丽娜」这种粘连）-> 命中
    · 用 `core.agent_name.lenient_match` 兜底（中点/全角/错字）

    ## 返回

    item 本身（带 `cx`/`cy`/`text`），调用方拿 `cy - 60` 点卡片。
    """
    from core.agent_name import lenient_match

    best = None
    for it in vs.items(region):
        t = (it.get("text") or "").strip()
        if not t or len(t) > len(name) + 4:
            continue
        hit = (t == name
               or (len(name) >= 2 and (t.startswith(name) or t.endswith(name)))
               or lenient_match(t, name)
               # **OCR 会把长名字截断**（2026-11-30，奥菲丝&鬼火那次）：
               #
               # ```
               # 网格里读到的：'奥菲丝&「'
               # 库里叫的：    '奥菲丝&鬼火'
               # ```
               #
               # 「鬼火」被读成了一个括号 —— 所以**任何基于整串的比较都失效**。
               # 用**前 3 个字**当前缀：`'奥菲丝&「'.startswith('奥菲丝')`。
               #
               # 3 个字在角色库里已经足够特有（64 个角色，前缀重复的只有
               # 「比利 / 星徽·比利」这种，而那个由 `lenient_match` 处理）。
               or (len(t) >= 3 and len(name) >= 3 and t[:3] == name[:3]))
        if not hit:
            continue
        # 多个命中时取**最靠上**的（网格从上往下排，第一个就是它）
        if best is None or it.get("cy", 0) < best.get("cy", 0):
            best = it
    return best


def wait_grid(vs, want_open: bool, timeout: float = 4.0) -> bool:
    """等网格变成 `want_open` 状态。返回最终是否达成。

    ## 为什么要轮询（2026-11-30，换判据之后立刻踩的）

    换成「稀有度标签密度」判据之后，`⊞ 没打开「选择代理人」` 出现了 ——
    **点完立刻查，面板还在动画，标签一个都没渲染出来。**

    看一眼就判，**不管用哪个判据都会错**：标题文字在动画期间读不到，
    稀有度标签同理。**唯一的办法是等。**

    ## 参数

    · `want_open=True`  —— 等它**出现**（点 ⊞ 之后）
    · `want_open=False` —— 等它**消失**（点了卡片之后）

    `want_open=False` 时给一个**下限**：至少要观察到一次「开着」才开始等关，
    否则「一开始就没开」会被当成「已经关了」。
    """
    import time as _t
    t0 = _t.time()
    seen = False
    while _t.time() - t0 < timeout:
        vs.frame(force=True)
        now = grid_is_open(vs)
        if now:
            seen = True
        if now == want_open:
            if want_open or seen:
                return True
        _t.sleep(0.35)
    return False


def grid_is_open(vs) -> bool:
    """「选择代理人」网格现在是开着的吗。

    ## 为什么不能判标题文字（2026-11-30，奥菲丝&鬼火那次）

    原来是 `vs.find("选择代理人", (0, 0, 1920, 400))` ——
    而失败现场的 `ocr.tsv` 里**明明有** `(386,220) 选择代理人`。

    也就是说：**面板在动画中（刚开/刚关那几帧）标题读不到**，
    于是判据一会儿真一会儿假。实测同一段重试代码：

    ```
    第 1 次：点 @(608,645) 后网格关了 ✔      <- 误判
    第 2 次：点 @(608,645) 网格还开着
    第 3 次：点 @(608,645) 网格还开着
    ```

    ## 现在判什么

    **稀有度标签的密度**。网格里每张卡都有一个 `S`/`A`/`B` 单字标签，
    一屏通常 6~12 个；而养成指南页上**没有**这种东西。

    取 ≥3 个就算开着 —— 阈值得低，因为滚到边缘时可能只剩一两个在视野里。
    """
    # **两个信号取「或」**（2026-11-30，第三次修）。
    #
    # 过程：
    #   ① 原判据：`find("选择代理人")` —— 面板动画期间标题读不到 -> 误判「关了」
    #   ② 换成稀有度标签密度 -> **更糟**：`⊞ 没打开` 连等 5 秒都判不出来
    #      （那些 `S` 徽章是图形化的，OCR 时有时无）
    #
    # **用一个更差的判据把原来能用的路堵死，是净损失。**
    #
    # 所以现在两个都算：**标题读到了 或 稀有度标签够密**，都认为开着。
    # 这严格**不弱于**原判据 —— 原来能开的地方现在照样能开，
    # 只在「标题读不到但标签读得到」这个新情形下多认出一些。
    try:
        if vs.find("选择代理人", (0, 0, 1920, 400)):
            return True
    except Exception:
        pass

    cnt = 0
    try:
        for it in vs.items((250, 150, 1700, 1050)):
            t = (it.get("text") or "").strip()
            if t in ("S", "A", "B"):
                cnt += 1
    except Exception:
        return False
    return cnt >= 3


def grid_names(vs, region=(250, 150, 1700, 1050)) -> set:
    """当前这一屏网格里所有「像名字」的文本。只用于诊断/跳过。"""
    out = set()
    for it in vs.items(region):
        t = (it.get("text") or "").strip()
        if 2 <= len(t) <= 12 and _is_real_agent(t):
            out.add(t)
    return out


def select_agent(ui: Ui, name: str, max_scroll: int = 80) -> bool:
    """在养成指南里切到指定角色。

    ## 实现：用 ⊞ 网格按名字点

    **不再靠顶部那条选择条的右箭头** —— 实测从「挽昼」往右点，
    **第 2 次就进空槽了**（那条条不是所有角色平铺，中间有空位）。

    ⊞ 打开的是「选择代理人」网格，名字是水平文本，`find` 得到、点得中。

    ## 流程

    1. 点 ⊞ @(1715, 55)
    2. 滚到顶
    3. 逐屏找目标名字 → 找到就点
    4. 点完验证 `current_agent()` 变了

    ## 找不到的原因

    **不要默认「这个角色没有攻略」** —— 用户实测：全部角色都有攻略，
    找不到是**滚动漏读**（原来一次滚 4 格会跳过整行，而且截帧太早）。

    现在步长减半 + 等画面停稳。真找不到才返回 False。
    """
    vs, inp = ui.vs, ui.inp
    vs.frame(force=True)

    # **早退前先确认「我在养成指南页」**（2026-12-01，第三个「假成功」）。
    #
    # 实测：工具说「已经是「凯撒」」并返回 True，**而屏幕上是丽娜**。
    # 因为 `current_agent()` 读的是「养成指南顶部」那块区域，
    # **而当时游戏在代理人选择页** —— 它读到脏数据，判成「已经是凯撒」。
    #
    # 同一个病今天出现三次：
    #   ① `open_guide` 判据命中装备页上的「代理人攻略」按钮 -> 假成功
    #   ② 训练页只滚 12 下（实际要 26）-> 下半页永远读不到
    #   ③ 这里：在非指南页读名字 -> 读到什么都信
    #
    # **共同点：判据没绑定「我在哪一页」。**
    #
    # 现在：锚点必须是「养成指南」相关，才允许早退；否则老老实实走完整流程。
    _at_guide = False
    try:
        from core import anchors as _A
        _pg = _A.describe(vs)
        # **只有「养成指南」算「在指南页」**（2026-12-01 修的）。
        #
        # 第一版我写成：
        #     _at_guide = ("养成指南" in _pg) or ("**代理人列表**" in _pg)
        #
        # 而「代理人列表」**是另一个页面**（选代理人那个大图页）——
        # 于是从那里调用时会判成「已经在指南页」，跳过 `open_guide`，
        # 直接去点那个页面上不存在的 `⊞`，报「⊞ 没打开选择代理人」。
        #
        # **把两个不同的页面当成同一个，等于没判。**
        _at_guide = "养成指南" in _pg
    except Exception:
        _at_guide = True          # 锚点不可用时退回原行为（别把功能弄挂）

    # **不在指南页就自己进去**（2026-12-01）。
    #
    # 原来 `select_agent` 假设「调用方已经站在养成指南页上」——
    # 而实测：从代理人选择页直接调它，它会去点那个页面上不存在的 `⊞`，
    # 报「⊞ 没打开选择代理人」，然后返回 False。
    #
    # **多一层「我先进去」不多余** —— 而且它比调用方各自记得先
    # `open_guide()` 更可靠（今天已经因为「调用方忘了前置」踩过好几次）。
    if not _at_guide:
        try:
            if open_guide(ui):
                vs.frame(force=True)
                from core import anchors as _A2
                _at_guide = "养成指南" in _A2.describe(vs)
        except Exception:
            pass

    cur = current_agent(ui) if _at_guide else ""
    if _at_guide and _is_real_agent(cur) and (
            cur == name or name in cur or cur in name):
        print(f"  已经是「{cur}」")
        return True

    # ---- 先关掉可能开着的「养成材料计算」面板 ----
    # 那个面板有自己的 X @(1455,129)，开着的时候 ⊞ 点不动
    # （实测：面板开着时点 ⊞，「选择代理人」没出现）。
    vs.frame(force=True)
    txt = vs.text((300, 80, 1700, 300))
    if "养成材料计算" in txt and "已根据游戏内培养建议" in txt:
        print("  先关掉「养成材料计算」面板")
        xh = vs.find("X", (1350, 80, 1600, 200))
        if xh:
            inp.move(xh["cx"], xh["cy"])
            time.sleep(0.25)
            inp.click(xh["cx"], xh["cy"], wait=2.0)
            vs.frame(force=True)

    # ---- 打开 ⊞ 网格 ----
    #
    # **网格已经开着就直接用，别再点 ⊞**（2026-11-30，批量扫角色时踩的）。
    #
    # `⊞` 是**开关**不是「打开」：网格开着时点它 = **关掉**。
    #
    # 批量扫 64 个角色时实测：第 11 个「卡芙卡」滚了 41 屏没找到，
    # **网格留在底部开着**；第 12 个开始，每个都点 ⊞ -> 全把它关掉 ->
    # **连续 53 个角色报「⊞ 没打开「选择代理人」」**，
    # 而那时网格本来是开着的。
    #
    # 这不是「这个角色没攻略」，是**上一步的残留状态**。
    #
    # 判据：顶部有「选择代理人」这几个字 = 网格开着。
    vs.frame(force=True)
    if vs.find("选择代理人", (0, 0, 1920, 400)):
        print("  「选择代理人」已经开着，直接用（不点 ⊞）")
    else:
        print(f"  点 ⊞ @{P_SEL_GRID} 打开选择代理人")
        inp.move(P_SEL_GRID[0], P_SEL_GRID[1])
        time.sleep(0.25)
        inp.click(P_SEL_GRID[0], P_SEL_GRID[1], wait=2.5)
        try:
            vs.wait_still(quiet=0.4, timeout=3.0)
        except Exception:
            time.sleep(0.5)
        vs.frame(force=True)

        # **回退成原来的判据**（2026-11-30，我引入的回归）。
        #
        # 我一度换成 `wait_grid(want_open=True, timeout=5)` —— 结果
        # **`柳` / `真斗` 从「能读」变成「滚了 81 屏都没找到」**。
        #
        # 原因：`wait_grid` 里的 `grid_is_open` 靠「稀有度标签 S/A/B 密度」，
        # 而那些徽章是**图形化**的，OCR 时有时无 —— 于是「网格没打开」被误判，
        # `return False` 直接把能用的路堵死。
        #
        # **用一个更差的判据替换能用的判据，是净损失。已回退。**
        if not vs.find("选择代理人", (0, 0, 1920, 400)):
            print("    ✘ ⊞ 没打开「选择代理人」")
            return False

    # ---- 滚到顶 ----
    inp.move(900, 600)
    time.sleep(0.2)
    for _ in range(15):
        inp.wheel(6, wait=0.3)
    vs.frame(force=True)

    # ---- 逐屏找目标名字 ----
    #
    # **一屏只滚 2 格，而且等画面停稳再读**（真机反馈：滑太快会漏）。
    #
    # 原来 `inp.wheel(-4, wait=1.0)`：
    #   · 一次 4 格 —— 网格一行大概 2~3 格，**一次就跳过一整行**，
    #     那一行里的角色**永远不会被读到**
    #   · 只等 1.0 秒 —— 列表还在惯性滚动时 `frame()` 截到的是**花屏**，
    #     OCR 出来是残字或噪音
    #
    # 用户实测：佩洛伊斯**在面板里**（全部角色都有攻略），
    # 但工具报「网格里没找到」。就是这两条一起造成的。
    #
    # 现在：`-2`（和一行高度重叠，不会跳行）+ 等 `wait_still` 真的停住。
    # `max_scroll` 从 20 提到 40 —— 步长减半，覆盖范围不变。
    last_sig = ""
    _same = 0
    # **一屏只滚 1 格**（2026-11-30，用户提示后改的）。
    #
    # 原来 `wheel(-2)` + `wait=1.0`。用户看日志后说：「会不会又是因为你滚得太快
    # 导致一整行都被略过了」。
    #
    # 网格一行大概 2~3 格 —— `-2` 已经接近一行高度，**只要实际行高比你估的小，
    # 就会整行跳过**。而 `-1` 一定小于一行，最坏情况是同一行读两次（去重就行）。
    #
    # 代价是屏数翻倍；`max_scroll` 从 40 提到 80 覆盖同样的范围。
    # **慢一点，但不会漏。**
    for k in range(max_scroll + 1):
        if k > 0:
            inp.move(900, 600)
            inp.wheel(-1, wait=1.4)
            # **等列表真的停住**再截帧。`wait_still` 失败就退回固定等待
            # （老版本 OneDragon 上它可能抛）。
            try:
                vs.wait_still(quiet=0.35, timeout=2.5)
            except Exception:
                time.sleep(0.45)
            vs.frame(force=True)

        sig = vs.text((250, 250, 1650, 1000))
        if k > 0 and sig == last_sig:
            # **连续 3 次一模一样**才认为到底了（2026-11-30）。
            # 原来 1 次就 break —— 而面板重算时会出现「这一帧还没更新」，
            # 于是**在一屏还没读到的位置提前退出**。
            _same += 1
            if _same >= 3:
                break
        else:
            _same = 0
        last_sig = sig

        # **搜索区域放宽**（2026-11-30）：原来 (250,250)-(1650,1000)，
        # 网格第一行可能挨着 y=250 被切掉，最后一行也可能超出 1000。
        hit = find_in_grid(vs, name)
        if hit:
            # 点卡片再验证。**失败要重试** —— 原来点一次不中就 `return False`，
            # 而「点了但读到的是空」多半是**那一帧 OCR 没稳定**，再点一次就好。
            #
            # 三次机会，每次重新找卡片位置（列表可能被上一次点击带动了一下）。
            for attempt in range(3):
                vs.frame(force=True)
                h = find_in_grid(vs, name) or hit
                # **要点卡片，不是点名字文字** —— 名字在卡片下方约 55px，
                # 实测点名字那行不选中（点完读到「空」）。
                tx = h["cx"]
                ty = h["cy"] - 60
                # **别点出网格**：网格上边界附近 `cy-60` 会到标题栏上，
                # 那里点下去什么也不会发生（读数还是空）。
                ty = max(ty, 200)
                print(f"    第 {k + 1} 屏找到「{name}」名字 @({h['cx']},{h['cy']})"
                      f"，点卡片 @({tx},{ty})"
                      + (f"（第 {attempt + 1} 次）" if attempt else ""))
                # **按「网格关没关」判点没点中**（2026-11-30）。
                #
                # 单字名（「柳」「雅」「照」）会在别处文本里也出现 ——
                # `find_in_grid` 可能匹配到非卡片的文字，点下去什么也没发生，
                # 而那时**网格还开着**。
                #
                # 原来只看「读到的名字对不对」，于是失败后重试时网格已经
                # 被 `current_agent` 的滚顶带动、名字跑到别的 y —— 越试越偏。
                #
                # 现在：**三个 y 偏移逐个试，网格一关就说明点中了**。
                got = ""
                # **x 也要搜**（2026-11-30，奥菲丝&鬼火那次）：
                # 长名字（`奥菲丝&鬼火`）的卡片更宽，OCR 框的中心不一定在
                # 卡片的可点区域里 —— 三个 y 偏移都试完还点不中时，
                # 换 x 再试一轮。
                # **点完判「网格开没开」用 `grid_is_open`，不用标题文字**
                # （2026-11-30，奥菲丝&鬼火那次定案的 —— 标题在动画期间读不到）。
                #
                # 而且判完**立刻决定**，中间不调 `current_agent` ——
                # 它会把网格滚回顶部，把「找到的位置」作废。
                for _dx in (0, -50, 50):
                    for dy in (-60, 0, 60):
                        cx0 = h["cx"] + _dx
                        cy0 = max(h["cy"] + dy, 200)
                        inp.move(cx0, cy0)
                        time.sleep(0.22)
                        inp.click(cx0, cy0, wait=2.2)
                        try:
                            vs.wait_still(quiet=0.4, timeout=2.5)
                        except Exception:
                            time.sleep(0.5)
                        vs.frame(force=True)
                        if not vs.find("选择代理人", (0, 0, 1920, 400)):
                            print(f"      点 @({cx0},{cy0}) 后网格关了 ✔")
                            break
                        print(f"      点 @({cx0},{cy0}) 网格还开着，换偏移再试")
                    vs.frame(force=True)
                    if not vs.find("选择代理人", (0, 0, 1920, 400)):
                        break
                # **点完要等名字读出来** —— 实测点中后立刻读会拿到「中」这种噪声
                # （面板在重算，OCR 还没稳定）。轮询几次。
                for _k in range(10):
                    time.sleep(0.8)
                    vs.frame(force=True)
                    _g = current_agent(ui)
                    if _is_real_agent(_g):
                        got = _g
                        break
                if _is_real_agent(got) and (got == name or name in got
                                            or got in name):
                    print(f"    ✔ 已切到「{got}」")
                    # 等它重算（智能计算有延迟）
                    for _ in range(6):
                        try:
                            vs.wait_still(quiet=0.4, timeout=1.5)
                        except Exception:
                            time.sleep(0.4)
                        if "养成材料" in vs.text((600, 380, 1800, 1080)):
                            break
                        time.sleep(0.5)
                    return True
                print(f"    点了但读到的是「{got or '空'}」"
                      + ("，重试…" if attempt < 2 else ""))
                # 网格可能已经关了 -> 重新打开再找
                vs.frame(force=True)
                if not vs.find("选择代理人", (0, 0, 1920, 400)):
                    inp.move(P_SEL_GRID[0], P_SEL_GRID[1])
                    time.sleep(0.25)
                    inp.click(P_SEL_GRID[0], P_SEL_GRID[1], wait=2.2)
                    vs.frame(force=True)
            print(f"    ✘ 点了 3 次都没切到「{name}」")
            # **存失败现场**（2026-11-30）：日志只会说「读到的是空」，
            # 而「点完之后画面上到底是什么」永远缺 —— 查奥菲丝&鬼火时
            # 我单独写了两次诊断脚本才看到，那件事不该每次重做。
            try:
                from core import fail_capture
                fail_capture.capture(vs, "选不中", name,
                                     {"尝试": "3 次 × 9 个偏移"})
            except Exception:
                pass
            return False

    print(f"    ✘ 滚了 {max_scroll + 1} 屏都没找到「{name}」")
    try:
        from core import fail_capture
        fail_capture.capture(vs, "网格里没找到", name,
                             {"扫过的屏数": max_scroll + 1})
    except Exception:
        pass
    # **报一下网格里到底有几个名字** —— 这能立刻区分
    # 「我们漏读了」和「这版真的没有它的攻略」。探针那次就是靠这个定案的。
    try:
        _n = len(grid_names(vs))
        print(f"      当前这屏网格里读到 {_n} 个名字（最后停在这里）")
    except Exception:
        pass
    print(f"      可能：① 名字 OCR 读残了 ② 面板还没加载完 ③ 真的没有攻略")
    print(f"      重跑一次通常就好 —— 别据此判断这个角色没攻略")
    # 关掉网格，别把它留在打开状态
    inp.key("esc", wait=1.4)
    vs.frame(force=True)
    return False


def read_detail(ui: Ui) -> dict:
    """读当前「养成材料明细」页。

    ## 布局（实测两屏，列位置不一样）

    ```
    代理人技能升级              1,187,500      ← 节标题（左）+ 丁尼（右）
    养成材料    所需    已有    仍需获取        ← 表头
    基础电击芯片  12     0      12
    进阶电击芯片  75     0      75
    ```

    挽昼那屏：材料名 x≈895　所需 x≈1243　已有 x≈1404　仍需 x≈1565
    丽娜这屏：材料名 x≈634　所需 x≈1043　已有 x≈1203　仍需 x≈1365

    **差一两百像素 —— 所以列位置必须从表头动态取，不能写死。**

    ## 做法

    1. 找表头行（含「所需」「已有」「仍需获取」），记下三列的 x
    2. 每个数字按「离哪个列锚点最近」归类
    3. 节标题 = 左侧不是数字、不是表头、不在材料名列的文本
    """
    import re

    vs = ui.vs
    vs.frame(force=True)
    items = vs.items((0, 0, 1920, 1080))

    def txt(it) -> str:
        return (it.get("text") or "").strip()

    def cx(it) -> int:
        return int(it.get("cx") or 0)

    def cy(it) -> int:
        return int(it.get("cy") or 0)

    out: dict = {"分节": [], "角色": ""}

    # ---------- ① 找表头，拿三列的 x 锚点 ----------
    # **表头要选「列标签最多」的那一行，不是 y 最小的那一行。**
    #
    # 踩过：页面上有一句说明文字 `所需材料与仓库内材料按照最高稀有度合成计算`，
    # 它含「所需」而且 y 比真表头小（544 vs 862）。
    # 我原来取 `min(cy)` 当表头行 → 只凑到 1 个列标签 → 直接返回空。
    #
    # 现在按 y 分组，**每组里能凑齐几个标准列名**，取最多的那组。
    heads = [it for it in items if "所需" in txt(it) or "仍需" in txt(it)
             or txt(it) in ("已有", "养成材料")]
    if not heads:
        return out

    groups: dict[int, list] = {}
    for it in heads:
        y = cy(it)
        k = next((kk for kk in groups if abs(kk - y) <= 25), y)
        groups.setdefault(k, []).append(it)

    def cols_of(group: list) -> dict:
        c = {}
        for it in group:
            t = txt(it)
            # **只认「等于」或「短标签」** —— 长句子里的「所需」不算
            if t in ("所需", "所需：", "所需:"):
                c["所需"] = cx(it)
            elif t in ("仍需获取", "仍需", "仍需获取："):
                c["仍需"] = cx(it)
            elif t == "已有":
                c["已有"] = cx(it)
            elif t == "养成材料":
                c["材料"] = cx(it)
        return c

    best = {}
    for g in groups.values():
        c = cols_of(g)
        if len(c) > len(best):
            best = c
    col = best
    if len(col) < 3:
        return out

    anchors = [(k, v) for k, v in col.items() if k != "材料"]

    def which_col(x: int) -> str:
        """这个数字属于哪一列（取最近的锚点）。"""
        best, bd = "", 10 ** 9
        for k, ax in anchors:
            d = abs(x - ax)
            if d < bd:
                best, bd = k, d
        return best if bd < 220 else ""

    name_x = col.get("材料", min(v for _, v in anchors))

    # ---------- ② 角色名（左侧，材料表上方）----------
    # **角色名只在「顶部角色牌」和「左下角」找，不要在材料表区域乱找** ——
    # 踩过：`read_detail` 把「进阶物理芯片」当成角色名了（材料行也在那个 x 范围里）。
    SKIP_ROLE = ("RANK", "WIKI", "养成", "材料", "明细", "计算", "方案",
                 "补充", "代理人技能", "代理人升级", "芯片", "组件", "认证章",
                 "记录", "数据", "残蜕", "舞鞋", "引擎", "驱动", "推荐")
    for _reg in ((640, 120, 1000, 200), (250, 850, 660, 940)):
        for it in vs.items(_reg):
            t = txt(it)
            if not t or any(k in t for k in SKIP_ROLE):
                continue
            # **允许数字**（BUG-001）：真角色里有「11号」。
            if re.fullmatch(r"(?=.*[\u4e00-\u9fa5])[\u4e00-\u9fa5·0-9]{1,12}", t):
                out["角色"] = t
                break
        if out["角色"]:
            break

    # ---------- ③ 按 y 聚类成行 ----------
    rows: dict[int, list] = {}
    for it in items:
        t = txt(it)
        if not t:
            continue
        y = cy(it)
        key = next((k for k in rows if abs(k - y) <= 22), y)
        rows.setdefault(key, []).append(it)

    section = None
    for y in sorted(rows):
        line = sorted(rows[y], key=cx)
        texts = [txt(x) for x in line]

        # 表头行跳过
        if "所需" in texts and "仍需获取" in texts:
            continue

        # **丁尼（5 位以上的数字）不算列数据** ——
        # 它是一个大额货币，出现在节标题行右侧。
        # 我原来把它当「仍需获取」列的数字，导致节标题行被判成材料行、
        # 然后因为 `section is None` 被整行丢弃（实测「代理人技能升级」那一行就这么没了）。
        nums = []
        money = ""
        for x in line:
            v = txt(x)
            if not re.fullmatch(r"[\d,]+", v):
                continue
            if len(v.replace(",", "")) >= 5:
                money = v
                continue
            c = which_col(cx(x))
            if c:
                nums.append((c, v))

        # 材料名：在材料名列左边那一带、不是数字
        names = [x for x in line
                 if cx(x) <= name_x + 260 and not re.fullmatch(r"[\d,]+", txt(x))
                 and "所需" not in txt(x) and "仍需" not in txt(x)]

        # ---------- 节标题行 ----------
        if names and not nums:
            head = txt(names[0])
            if any(k in head for k in ("代理人", "技能", "音擎", "驱动盘",
                                       "核心", "晋升", "等级")):
                section = {"节": head, "丁尼": money, "材料": []}
                out["分节"].append(section)
            continue

        # ---------- 材料行 ----------
        if nums and names:
            # **材料名要把碎片拼起来**（真机实测）。
            #
            # 原来只取 `names[0]` —— 而 OCR 会把一个名字拆成几段
            # （图标里的碎字、名字被断成两截）。取第一个碎片就得到：
            #
            #     e     所需 90　已有 2　仍需 88
            #     a     所需 45　已有 7　仍需 38
            #
            # 而 `e` 那行的数字和上面「特化以太芯片」**一模一样** ——
            # 同一行被读成了两个名字，于是缺口里多一条查不到的材料。
            #
            # 现在按 x 从左到右拼。中间的空白用空串（中文名字本来就没空格）。
            # **逐段处理：先查别名，再丢掉图标碎片，最后拼**。
            #
            # 真机实测（佩洛伊斯）看到的是：
            #
            #     e特化以太芯片   所需 90　已有 2　仍需 88
            #     a高维数据：深蚀回路  所需 45　已有 7　仍需 38
            #     CC「仓鼠笼」访问器   所需 2　已有 2　仍需 0
            #
            # 也就是：**名字左边粘着一个图标碎片**（`e` / `a` / `CC`）。
            # 只拼不筛的话，`e特化以太芯片` 和 `特化以太芯片` 会被当成
            # **两个材料**，同一个需求算两遍（电量直接翻倍）。
            #
            # 处理顺序很关键：
            #   ① 先查 `OCR别名` —— `CC` 是「「仓鼠笼」访问器」的有效读法，
            #      先丢碎片就会把这条映射丢掉
            #   ② 映射后**仍是 1~3 个纯英文字母**的，才当图标碎片丢弃
            #   ③ 剩下的按 x 顺序拼
            try:
                import json as _j
                from pathlib import Path as _P
                _M = _j.loads((_P(__file__).parent / "materials.json")
                              .read_text(encoding="utf-8"))
                _ALIAS = _M.get("OCR别名") or {}
            except Exception:
                _ALIAS = {}

            _parts = []
            for _x in sorted(names, key=cx):
                _t = txt(_x).strip()
                if not _t:
                    continue
                _t = _ALIAS.get(_t, _t)          # ① 先查别名
                if re.fullmatch(r"[A-Za-z]{1,3}", _t):
                    continue                      # ② 还是纯字母碎片 -> 丢
                _parts.append(_t)
            # ③ **去重** —— 真机实测：
            #
            #     CC「仓鼠笼」访问器
            #
            # 图标碎片 `CC` 和真名 `「仓鼠笼」访问器` **都**映射成同一个字符串，
            # 拼起来变成 `「仓鼠笼」访问器「仓鼠笼」访问器`。
            # 同一行里不会有同名的两样东西，重复的一律丢掉。
            _parts = list(dict.fromkeys(_parts))
            _nm = "".join(_parts).strip()
            ent = {"材料": _nm}
            for c, v in nums:
                ent[c] = int(v.replace(",", ""))
            if section is not None:
                section["材料"].append(ent)
            else:
                # **节标题滚出屏幕了** —— 材料还在，但不知道属于哪一节。
                # 先扔进「_未归属」，由 read_detail_all 挂到「上一次见到的节」下面。
                #
                # 踩过：原来这里是 `if section is not None` 才收，
                # 结果滚到「核心技」时标题已经滚上去了，
                # **核心技的材料全被归到了上一节「代理人技能升级」里。**
                out.setdefault("_未归属", []).append(ent)

    return out



def read_detail_all(ui: Ui, max_scroll: int = 40) -> dict:
    """**滚着读完整个「养成材料明细」**（一节一节读到底）。

    实测：明细页一屏只放得下 1~2 节（代理人升级&晋升 / 技能升级 / …），
    不滚动只能读到第一节 —— 属性也就推不出来（芯片在第二节）。

    滚动信号和扫角色列表一样：**画面文本没变 = 滚到底了。**
    """
    vs, inp = ui.vs, ui.inp
    merged = {"分节": [], "角色": ""}
    seen_sections: set[str] = set()
    last_sig = ""

    # **滚轮跟着鼠标位置走** —— 实测不先把鼠标移到面板里，`wheel` 完全无效
    # （试过 wheel(-4)、PageDown、方向键，文本长度一直是 217 不变）。
    #
    # 面板的可滚动区域大约在 x 620~1700、y 380~1050（看截图量的）。
    # **不要在这里按 ESC！**
    #
    # 我原来写了「如果看到『所需』但没有『养成材料』就按 ESC 关弹窗」——
    # 但**「养成材料明细」页本身就是有『所需』没『养成材料』**，
    # 结果连按两次 ESC 把整个养成指南面板关掉了。
    #
    # 材料详情的 tooltip 是「点材料行才弹」的，正常流程不会出现；
    # 真出现了也不该在滚动循环之前处理。
    inp.move(1200, 600)
    time.sleep(0.3)

    # **先滚到顶** —— 面板会记住上一次的滚动位置。
    # 实测：上次停在「技能升级」那一节，这次直接从那读，
    # **「代理人升级&晋升」（认证章）和「音擎强化&进阶」（音擎组件）整节都丢了**，
    # 而它们恰好在上面。
    for _ in range(15):
        inp.wheel(6, wait=0.28)
    vs.frame(force=True)

    for i in range(max_scroll + 1):
        if i > 0:
            inp.move(1200, 600)          # 每次都确保鼠标在面板内
            # **和选角色一样：一屏只滚 2 格 + 等画面停稳**。
            #
            # 原来 `wheel(-4, wait=1.5)` —— 一次 4 格。材料明细页一行
            # 高度也就 2~3 格，**一次就跳过一整行**，那一行的材料
            # 永远不会出现在任何一帧里 —— 缺口就少算一样东西。
            #
            # 这个坑和 `select_agent` 是同一个（真机反馈「滑太快会漏」），
            # 只是这里更隐蔽：漏了材料不会报错，只会让缺口看起来小一点。
            inp.wheel(-2, wait=1.2)
            try:
                vs.wait_still(quiet=0.35, timeout=2.5)
            except Exception:
                time.sleep(0.45)
            vs.frame(force=True)

        vs.frame(force=True)
        sig = vs.text((600, 380, 1800, 1080))
        if i > 0 and sig == last_sig:
            # **滚不动了要说出来**（BUG-021，2026-11-29）。
            #
            # 这个 break 是「画面不再变化」—— 可能是**真滚到底了**，
            # 也可能是**页面还在加载 / 卡住了**。两种情况都会走到这里，
            # 而原来**一句提示都没有** —— 少读了几节谁也不知道。
            #
            # 而攻略数据是「读缺口」的唯一来源，少一节 = 那几个材料永远
            # 不会出现在缺口里。
            _secs = len(merged.get("分节") or [])
            print(f"  · 滚到第 {i} 屏时画面不再变化（已读到 {_secs} 节）")
            if i < max_scroll:
                print(f"    如果这个角色还有更多分节，说明**没读全** —— 重跑一次")
            break
        last_sig = sig

        d = read_detail(ui)
        if d.get("角色") and not merged["角色"]:
            merged["角色"] = d["角色"]

        # **丢掉「名字等于角色名」的行** —— 「音擎强化&进阶」那一节的材料表里
        # 有一条是音擎本体（用来精炼/改造），名字恰好就是角色名
        # （实测：挽昼的音擎叫「挽昼」，被当成材料 32 个）。
        _self = merged.get("角色") or ""
        if _self:
            for _sec in d.get("分节") or []:
                _sec["材料"] = [m for m in (_sec.get("材料") or [])
                                if (m.get("材料") or "").strip() != _self]

        # **先记住「上一节」是哪个**（E32）。
        #
        # 下面那个「无主材料挂到上一次见到的节」用的是 `merged["分节"][-1]` ——
        # 而这一帧可能**刚刚追加了新节**（标题先滚进视野），于是 `[-1]`
        # 指向的是**新节**，而孤儿材料其实属于**上一节**。
        #
        # 结果：上一节的最后几个材料被挂到下一节标题下面，
        # 看起来「这一节多了几样不该有的东西」。
        _prev_last = merged["分节"][-1] if merged["分节"] else None

        added = False
        for sec in d.get("分节") or []:
            key = sec.get("节") or ""
            if key in seen_sections:
                # 同一节再次出现（滚动重叠）→ 合并材料
                for tgt in merged["分节"]:
                    if tgt.get("节") == key:
                        have = {m.get("材料") for m in tgt.get("材料") or []}
                        for m in sec.get("材料") or []:
                            if m.get("材料") not in have:
                                tgt["材料"].append(m)
                                added = True
                        break
            else:
                merged["分节"].append(dict(sec))
                seen_sections.add(key)
                added = True

        # **无主材料挂到「上一次见到的节」下面**
        # 滚动的方向是「标题先出现，材料后出现」，
        # 所以「材料出现时标题已滚走」= 它属于刚才那一节。
        _orphan = d.get("_未归属") or []
        if _orphan:
            # **挂到「上一节」，不是「最后一节」**（E32）
            tgt = _prev_last
            if tgt is not None:
                have = {m.get("材料") for m in tgt.get("材料") or []}
                for m in _orphan:
                    if m.get("材料") not in have:
                        tgt["材料"].append(m)
                        added = True

        if not added and i > 0:
            break

    return merged


def main() -> int:
    ap = _Parser(
        description="读游戏内「养成指南 → 养成材料明细」（官方材料缺口）")
    ap.add_argument("--json", action="store_true", help="输出 JSON")
    ap.add_argument("--out", default="", help="写到文件")
    args = ap.parse_args()

    vs, inp = Vision(), Input()
    ui = Ui(vs, inp)
    ui.start()

    print("进「养成指南」…")
    if not open_guide(ui):
        # **4 = 到不了目标界面**，不是 3（选不中角色）（BUG-018，2026-11-29）。
        #
        # 这两个码处理方式**相反**：
        #   3 选不中角色 -> 换个角色名再试（有用）
        #   4 到不了界面 -> 换名字没用，得看路径/界面（重试一万次也没用）
        #
        # 原来报 3，自动化会去**换角色名重试** —— 方向完全错。
        return 4

    print("切到「养成材料明细」…")
    if not switch_to_detail(ui):
        print("  ✘ 切不过去，可能是别的 tab")
        return 4

    # **用 `read_detail_all`，不是 `read_detail`**（BUG-002，2026-11-29）。
    #
    # `read_detail()` 只读**当前一屏** —— 它自己的 docstring 都写着
    # 「明细页一屏只放得下 1~2 节」。而 `zzz_gap` 用的是 `read_detail_all()`
    # （滚动读全）。于是**同一角色、两个工具读到不同的分节** ——
    # `zzz_guide` 的 CLI 输出会比 `zzz_gap` 少几节，看着像「这个角色没那些材料」。
    #
    # 攻略数据是「读缺口」的唯一来源，**完整性优先于速度**。
    d = read_detail_all(ui)

    # **一个分节都没读到 = 读失败，不是「需求为 0」**（BUG-006，2026-11-29）。
    #
    # `read_detail_all()` 有两条路径会返回空结构：
    #   · 找不到表头            -> `if not heads: return out`（L687 附近）
    #   · 表头凑不齐三列        -> `if len(col) < 3: return out`（L717 附近）
    #
    # 而 `main` 原来**两个分支都直接 return 0** —— 于是
    # 「这个角色什么都不要」和「页面没加载出来」**长得一模一样**，
    # 下游拿到空分节会当成「已毕业」。
    #
    # 8 = 读不到数据。**放在两个分支之前**，`--json` 和人类文本都受保护。
    if not (d.get("分节") or []):
        print()
        print("  ✘ **一个分节都没读到** —— 这不是「没有需求」，是读失败")
        print("     可能原因：明细页没加载出来 / 表头没凑齐三列 / 认错了区域")
        print("     重跑一次；连续失败就把当前截图发出来看看。")
        return 8
    if args.json or args.out:
        s = json.dumps(d, ensure_ascii=False, indent=2)
        if args.out:
            Path(args.out).write_text(s, encoding="utf-8")
            print(f"已写入 {args.out}")
        if args.json:
            print(s)
        return 0

    print()
    print(f"角色：{d.get('角色') or '?'}")
    for sec in d["分节"]:
        print()
        print(f"【{sec['节']}】" + (f"  丁尼 {sec['丁尼']}" if sec["丁尼"] else ""))
        if not sec["材料"]:
            print("  （本屏没读到材料行，可能要滚动）")
            continue
        print(f"  {'材料':<18}{'所需':>6}{'已有':>6}{'仍需':>6}")
        for m in sec["材料"]:
            print(f"  {m['材料']:<18}{m.get('所需','?'):>6}"
                  f"{m.get('已有','?'):>6}{m.get('仍需','?'):>6}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
