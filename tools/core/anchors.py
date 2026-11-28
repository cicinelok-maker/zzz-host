"""界面锚点：用「必须有这些文字」判定当前处于哪个界面。

为什么需要
==========
之前多次出现「以为在仓库，其实在商城」这类假成功。
根因是只看了某个特征就去动作，没有校验整体状态。

本模块给每个界面定义一组**必须同时存在**的文字锚点，
缺任何一个都不认这个状态。
"""
from __future__ import annotations

from dataclasses import dataclass

from .vision import Region
from .locate import R_SKILL_ROW as _R_SKILL_ROW, SKILL_LEVEL_PAT as _SKILL_LEVEL_PAT

# ---------- 常用区域 ----------
R_TITLE = (0, 0, 900, 220)            # 左上角标题（含仓库计数）
R_GRID = (100, 250, 1400, 900)        # 网格区域
R_DETAIL = (1400, 180, 1910, 960)     # 右侧详情面板
R_PANEL = (1100, 100, 1910, 1000)     # 筛选面板
R_BOTTOM = (700, 990, 1920, 1080)     # 底部按钮提示
R_MENUBAR = (0, 950, 1920, 1080)      # 主菜单底部图标栏（标签在 y≈1035）
# 大世界左下角：Tab 快捷轮盘 + 相机 常驻（不受任务状态影响）
R_BOTTOM_LEFT = (0, 940, 620, 1080)
# 快捷手册页签栏（大世界按 F2 打开）。y≈180，五个页签横排
R_COMPENDIUM_TAB = (700, 140, 1680, 230)
# 恶名狩猎 boss 详情页（点材料「[获取]恶名狩猎」传送过来的界面）
# 特征：「剩余奖励次数」「周期剩余时间」「挑战奖励」
R_HUNT_DETAIL = (300, 950, 1800, 1060)
# 「更多功能」面板（主菜单点「更多」进来）
R_MORE_MENU = (400, 180, 1600, 900)
# 代理人筛选面板（代理人列表右上角漏斗）
R_AGENT_FILTER = (1250, 20, 1850, 980)
# 养成指南（全屏，加载约 3 秒）
R_GUIDE = (200, 30, 1800, 400)
R_HUNT_TITLE = (600, 150, 1400, 350)


@dataclass
class Anchor:
    """一个界面的判定条件"""
    name: str
    region: Region                   # 检查区域
    must: tuple[str, ...] = ()       # 必须同时存在的关键词
    forbidden: tuple[str, ...] = ()  # 出现任何一个就否定
    note: str = ""
    # **至少存在一个**的关键词（RT-REPORT 柱 2）。
    #
    # `must` 是 AND 语义。但有些界面的特征词**不总是同时出现** ——
    # 比如大世界的「快捷轮盘」「相机」在移动/战斗时会隐藏，
    # 于是 must 全中永远不成立 → 明明在世界里，`describe()` 却说「未知界面」。
    any_of: tuple[str, ...] = ()

    #: **必须匹配的正则**（全都要中）。给「有结构性特征」的界面用（RT-05）。
    #:
    #: 为什么需要：底部 tab 标签在**三个 tab 上都有**，
    #: 「技能页」原来只靠 `must=("技能",)` + **锚点顺序**消歧 ——
    #: 装备页的 DRIVER 一漏读，技能页就抢注，然后在错的页面上点。
    #: 而技能行有「1012」这种「当前/上限」编号，是**正向唯一证据**。
    must_re: tuple[str, ...] = ()

    def match(self, vision) -> bool:
        import re as _re
        txt = vision.text(self.region)
        if any(f in txt for f in self.forbidden):
            return False
        if not all(m in txt for m in self.must):
            return False
        if self.any_of and not any(a in txt for a in self.any_of):
            return False
        if self.must_re and not all(_re.search(r, txt) for r in self.must_re):
            return False
        return True


# ---------- 已知界面 ----------
ANCHORS: list[Anchor] = [
    # ===== 排序原则：子界面 / 更具体的状态排在前面 =====
    # 否则父界面的锚点会抢先命中，状态就永远停在父界面。
    Anchor("驱动盘定制", (0, 0, 1920, 120), must=("驱动盘定制",),
           note="从装备页点盘位进入"),

    Anchor("强化面板", (0, 200, 1920, 1000), must=("阶段添加", "升级")),

    Anchor("技能详情", (0, 0, 1920, 120), must=("简略描述",),
           note="单个技能的详情页（有简略描述/描述/属性）"),

    Anchor("技能强化面板", (400, 130, 1200, 220), must=("技能强化",),
           note="技能升级确认面板（显示等级N→M和材料）"),

    Anchor("调律界面", (0, 900, 1920, 1080), must=("调律×",),
           forbidden=("调律获得",),
           note="音像店调律主界面（底部有调律×01/×10）"),

    Anchor("调律结果", (0, 0, 1920, 500), must=("调律获得",),
           note="调律产出结果页"),

    # 代理人列表与装备页顶部都显示「代理人攻略」，
    # 区别在于装备页有音擎槽（DRIVER 字样）。所以：
    #   代理人列表 = 有代理人攻略 且 无 DRIVER
    #   装备页     = 环形区有「等级N」标签（DRIVER 可有）
    # 代理人详情/技能详情页顶部也有「代理人攻略」，
    # 所以要用它们独有的底部按钮（培养建议/操作教学/技能强化）来排除
    # 排除词必须在锚点区域内才有效！
    # 「简略描述」在 (300,50)，落在 (0,0,1920,400) 内；
    # 而「培养建议」在 y≈1000，区域外，写了也没用。
    # **真机实测（RT-REPORT 柱 2 / 最小修复第 3 条）：技能页和基础页 100%
    # 到不了，因为它们被上面那个「代理人列表」抢注了。**
    #
    # 角色详情页（技能/基础 tab）顶部同样显示「代理人攻略」，
    # 而 `detect()` 是**按列表顺序取第一个命中** —— 代理人列表在前，就总是它赢。
    #
    # 修法：把这两个更具体的锚点排在前面。
    # 它们的 must 用该页独有的词（技能页有技能名，基础页有基础属性名），
    # 这些词不会出现在代理人选择网格上，所以：
    #   · 在技能页/基础页 → 命中这两个（具体）
    #   · 在代理人列表     → 仍然落到下面的「代理人列表」
    # **只可能更准，不会把原来认对的页面认错。**
    # **装备页必须排在技能页/基础页前面**（2026-11-27）。
    #
    # 它们三个都是「角色详情页的三个 tab」，顶部都有「代理人攻略」。
    # 原来靠 技能页/基础页 里的 `forbidden=("DRIVER",)` 区分 ——
    # 而那要求区域覆盖到 DRIVER 的位置，等于近全屏，单锚点 0.9 秒。
    #
    # 现在让装备页用 `must=("DRIVER",)` 先认领，另外两个就不需要那个大区域了。
    Anchor("装备页", (900, 300, 1850, 950), must=("DRIVER",),
           forbidden=("驱动盘定制", "仓库["),
           note="装备 tab：环形区有 DRIVER 标签（音擎槽）"
                "**必须排在技能页/基础页前面**"),

    # **实测（2026-11-26）**：这两个锚点第一版写的是
    #   技能页 must=("普通攻击","闪避") —— **这两个词在技能页上根本不存在**，
    #     只有数字（技能等级）和底部标签。
    #   基础页 must=("生命值","攻击力","防御力") + region x<1400 ——
    #     `攻击力` 在 x≈1456，**被区域切掉了**，所以 must 全中永不成立。
    #
    # 实测得到的判别词：
    #   技能页 = 有「影画」，**没有 DRIVER**
    #   基础页 = 有「生命值/攻击力/防御力」，**没有 DRIVER**
    #   装备页 = 有 DRIVER（它自己的锚点）
    # **区域收到最小**（性能）。原来为了查 `forbidden=("DRIVER",)` 用了
    # 近全屏区域 —— 单这一个锚点就要 **0.96 秒**（profile 实测，占全部 8.14s 的 12%）。
    #
    # 现在「装备页」排在前面，它用 `must=("DRIVER",)` 先把装备页认领掉，
    # 所以这里不需要再查 DRIVER 了。区域只要覆盖
    #   影画 @(137,951)   技能 @(1402,995)
    # 两个词就够 → 2.05M 像素降到 0.2M，快约 10 倍。
    # 同理：只要覆盖 生命值@(1088,542) 攻击力@(1456,541) 防御力@(1087,594)
    Anchor("基础页", (1020, 500, 1520, 640), must=("生命值", "攻击力", "防御力"),
           note="角色详情-基础 tab（必须排在「代理人列表」前面）"),

    # **判据只用底部「技能」标签**（2026-11-27 实测）。
    #
    # 试过用 `影画` 当判别词，但**它只在全屏 OCR 下能读对** ——
    # 裁到任何子区域都会变成 `田`（OCR 模型对这种美术字敏感）。
    # 而全屏区域光这一个锚点就要 0.96 秒。
    #
    # 现在的做法：靠**锚点顺序**消除歧义 ——
    #   装备页（DRIVER）先认领
    #   基础页（生命值/攻击力/防御力）再认领
    #   剩下的带「技能」标签的才是技能页
    # 这样区域只要盖住底部标签行（1440x80 = 11 万像素），20 倍快。
    # **不再靠锚点顺序消歧**（RT-05）。
    #
    # 原来 `must=("技能",)` 查的是底部 tab 行 —— 而「技能」这个标签
    # **三个 tab 上都有**。装备页的 DRIVER 一漏读、基础页三属性漏一个，
    # 技能页就抢注，`go_to` 变成「0 次点击就说到了」，
    # 然后上层按技能页坐标点核心技 —— 实际点在装备页/基础页上。
    #
    # 现在用**正向唯一证据**：技能行有「当前/上限」编号（1012、0812…），
    # 那是只有技能页才有的。模式来自 `locate.SKILL_LEVEL_PAT`，和
    # `skill_cells()` 共用同一份 —— 别写两处。
    Anchor("技能页", _R_SKILL_ROW, must_re=(_SKILL_LEVEL_PAT,),
           note="角色详情-技能 tab（判据=技能行的「当前/上限」编号）"),

    # **不要把 `DRIVER` 放进这里的 forbidden**（BUG-021）。
    #
    # 本锚点的区域是 `(0, 0, 1920, 400)`（只覆盖屏幕上半），
    # 而 `DRIVER` 是**音擎槽的固定标签**，挂在 y≈620 那一行
    # （见下面「套装网格」那条的注释，`slots.py` 里 CX,CY=1345,620）。
    #
    # 排除词的判据是「区域内出现它就不算这个界面」——
    # 而它根本不在区域内，所以**这条排除永远命中不了**，
    # 等于没写。而一个永远不会触发的守卫比没有更糟：
    # 读代码的人会以为「DRIVER 出来就被挡住了」。
    #
    # 真要挡可以用区域外的信号，那时得先把区域扩大 —— 但那会让这个锚点
    # 和「套装网格」抢注，风险更大。所以这里只保留**区域内可见**的两个。
    Anchor("代理人列表", (0, 0, 1920, 400), must=("代理人攻略",),
           forbidden=("驱动盘定制", "简略描述"),
           note="代理人选择网格（排除词必须落在 0~400 里，DRIVER 在 620，不在这）"),

    # 注意：不能只靠「等级」标签——没装驱动盘的角色（比如猫又）环形区没有标签。
    # DRIVER 是音擎槽的固定标签，任何角色都有。
    Anchor("套装网格", R_PANEL, must=("选择",),
           forbidden=("稀有度", "驱动盘定制"),
           note="筛选里的套装弹窗（盖住了筛选面板）"),

    Anchor("筛选面板", R_PANEL, must=("稀有度",),
           forbidden=("驱动盘定制", "所选套装")),

    Anchor("驱动仓库", R_TITLE, must=("驱动仓库[",), forbidden=("稀有度",),
           note="驱动盘仓库列表（无筛选面板时）"),

    Anchor("音擎仓库", R_TITLE, must=("音擎仓库[",), forbidden=("稀有度",)),

    Anchor("主菜单", R_MENUBAR, must=("邮件", "成就", "绳网", "仓库"),
           note="底部图标栏（标签在 y≈1035，区域必须覆盖到）"),

    Anchor("战斗结果", (0, 0, 1920, 600), must=("挑战结果",)),

    # 大世界：必须用**常驻**文字。
    # 原来用「前往任务目标」（左上角任务指引）—— 那行字只有追踪任务时才出现，
    # 任务做完就消失，大世界会判成「未知界面」，整条导航链退化成超时等待。
    # 现在用左下角常驻的「快捷轮盘」+「相机」：
    #   快捷轮盘 (174,1035)
    #   相机     (129,979)
    # 两个都要求命中，单字容易被别的界面偶合。
    # 恶名狩猎 boss 详情页 —— 从材料弹窗点「[获取]恶名狩猎」传送过来。
    # **判据只用底部那一行**：「剩余奖励次数 N/3」+「周期剩余时间」，
    # 这两个任何 boss 都有，不依赖 boss 名（boss 名 OCR 会截断）。
    Anchor("恶名狩猎详情", R_HUNT_DETAIL,
           must=("剩余奖励次数",),
           forbidden=("调律", "驱动盘定制"),
           note="点材料[获取]传送过来。底部有「剩余奖励次数 N/3」和周倒计时。"
                "**判据只用一个词** —— 实测 OCR 把「周期剩余时间」读成「时间：04天03时」，"
                "前半截丢了，用长词会永远匹配不上（2026-11-26 踩过）。"),

    # 快捷手册：大世界按 F2 打开。
    # **只用页签栏，不用页内内容** —— 页里的字（特训目标等）会随页签切换消失，
    # 拿它当判据就是「前往任务目标」那个坑的第二次。
    Anchor("快捷手册", R_COMPENDIUM_TAB, must=("日常", "训练", "作战", "战术"),
           note="大世界按 F2；判据是五个页签里的四个（不含「目标」，那个词到处都有）"),

    # 代理人筛选面板（代理人列表右上角漏斗 @(1662,53)）
    Anchor("代理人筛选", R_AGENT_FILTER,
           must=("代理人筛选", "隐藏未拥有"),
           note="右上角漏斗打开。**「隐藏未拥有」ON = 只看已有的**，"
                "关掉 = 显示全部（未拥有的灰掉）。"
                "实测判据用「代理人筛选」+「隐藏未拥有」两个词，"
                "只用一个会被别的面板误判。"),

    # 「更多功能」面板（主菜单 → 更多）
    Anchor("更多功能", R_MORE_MENU,
           must=("更多功能", "绳匠笔记", "养成指南"),
           note="主菜单底部点「更多」@(317,1040)"),

    # 养成指南（全屏覆盖层，加载约 3 秒）
    # **判据用「养成材料计算」** —— 加载中的过渡画面只有一条 'Q'，
    # 用长词会等到超时。这个词一出现就说明真的加载完了。
    # **养成指南的方案视图**（左边「方案概览」/「补充建议」两个标签）
    # 里面有官方攻略：主属性 / 副属性推荐 / 音擎推荐 / 技能推荐 / 队伍 / 文字建议
    #
    # 和材料视图**互斥** —— 方案视图没有「养成材料计算」，材料视图没有「副属性推荐」。
    # 所以要排在材料视图前面判（更具体的先判）。
    # **判据必须用「技能推荐」而不是「副属性推荐」** ——
    # 实测滚下去之后「副属性推荐」会滚出屏幕，而「技能推荐」在右侧固定栏里一直在。
    # 用副属性推荐会导致滚动后判不出方案视图（踩过：明明在方案视图，describe 却说养成指南）。
    Anchor("养成指南方案", (200, 100, 1800, 1000),
           must=("技能推荐",),
           forbidden=("养成材料计算",),
           note="养成指南左边点「方案概览」或「补充建议」。"
                "官方攻略：主属性/副属性推荐/音擎推荐/技能推荐。"
                "**技能推荐是图标+数字，图标没文字只能读数字序列**。"),

    # **判据改成 `any_of`**（2026-11-26 实测）：
    # 原来 `must=("养成材料计算",)` 单靠一个词，而这页 OCR 会**间歇性漏它**
    # —— 站在指南页上重跑 `go_to("养成指南")` 花了 58.9 秒，
    # 就是因为 `_at()` 三帧里命中不到两帧，被当成「还没到」去重新导航。
    #
    # 用页面上**同时存在的三个稳定特征**任一命中即可：
    #   养成材料计算 @(913,224)   切换方案 @(1615,179)   方案概览 @(291,213)
    # 三个词都只在指南面板里出现（更多功能页只有「养成指南」这个按钮名）。
    Anchor("养成指南", R_GUIDE,
           must=(),
           any_of=("养成材料计算", "切换方案", "方案概览"),
           note="更多功能 → 养成指南 @(1133,474)。"
                "**这个面板 B 键关不掉，只有 ESC**。"
                "两个 tab（需要获取的材料 / 养成材料明细）都算这个状态。"),

    # **实测（2026-11-26，站在大世界里）**：画面上有
    #   HIA俱乐部 / JANUS QUARTER / 快捷导航 / 区域信息 / 区域切换
    # 但**没有「快捷轮盘」也没有「相机」** —— 原来 must 那两项永不成立，
    # 于是 `describe()` 一直说「未知界面」，`reset_to_world` 永远「回不去世界」，
    # 每次导航都要再复位一次，白烧 20~30 秒（RT-REPORT 柱 2）。
    #
    # 改成 any_of：大世界 HUD 里任意一个出现就算。
    # forbidden 挡住主菜单/代理人页，避免抢注。
    Anchor("世界", (0, 20, 1920, 1080),
           must=(),
           any_of=("快捷导航", "快捷轮盘", "区域切换", "区域信息"),
           forbidden=("邮件", "成就", "绳网", "仓库[", "代理人攻略"),
           note="大世界：靠 HUD 特征词任一命中（快捷导航/区域切换/区域信息）"),
]


def detect_by_fingerprint(vision) -> str | None:
    """用界面指纹判定（比文字锚点可靠：靠区分度打分，不是命中一个词就认）。"""
    try:
        from . import fingerprint as fp
        data = fp.load()
        if not data:
            return None
        name, score, ok = fp.detect(vision, data)
        return name if ok else None
    except Exception:
        return None


def detect(vision, candidates: list[Anchor] | None = None) -> Anchor | None:
    """返回第一个匹配上的界面锚点。顺序即优先级。

    ## **不匹配 ≠ 出错了**（RT-25）

    原来这里 `except Exception: continue` —— 把「这个锚点不匹配」和
    「读画面时崩了」混成同一个结果 `None`。

    后果：OCR 挂了，`detect()` 照样返回 `None`，`describe()` 说「未知界面」，
    然后状态机开始**盲按 ESC**。用户看到的是「工具在乱点」，
    实际是 OCR 崩了 —— 而那个 `Exception` 被吞得一点痕迹都没有。

    现在：区分两种结束。
    · 全部锚点**正常判断但都不匹配** -> 返回 None（正常，就是未知界面）
    · 有锚点**抛了异常**且一个都没匹配上 -> 把异常抛出去（说明系统有问题）
    """
    errs: list[Exception] = []
    for a in (candidates or ANCHORS):
        try:
            if a.match(vision):
                return a
        except Exception as e:
            errs.append(e)
    if errs and len(errs) == len(candidates or ANCHORS):
        # 每一个都炸了 —— 那不是「界面不认识」，是**判断本身坏了**
        raise RuntimeError(
            f"所有 {len(errs)} 个锚点判断都抛异常（{type(errs[0]).__name__}: "
            f"{errs[0]}）—— 这多半是 OCR/截图出了问题，不是「未知界面」"
        ) from errs[0]
    return None


def is_(vision, name: str) -> bool:
    """**文字锚点优先，指纹兜底**（和 describe 保持一致）。

    **被遮挡时一律返回 False**（BUG-032）：
    此时读到的可能是别的程序的画面，任何「认出来了」都是假的。
    返回 False 会让调用方继续等/继续按 ESC —— 那才是对的。
    """
    if getattr(vision, "occluded", False):
        return False
    for a in ANCHORS:
        if a.name == name:
            if a.match(vision):
                return True
            # 文字没中，再看指纹（可能这个界面没有文字特征）
            return detect_by_fingerprint(vision) == name
    return False


def wait(vision, name: str, timeout: float = 10.0) -> bool:
    import time
    t0 = time.time()
    while time.time() - t0 < timeout:
        if is_(vision, name):
            return True
        time.sleep(0.15)
    return False


# 帧号 → describe 结果（只缓存最近若干帧）
_DESC_CACHE: dict = {}


def describe(vision) -> str:
    """**文字锚点优先，指纹兜底。**

    为什么改（2026-11-26）：指纹是「打分最近者」，文字锚点是「must 全中」。
    实测点「更多」后，文字锚点明明能命中「更多功能」，
    但 `state/fingerprints.json` 里没有这个新面板，指纹把它归成了
    「驱动盘拆解页」—— **精确的被模糊的盖住了。**

    指纹的定位应该是「文字锚点认不出时兜底」，不是「优先」。
    """
    # **被遮挡时要说真话**（BUG-032）。
    # 此时读到的可能是别的程序的画面，任何「认出来了」都是假的。
    if getattr(vision, "occluded", False):
        return "被遮挡"

    # **同一帧里重复问，直接给上次答案**（性能）。
    #
    # 实测 `describe()` 要 **14.7 秒** —— 它按顺序试约 20 个锚点，
    # 每个锚点一个**不同的区域**，每个区域各 OCR 一次。
    # 而 `Machine.state()` 在一次导航里会被调很多次（go_to 判状态、
    # run 判成败、verify 再判一次），**同一帧被反复问同一个问题**。
    #
    # 用 `_frame_key()` 做缓存键：`frame(force=True)` 会换 key，
    # 所以「新画面」自动失效，不会读到旧结论。
    vk = None
    try:
        # **用实例的唯一序号，不用 id()**（E12）。
        # `id()` 在对象回收后会被复用 -> 两个不同的 Vision 会串台。
        vk = (getattr(vision, "_uid", id(vision)), vision._frame_key())
    except Exception:
        pass
    if vk is not None:
        hit = _DESC_CACHE.get(vk)
        if hit is not None:
            return hit

    # **检测期间冻结帧** —— 这既是性能问题，更是**正确性问题**。
    #
    # `_cache_ms` 默认 120 毫秒，而 `describe()` 实测要 **14 秒**
    # （按顺序试约 20 个锚点，每个一个不同区域，各 OCR 一次）。
    # 也就是说：**同一次 `describe()` 里，第 1 个锚点和第 20 个锚点
    # 拿到的是不同的帧**。
    #
    # 这在界面切换的过渡动画里会给出自相矛盾的结论 ——
    # 前几个锚点在旧画面上判否，后面几个在新画面上判是。
    # `describe()` 应该回答「**这一帧**是什么界面」，不是「过去 14 秒里出现过什么」。
    #
    # 冻结后还有一个副产品：所有区域 OCR 共用同一帧，缓存全部命中。
    _old_cache_ms = getattr(vision, "_cache_ms", None)
    try:
        if _old_cache_ms is not None:
            vision._cache_ms = 10 ** 9          # 期间不再抓新帧
        a = detect(vision)                   # 精确：must 全中
        fp_name = None if a else detect_by_fingerprint(vision)   # 兜底：打分最近
    finally:
        if _old_cache_ms is not None:
            vision._cache_ms = _old_cache_ms

    out = a.name if a else (fp_name or "未知界面")
    if vk is not None:
        if len(_DESC_CACHE) > 32:
            _DESC_CACHE.clear()
        _DESC_CACHE[vk] = out
    return out


def at(vision, target: str, tries: int = 3, need: int = 2,
       gap: float = 0.12) -> bool:
    """**稳定确认**：连续采样 `tries` 帧，至少 `need` 帧认成 `target` 才算到。

    ## 为什么要统一（2026-11-27）

    同一个「过渡画面不能当真」的道理，在这个项目里**被独立发现了四次**，
    而每次的实现都不一样：

    | 位置 | 判法 | 问题 |
    |---|---|---|
    | `reset_to_world` 最初 | 单帧 | 过渡中间态误判 |
    | `machine._at` | 3 帧取 2 | ✔ 但写在自己的类里 |
    | `recovery._at_world` | 3 帧**全中** | 太严，OCR 抖一下就 False |
    | `pick_agent._describe_stable` | 取第一个非未知 | 最松，正是要防的 |

    现在只留这一份。

    ## 为什么是「多数决」而不是「全中」

    OCR 对同一个页面会**间歇性漏词**（实测技能页的「影画」偶尔读不出）。
    要求全中会因为一次抖动就判 False；只判一帧又会因过渡帧判 True。
    三帧取两帧两头都能挡住。
    """
    hits = 0
    for k in range(max(1, tries)):
        try:
            vision.frame(force=True)
        except Exception:
            pass
        if describe(vision) == target:
            hits += 1
        if k + 1 < tries:
            try:
                import time as _t
                _t.sleep(gap)
            except Exception:
                pass
    return hits >= max(1, need)