"""通用养成链条：指名 → 读缺口 → 排副本 → 出计划。

## 用户要的（2026-11-26 07:55）

> 现在有了官方的养成指南那别人是不是就能指名，扫角色，差缺口，
> 根据缺口材料刷本，然后升级了呢，而不是仅仅根据你对我的角色库的熟悉，
> 这个要打磨成通用的

## 现在链条长这样

```
① 指名        resolve_agent / 用户说名字
② 扫角色      zzz_who.py --scan          → 15 个（刚修好）
③ 读缺口      zzz_guide.py               → 官方所需的材料名 + 仍需数量
④ 排副本      本工具                      → 材料名 → 副本 + 次数 + 电量
⑤ 升级        zzz_core upgrade / zzz_daily
```

**③ 是这轮最大的改变**：以前缺口是自己算的（材料表 + 公式 + 库存），
现在直接读游戏（官方精确值，带真实库存）。

## ④ 为什么还需要一张表

游戏给了「缺什么」，**但没给「去哪刷」**。

不过「材料名 → 副本」是**规则推导**，不是按角色维护的知识：

```
初阶/高阶/执锋者认证章  → 实战模拟室·代理人晋升（{职业}演练）
特化{属性}芯片          → 实战模拟室·代理人技能（{属性}测试）
{职业}组件/增强型/特化型 → 实战模拟室·音擎改装（{职业}试验）
资深调查员记录          → 实战模拟室·基础材料（代理人经验）
高维数据：深蚀回路      → 专业挑战室
{boss材料}             → 恶名狩猎·{boss}
{套装}                 → 区域巡防·{副本}
```

**所以表是「材料类型 → 副本类型」的通用映射，不是「角色 → 一堆材料」。**
新增角色不用改表；只有新**材料类型**才需要加一行。

## 用法

```powershell
python tools/zzz_gap.py 挽昼              # 读游戏里的缺口，出刷本计划
python tools/zzz_gap.py 挽昼 --json
```
"""
from __future__ import annotations

import argparse
from core.cli import Parser as _Parser  # noqa: E402  —— 参数错误 exit 9（BUG-220）
import json
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

BASE = HERE.parent

# 职业 → 演练名
ROLES = ("强攻", "异常", "命破", "击破", "支援", "防护", "锋御")
# 属性 → 芯片名
# **属性 → 芯片名，从 materials.json 读，不在这里复制一份。**
#
# 踩过：这里原来写死了一份（「电」还写成「感电」），
# 而 materials.json 里已经改成「电击」了 —— **两份表漂移，查出来的副本名就不对。**
# 现在统一以 materials.json 为唯一来源。
def _chip_attr_map() -> dict:
    try:
        import json as _j
        from pathlib import Path as _P
        m = _j.loads((_P(__file__).parent / "materials.json").read_text(encoding="utf-8"))
        return (m.get("技能芯片") or {}).get("属性名") or {}
    except Exception:
        return {"物理": "物理", "火": "引燃", "冰": "冰结", "电": "电击",
                "以太": "以太", "风": "风蚀", "流明": "流明"}


CHIP_ATTR = _chip_attr_map()


# 实战模拟室的电量/产出（每次刷本 = 5 卡）
# **从中心配置读，不再在工具里写死**（audit_self 规则 2 / BUG-043 的前置）
try:
    from core.disc_cfg import THRESHOLDS as _TH
    CARD_BATTERY = int(_TH.get("card_battery", 20))
except Exception:
    CARD_BATTERY = 20
CARDS = 5
RUN_BATTERY = CARD_BATTERY * CARDS      # 100

PROD = {
    "认证章": 15,       # 每卡 3 × 5
    "芯片": 40,         # 每卡 8 × 5
    "音擎组件": 15,
    "角色经验": 15,
    "镀剂": 15,
}


def _load(name: str) -> dict:
    try:
        return json.loads((HERE / name).read_text(encoding="utf-8"))
    except Exception:
        return {}


def _agent_role_attr(agent: str) -> tuple[str, str]:
    """取角色的 定位 和 属性。取不到返回 ("", "")。"""
    try:
        from core.agent_cfg import cfg_of, element_of
        c = cfg_of(agent)
        role = (c.get("定位") or "").split("/")[0]
        return role, element_of(agent) or ""
    except Exception:
        return "", ""


def infer_role_attr(materials: list[str]) -> tuple[str, str]:
    """**从材料名反推角色的 定位 和 属性。**

    ## 为什么这是通用性的关键

    以前「这个角色是什么定位」要查 `disc_meta.json`（64 个手写角色）。
    不在库里就默认「强攻」—— **猜错了整份刷本计划都错。**

    但官方养成指南给的材料名里，**直接写着定位和属性**：
    ```
    初阶锋御认证章   → 定位 = 锋御
    高阶锋御认证章   → 定位 = 锋御
    执锋者认证章     → 定位 = 锋御（专属章名也能反查）
    特化以太芯片     → 属性 = 以太
    强攻组件         → 定位 = 强攻
    ```

    **所以不需要角色库 —— 从「游戏说缺什么材料」就能推出「这是什么角色」。**

    实测：挽昼 不在 disc_meta（默认猜强攻），但材料名写着「锋御认证章」
    → 正确推出 定位=锋御。

    Returns (定位, 属性)，推不出返回空串。
    """
    role = ""
    attr = ""

    # 专属认证章名 → 职业
    CERT = {
        "先行者": "强攻", "掌控者": "异常", "裁决者": "命破",
        "破阵者": "击破", "统御者": "支援", "捍卫者": "防护",
        "执锋者": "锋御",
    }

    for m in materials:
        t = str(m)
        if not role:
            for r in ("锋御", "命破", "强攻", "击破", "异常", "支援", "防护"):
                if r in t and "认证章" in t:
                    role = r
                    break
        if not role:
            for cn, r in CERT.items():
                if cn in t:
                    role = r
                    break
        if not role and "组件" in t:
            for r in ("锋御", "命破", "强攻", "击破", "异常", "支援", "防护"):
                if r in t:
                    role = r
                    break
        if not attr and t.endswith("芯片"):
            for a, cn in CHIP_ATTR.items():
                # 芯片名里是「引燃/冰结/感电」这种，反查回属性
                if cn in t:
                    attr = a
                    break
        if role and attr:
            break

    return role, attr


def where_to_farm(mat: str, role: str = "", attr: str = "") -> dict | None:
    """材料名 → 副本信息。查不到返回 None。

    Returns {"副本": str, "类型": str, "每次电量": int, "每次产出": int, "周本": bool}
    """
    m = mat.strip()

    # ============ 高维数据：先查对照表，查不到再往下走 ============
    #
    # **必须放在所有分支之前**（2026-11-28 修正）。
    #
    # `恶名狩猎_材料对照` 里错收了两个高维数据：
    #     拟造核心 -> 「征服者」      拳坠如陨 -> 恶名·装甲哈提
    # 但真机 `zzz_agent_plan --list` 显示「征服者」只在**专业挑战室**下
    # （恶名狩猎那 11 个 boss 里没有它），game8 也说 Conqueror 是
    # Expert Challenge 的 boss。**所以 RT-14 那条审计判断是错的**，
    # 我当时照着它修也错了 —— 现在用查证过的对照表盖过它。
    #
    # 表在 `dungeon_data.json` 的 `专业挑战室_高维数据对照`。
    #
    # **2026-11-30：对照表按 `--list` 真机名单重新校验过。**
    # 游戏当前的专业挑战室只有这 12 个 boss（存在 `_全部boss`）：
    #
    #   征服者 空域戒戍者 牲鬼·卫律使者 秽息行者·蝎骸 秽蚀·狛野真斗
    #   牲鬼·凶魁愚者 秽息蚀者·阿瓦鲁斯 伐木机 色雷斯人 多佩冈亚·简
    #   蛮横力士 汉斯·蓄能型
    #
    # 而表里原来有 4 条指向**不在这个名单里**的 boss（凶刑讣告/凶名讣告 ->
    # 恶名·杜拉罕、毁荡突进 -> 提丰·重击者型、殷红震慑 -> 祸首·通缉打手），
    # 多半是老版本删掉的 —— **那些比「缺一条」更危险**：`where_to_farm`
    # 会拼出一个点不中的目标名，用户看到「到不了目标界面」，真因却是表里写了
    # 个不存在的 boss。已经移到 `_已失效映射` 并注明原因。
    #
    # 现在表里留的 5 条，boss 名**全部**在 `--list` 的真机输出里。
    if "高维数据" in m:
        _hv = (_load("dungeon_data.json")
               .get("专业挑战室_高维数据对照") or {})
        _key = m.split("：", 1)[-1].split(":", 1)[-1].strip()
        _boss = _hv.get(_key) or _hv.get(m)
        # **返回前先校验这个 boss 还在不在游戏里**（2026-11-30）。
        #
        # `dungeon_data.json` 里有 `专业挑战室_全部boss` —— 那是从
        # `zzz_agent_plan.py --list` 读到的**真机名单**。
        #
        # 表里的映射可能是老版本留下的（实测有 4 条指向已删的 boss）：
        #
        #     凶刑讣告 -> 恶名·杜拉罕      毁荡突进 -> 提丰·重击者型
        #
        # 那种映射比「缺一条」更危险 —— 拼出来的目标名点不中，
        # 用户看到「到不了目标界面」，真因却是表里写了个不存在的 boss。
        #
        # 所以：**不在名单里 -> 当成 `缺子名`**，让调用方跳过，不硬拼。
        # **校验只做提示，不做拒绝**（2026-11-30 修正）。
        #
        # 我一度拿 `专业挑战室_全部boss` 当「游戏里的全部」，凡不在里面就把
        # `_boss` 置空 —— **那是错的**：那个名单是 `--list` 从「更换特训目标」
        # 面板读到的，**只是这个账号已解锁的**，没解锁的不会出现。
        #
        # 于是我把 4 条**正确**的映射当成失效删了：
        #   毁荡突进 -> 提丰·重击者型   殷红震慑 -> 祸首·通缉打手
        #   凶刑讣告 -> 恶名·杜拉罕     凶名讣告 -> 恶名·杜拉罕
        # 用户一句「045那个是材料名字到boss名字，是专业挑战室的boss」点醒的。
        #
        # 现在：映射照常返回（副本名是对的），只**额外标一个** `账号未解锁`，
        # 让调用方知道「名字对，但这个号大概率点不中」。
        _locked = False
        if _boss:
            _all = (_load("dungeon_data.json")
                    .get("专业挑战室_全部boss") or [])
            if _all:
                _bn = str(_boss).strip(chr(12300) + chr(12301)).strip()
                _known = {str(x).strip(chr(12300) + chr(12301)).strip()
                          for x in _all}
                if _bn not in _known:
                    _locked = True
                    print(f"  ⚠ 「{_key} -> {_boss}」的 boss 不在这个账号"
                          f"已解锁的专业挑战室名单里 —— 名字是对的，"
                          f"但传送大概会失败")
        if _boss:
            # **去掉书名号**（BUG-033，2026-11-29）。
            # 对照表里写的是 `「空域戒戍者」`（带书名号），直接拼成
            # `专业挑战室·「空域戒戍者」` —— **嵌套书名号**，游戏里点不中。
            _r = {"副本": f"专业挑战室·{str(_boss).strip(chr(12300) + chr(12301))}",
                  "类型": "高维数据",
                  "每次电量": 40, "每次产出": 5, "周本": False}
            if _locked:
                _r["账号未解锁"] = True
            return _r
        # 表里没有 -> 落到下面标 `缺子名`，**不猜**

    # ---------- 认证章（三档同名系）----------
    if "认证章" in m:
        # **实战模拟室必须带 `--mission`**（compendium 里它有 mission_list）
        from core.mission_map import mission_for as _mf
        return {"副本": "实战模拟室·代理人晋升", "类型": "认证章",
                "每次电量": RUN_BATTERY, "每次产出": PROD["认证章"], "周本": False,
                "mission": _mf("代理人晋升", role=role, attr=attr)}

    # ---------- 技能芯片 ----------
    if m.endswith("芯片"):
        # **不要再拼「（X测试）」后缀**（E23）。
        #
        # 原来这里返回 `实战模拟室·代理人技能（电击测试）` —— 那个后缀是
        # **臆造的**：真正的任务名是 `电流测试`（不是「电击」）。
        #
        # **我一度判错**：只看 `*.py` 就断言「本版 OneDragon 没有
        # `升温测试`/`电流测试`/`共鸣测试`」—— 它们其实在
        # `assets/game_data/compendium_data.yml` 里。**审计 E23 是对的。**
        #
        # 现在任务名统一走 `core/mission_map.py`（数据取自那个 yml），
        # 由 `where_to_farm` 返回 `mission` 字段交给 `farm_cmd`。
        #
        # 真正的机制是：
        #     mission_type_name = "代理人技能"（固定）
        #     mission_name      = **角色名**（不是芯片属性）
        # 见 `od_material_farm.py` 的 `ChargePlanItem(..., mission_name=...)`，
        # 以及它那句「实战模拟室-代理人技能：--mission 要传**角色名**」。
        #
        # 也就是说：**芯片副本不按属性分** —— 你刷哪个角色的技能材料，
        # 就用那个角色的名字。属性只影响「缺多少」的判定，不影响去哪个本。
        #
        # 后缀本身在 `farm_cmd` 里是**无害**的（它只做子串匹配 `代理人技能`），
        # 但它会误导人以为「有属性专用副本」。去掉。
        from core.mission_map import mission_for as _mf
        return {"副本": "实战模拟室·代理人技能", "类型": "芯片",
                "每次电量": RUN_BATTERY, "每次产出": PROD["芯片"], "周本": False,
                # 元素测试名（共鸣测试/电流测试/…）——
                # 不是角色名，也不是我之前臆造的「电击测试」
                "mission": _mf("代理人技能", role=role, attr=attr,
                               material=m)}

    # ---------- 音擎 ----------
    # **「音擎经验」不是音擎组件**（BUG-080，2026-11-29）。
    #
    # 原来的条件是 `("组件" in m) or ("音擎" in m) or ...` ——
    # 「音擎**经验**」里含「音擎」，于是被路由到「实战模拟室·音擎改装」，
    # 而那个副本**不掉经验**。刷了等于白刷。
    #
    # 先排除「经验」，再匹配「组件/音擎」。
    if "经验" in m:
        return {"副本": "实战模拟室·角色经验", "类型": "角色经验",
                "每次电量": RUN_BATTERY, "每次产出": PROD["角色经验"], "周本": False}
    if ("组件" in m) or ("音擎" in m) or m.endswith("模块"):
        from core.mission_map import mission_for as _mf
        return {"副本": "实战模拟室·音擎改装", "类型": "音擎组件",
                "每次电量": RUN_BATTERY, "每次产出": PROD["音擎组件"], "周本": False,
                "mission": _mf("音擎改装", role=role, attr=attr, material=m)}

    # ---------- 角色经验 ----------
    if "调查员记录" in m or "经验" in m:
        from core.mission_map import mission_for as _mf
        return {"副本": "实战模拟室·基础材料", "类型": "角色经验",
                "每次电量": RUN_BATTERY, "每次产出": PROD["角色经验"], "周本": False,
                "mission": _mf("基础材料", material=m)}

    # ---------- 镀剂 ----------
    if "镀剂" in m:
        from core.mission_map import mission_for as _mf
        return {"副本": "实战模拟室·基础材料", "类型": "镀剂",
                "每次电量": RUN_BATTERY, "每次产出": PROD["镀剂"], "周本": False,
                "mission": _mf("基础材料", material=m)}

    # ---------- boss 材料（恶名狩猎）----------
    #
    # **必须在「高维数据」泛匹配之前**（RT-14）。
    #
    # `dungeon_data.json` 的 boss 材料里，有几条名字**本身就是**
    # 「高维数据：拟造核心」「高维数据：拳坠如陨」——
    # 而下面的 `if "高维数据" in m` 是泛匹配，会先把它们吃掉，
    # 路由到「专业挑战室」。实测：
    #
    #     高维数据：拟造核心 -> 专业挑战室   （应为 恶名狩猎·「征服者」）
    #     高维数据：拳坠如陨 -> 专业挑战室   （应为 恶名狩猎·恶名·装甲哈提）
    #
    # 后果是**去刷错的副本**：材料不掉、电量白花，还丢掉周本优先。
    #
    # 具体名字优先于泛匹配 —— 这条规则在这里适用。
    # ---------- boss 材料（恶名狩猎）----------
    #
    # **踩过的坑**：`恶名狩猎_材料对照` 的结构是
    #     {boss: {"材料": "刻命残蜕", "类别": ..., "来源": ...}}
    # 我原来写 `if m in mats` —— mats 是 dict，`in` 查的是 key（"材料"/"类别"/"来源"），
    # **永远匹配不上 value**，所以「刻命残蜕」查不到。
    # 正确写法：`mats.get("材料") == m`。
    ddata = _load("dungeon_data.json")
    boss_map = (ddata.get("恶名狩猎_材料对照") or {})
    for boss, info in boss_map.items():
        if isinstance(info, dict) and info.get("材料") == m:
            # **同样校验 boss 还在不在名单里**（2026-11-30）。
            # `恶名狩猎_全部boss` 是从 `zzz_agent_plan.py --list` 读到的真机名单。
            # 表里的映射可能是老版本留下的 —— 拼出来点不中就变成「到不了目标界面」。
            _all = (ddata.get("恶名狩猎_全部boss") or [])
            if _all:
                _bn = str(boss).strip(chr(12300) + chr(12301)).strip()
                _known = {str(x).strip(chr(12300) + chr(12301)).strip() for x in _all}
                if _bn not in _known:
                    print(f"  ⚠ 恶名狩猎表里「{boss}」不在游戏当前的名单里 —— 当成缺子名")
                    boss = ""
            return {"副本": f"恶名狩猎·{boss}", "类型": "boss材料",
                    "每次电量": 60, "每次产出": 2, "周本": True}

    # ---------- 高维数据 / 专业挑战室 ----------
    #
    # **现在有对照表了**（2026-11-28 查证，写进 dungeon_data.json）。
    # 「高维数据：X」掉它的 boss 是固定的：
    #     拟造核心 -> 「征服者」        凶刑讣告 -> 恶名·杜拉罕
    #     拳坠如陨 -> 蛮横力士          深蚀回路 -> 「空域戒戍者」
    #     喋血秽羽 -> 牲鬼·卫律使者     淬刺蚀芯 -> 秽息行者·蝎骸
    #
    # 表里没有的仍然标 `缺子名` —— **不猜**。补法就是往那张表里加一条。
    if "高维数据" in m:
        # **这里不要再查一遍对照表**（BUG-092，2026-11-30）。
        #
        # 上面（L208 那边）已经查过**同一张表、同样的 key**：
        #
        #     _hv   = _load("dungeon_data.json")["专业挑战室_高维数据对照"]
        #     _key  = m.split("：")[-1]...
        #     _boss = _hv.get(_key) or _hv.get(m)
        #     if _boss: return ...
        #
        # 能走到这里，说明**第一处那次 `_boss` 是空的**。
        # 而两处用的是**同一份数据**（`ddata` 也是 `_load` 出来的），
        # 所以**再查一遍一定还是空** —— 下面那个 `if _boss:` 分支是**死代码**。
        #
        # （死分支比「重复」更糟：读的人会以为「这两处可能查到不同结果」。）

        # **这里只能给出「专业挑战室」这个大类，给不出具体是哪个挑战**。
        #
        # 真要刷必须先有「材料 → 具体挑战」的对照表，而
        # `dungeon_data.json` 里**没有**这张表（查过）。
        #
        # 后果：`farm_cmd("专业挑战室", n)` 会 raise ValueError（P0-3 之后
        # 它会对缺子名的情况大声报错，而不是拼个残缺命令去刷错本）。
        # 调用方（`zzz_gap --run` / `zzz_daily`）已经接住并跳过，
        # 但**计划表里应该提前标出来**，而不是等刷的时候才发现。
        return {"副本": "专业挑战室", "类型": "高维数据",
                "每次电量": 40, "每次产出": 5, "周本": False,
                "缺子名": True}


    # ---------- 驱动盘套装 ----------
    # 权威来源是 `disc_meta.json` 的「套装副本」（zzz_farm_plan 也用这张），
    # 不是 materials.json —— 我原来假设 materials.json 有「驱动盘.副本」，
    # **实际只有「盘」和「镀剂」两个 key，没有套装映射。**
    dmeta = _load("disc_meta.json")
    set_dungeon = (dmeta.get("套装副本") or {})
    if m in set_dungeon:
        return {"副本": f"区域巡防·{set_dungeon[m]}", "类型": "驱动盘",
                "每次电量": 60, "每次产出": 2, "周本": False}

    return None


def _leave_to_world(ui) -> None:
    """**把游戏送回大世界**，然后停掉 Ui。尽力而为，失败不抛。

    ## 为什么必须有这一步（2026-11-29 实测）

    这个工具要读「养成指南」，而**养成指南是主菜单深处的一个面板**。
    读完如果不管，游戏就停在那一屏 —— 下一个工具会：

        [recovery] 回大世界失败（当前界面：养成指南）

    实测：`zzz_gap 凯撒` 之后紧接着 `zzz_level up --agent 凯撒`，
    它花了 **443 秒**在恢复上，最后报「读不到材料数量」。

    **责任在 `zzz_gap`** —— 它借了游戏的界面却没还。
    """
    try:
        from core import anchors as _A
        from core.machine import Machine as _M
        cur = _A.describe(ui.vs)
        if cur in ("世界", "装备页"):
            return
        if _M(ui, verbose=False).go_to("世界"):
            print(f"  （已把游戏送回大世界，原来停在「{cur}」）")
        else:
            print(f"  ⚠ 没能回到大世界（当前「{_A.describe(ui.vs)}」）"
                  f"—— 下一个工具可能要自己恢复")
    except Exception as e:
        print(f"  ⚠ 收尾时出错：{type(e).__name__}: {e}")
    finally:
        try:
            ui.stop()
        except Exception:
            pass


def plan(agent: str) -> dict:
    """读游戏里的缺口 → 排副本 → 出计划。

    **读完一定把游戏送回大世界**（`_leave_to_world`，走 try/finally）——
    原来它借了「养成指南」这一屏却从 5 个返回点都不还。
    """
    from core import Vision, Input, Ui

    vs, inp = Vision(), Input()
    ui = Ui(vs, inp)
    ui.start()
    try:
        return _plan_inner(ui, agent)
    finally:
        _leave_to_world(ui)


def _plan_inner(ui, agent: str) -> dict:
    """`plan()` 的内层 —— **调用方保证 ui 已经 start()，且会负责收尾**。"""
    import zzz_guide

    role, attr = _agent_role_attr(agent)

    if not zzz_guide.open_guide(ui):
        return {"ok": False, "error": "到不了养成指南"}

    # **确认面板显示的是不是你要的角色，不是就切过去。**
    #
    # 养成指南有状态 —— 停在上一次选中的角色。不处理就会拿别人的缺口当你的，
    # 而且**完全不会报错**（用户会以为那就是自己的清单）。
    #
    # ## 之前为什么放弃了自动切
    #
    # 切完读不到名字，以为是切换失败。**实际是页面被滚走了** ——
    # 养命指南右侧是一个长页面，顶部角色牌滚出视野后 `current_agent()`
    # 会读到正文（实测返回 `'玩偶驻场时间较长'`）。
    #
    # 现在 `current_agent()` 会先滚回顶部再读，所以自动切可以恢复。
    _shown = zzz_guide.current_agent(ui)
    try:
        from core.agent_name import canonical_agent as _canon
        _want = _canon(agent)
        _got = _canon(_shown) if _shown else ""
    except Exception:
        _want, _got = agent, _shown or ""

    # **`_confirmed` 是「导航时确认过的角色名」**（BUG-108，2026-11-29）。
    #
    # 实测 `zzz_gap 佩洛伊斯 --json` 返回 `"角色": "算"` —— 而同一份日志里
    # 明明写着「✔ 已切到「佩洛伊斯」」。原因：`角色` 取的是
    # `read_detail_all()` 的 **OCR 反读**（L450），而导航那一步**已经知道**是谁了。
    #
    # **已经确认过的事实，不该再从画面反读一遍。** 反读会错，而且错了
    # `ok: true` 还照给 —— 下游拿着「算」这个角色名去查表，全空。
    _confirmed = ""
    if _got and (_got == _want or _want in _got or _got in _want):
        print(f"  面板确认是「{_shown}」")
        _confirmed = _shown
    else:
        print(f"  面板当前是「{_shown or '读不到'}」，切到「{agent}」")
        if not zzz_guide.select_agent(ui, agent):
            return {"ok": False,
                    "error": (f"切不到「{agent}」（面板停在「{_shown or '读不到'}」）。\n"
                              f"  养成指南只覆盖当期有攻略的角色（约 46 个），"
                              f"这个角色可能没有官方攻略。")}
        # **切完要确认**：不确认就往下走，等于赌「点中了对的那个」。
        _after = zzz_guide.current_agent(ui)
        try:
            from core.agent_name import canonical_agent as _canon2
            _ok_after = bool(_after) and _canon2(_after) == _want
        except Exception:
            _ok_after = bool(_after) and (_want in _after or _after in _want)
        if not _ok_after:
            return {"ok": False,
                    "error": (f"点了「{agent}」但面板确认不了"
                              f"（读到「{_after or '读不到'}」）。\n"
                              f"  **不往下走了** —— 拿错角色的缺口去刷本是白烧电量。")}
        print(f"  ✔ 已切到「{_after}」")
        _confirmed = _after
        # **这里不要再调一次**（BUG-091，2026-11-30）。
        #
        # 原来这里有一次 `switch_to_detail(ui)`（**返回值丢掉**），
        # 下面（缩进 4 的）又有一次 `if not switch_to_detail(ui)`。
        # 于是走这个分支时**连调两次** —— 第二次可能把已经切好的
        # 明细页**顶回别的页**，然后下面那次判断就失败，报「切不到明细」。
        #
        # 切页面是幂等但**不是无害**的：它要点击、要等，还可能点到别的按钮。

    if not zzz_guide.switch_to_detail(ui):
        return {"ok": False, "error": "切不到养成材料明细"}

    # **滚动读全** —— 一屏只放 1~2 节，不滚就读不到技能芯片（属性也就推不出）
    detail = zzz_guide.read_detail_all(ui)
    # **用导航时确认的名字，不用 OCR 反读的**（BUG-108）。
    # 反读会把「佩洛伊斯」读成「算」—— 而 `ok: true` 照给，下游拿它查表全空。
    got = _confirmed or detail.get("角色") or "?"

    # **优先用材料名反推定位/属性** —— 不依赖角色库
    _all_mats = []
    for _sec in detail.get("分节") or []:
        for _m in _sec.get("材料") or []:
            if _m.get("材料"):
                _all_mats.append(_m["材料"])
    _r2, _a2 = infer_role_attr(_all_mats)
    if _r2:
        role = _r2
    if _a2:
        attr = _a2

    rows = []
    for sec in detail.get("分节") or []:
        for m in sec.get("材料") or []:
            left = m.get("仍需")
            if not left:
                continue                      # 已满足，跳过
            name = m.get("材料") or ""
            w = where_to_farm(name, role, attr)
            if not w:
                rows.append({"材料": name, "仍需": left, "副本": "（查不到）",
                             "次数": 0, "电量": 0, "周本": False,
                             "节": sec.get("节", "")})
                continue
            runs = -(-left // max(1, w["每次产出"]))
            rows.append({
                "材料": name, "仍需": left, "副本": w["副本"],
                "类型": w["类型"], "次数": runs,
                "电量": runs * w["每次电量"], "周本": w["周本"],
                "节": sec.get("节", ""),
                # 「专业挑战室」这种只有大类、没有具体副本名的，标出来
                "缺子名": bool(w.get("缺子名")),
                # **实战模拟室的子任务名**（元素测试 / 职业演练 / 专项）。
                # 不传的话 `od_material_farm` 会 exit 2（它强制要求）。
                "mission": w.get("mission") or "",
            })

    # **同一副本的多个材料要合并**（BUG-109，2026-11-29）。
    #
    # 实测：「基础以太芯片 仍需 20」和「进阶以太芯片 仍需 23」都路由到
    # **同一个副本**「实战模拟室·代理人技能」+ 同一个 mission。
    # 原来每个材料一行，`总电量 = sum(每行电量)` —— **同一个副本被算了两遍**。
    #
    # 而刷一次那个副本**同时产出两种材料**。所以：
    #   次数 = **取最大**（不是求和），材料名合并展示
    #
    # 这是「计划表电量虚高」的直接原因 —— 用户照它刷会发现电量根本用不完。
    _merged: dict = {}
    for r in rows:
        key = (r["副本"], r.get("mission") or "")
        if key not in _merged:
            _merged[key] = dict(r)
            _merged[key]["材料"] = [r["材料"]]
            continue
        m0 = _merged[key]
        m0["材料"].append(r["材料"])
        # 次数取最大：刷 N 次同时满足两者，不是 N+M 次
        if r["次数"] > m0["次数"]:
            m0["次数"] = r["次数"]
            m0["电量"] = r["电量"]
        m0["仍需"] = max(m0["仍需"], r["仍需"])
    for r in _merged.values():
        if isinstance(r["材料"], list):
            r["材料"] = " / ".join(r["材料"])
    rows = list(_merged.values())

    # 周本优先（次数有限），其次按电量从少到多
    rows.sort(key=lambda r: (not r["周本"], r["电量"]))

    return {
        "ok": True, "角色": got, "定位": role, "属性": attr,
        "分节": detail.get("分节") or [], "行": rows,
        "总电量": sum(r["电量"] for r in rows),
    }


def do_farm(rows: list[dict], max_elec: int = 240, run_it: bool = False,
            again: bool = False) -> int:
    """按「次数」刷本，**刷够就停，不刷到没电**。

    rows 来自 `plan()` 的「行」：每行有 {材料, 副本, 次数, 电量, 周本}。

    电量预算：`max_elec` 是**这一轮最多花多少电**（默认 240 = 一次满电回满）。
    超出预算的条目**自动截断次数**，剩下的留给下一轮。
    """
    import json
    import subprocess
    import sys

    if not rows:
        # 注意：这里的 `rows` 是调用方传进来的，**已经**在 `plan()` 那侧
        # 区分过「读不到」和「真养满」了（BUG-077）。
        # 走到这里说明 `分节` 非空、只是没有缺口 —— 真的不用刷。
        print("没有缺口，不用刷（材料读到了，都不缺）")
        return 0

    print()
    print("╔" + "═" * 62 + "╗")
    print("║ 刷本执行" + " " * 53 + "║")
    print("╚" + "═" * 62 + "╝")

    left = max_elec
    todo = []
    for r in rows:
        if r.get("副本") in ("（查不到）", ""):
            continue
        runs = int(r.get("次数") or 0)
        per = 0 if r.get("周本") else (
            int(r["电量"]) // max(1, runs) if runs else 0)
        if runs <= 0:
            continue
        # 周本不吃电量（免费次数）
        if r.get("周本"):
            todo.append({**r, "本次刷": runs})
            continue
        afford = (left // per) if per else runs
        take = min(runs, afford)
        if take <= 0:
            continue
        todo.append({**r, "本次刷": take})
        left -= take * per

    if not todo:
        print("  电量预算内没有可刷的（或全是查不到副本的材料）")
        return 0

    total_elec = 0
    for t in todo:
        per = 0 if t.get("周本") else (
            int(t["电量"]) // max(1, int(t["次数"])) if t["次数"] else 0)
        total_elec += per * t["本次刷"]
        skip = "（原计划 %d 次，预算内先刷 %d 次）" % (t["次数"], t["本次刷"]) \
            if t["本次刷"] < t["次数"] else ""
        print(f"  {t['副本']:<28} 刷 {t['本次刷']} 次{skip}")

    print()
    print(f"  本轮电量 {total_elec}（上限 {max_elec}）")

    if not run_it:
        print()
        print("  这是计划。要真刷加 --run")
        return 0

    # ---------- 真刷 ----------
    # **走共享模块读**（RT-08）—— schema 只有一个来源。
    # 原来这里按 list 读，而 zzz_daily 按 dict 写，交叉跑就互相炸。
    from core import farm_log as _fl
    _n_today, _why = _fl.count_today_safe()
    if _why:
        print(f"  ⚠ {_why}")
        print(f"     **不知道今天刷过没** —— 自己看着办（可能重复刷）")
    elif _n_today > 0:
        print(f"  今天已经刷过 {_n_today} 次")

    ok_n = 0
    for t in todo:
        runs = int(t["本次刷"])
        if runs <= 0:
            continue
        # 拆成 od_material_farm 能吃的参数
        d = t["副本"]
        # **路由统一在 core/farm_cmd.py** —— 不再在这里内联一份
        from core.farm_cmd import farm_cmd
        try:
            cmd = farm_cmd(d, runs, run=True, python=sys.executable,
                           mission=t.get("mission") or "",
                           again=again)
        except ValueError as e:
            # **子副本名缺失时别让整个工具崩**。
            #
            # `farm_cmd` 对「专业挑战室」这种**必须有子名**的副本会抛
            # ValueError（P0-3 修的：以前会拼出 `--challenge --times 12`
            # 让 argparse 把 `--times` 当参数吞掉，静默刷错）。
            #
            # 但抛出来之后**调用方没人接** —— `zzz_gap --run` 会直接
            # traceback 退出，前面已经刷成功的那几项白刷。
            #
            # 这里接住，跳过这一项，最后汇总时说明。真正要补的是
            # `where_to_farm()` 的返回值：它得带上具体副本名。
            print()
            print(f"  ✘ 跳过「{d}」×{runs}：{str(e).splitlines()[0]}")
            print(f"     这是**数据缺失**（不知道具体是哪个副本），不是刷本失败。")
            _fl.append(dungeon=d, times=runs, ok=False, source="zzz_gap")
            continue

        print()
        print(f"  ▶ {' '.join(cmd[1:])}")
        # **子进程的输出编码要钉住**（BUG-175 的同族）：
        # `encoding="utf-8"` 只是**父进程怎么解码**，子进程实际用什么编码
        # 写 stdout 取决于它继承到的环境。中文 Windows 上可能是 GBK，
        # 于是中文全变替换符（数字字段读得到，所以这个 bug 很隐蔽）。
        import os as _os
        # **超时要连进程树一起杀**（H4）。
        #
        # `subprocess.run(timeout=)` 只终止**直接子进程** —— 而
        # `od_material_farm.py` 自己还会 spawn OneDragon 的刷本进程。
        # 那些孙进程**会继续驱动游戏**：父进程超时被杀、脚本以为结束了，
        # 孙进程还在点 —— 下一个工具上去就是「两个东西同时在点」。
        #
        # 实测亲历：`zzz_daily` 卡住被 kill 之后，它的子进程**还在**，
        # 得手动 `Stop-Process` 才干净。
        from core.farm_cmd import run_with_timeout as _rwt
        r_rc, out = _rwt(cmd, cwd=str(BASE),
                         env={**_os.environ, "PYTHONIOENCODING": "utf-8",
                              "PYTHONUTF8": "1"},
                         timeout=36000, caption=d)

        class _R:                     # 让下面的代码不用改
            returncode = r_rc
            stdout = out
        r = _R()
        tail = (r.stdout or "").strip().splitlines()[-4:]
        for line in tail:
            print(f"    {line}")
        if r.returncode == 0:
            ok_n += 1
            _fl.append(dungeon=d, times=runs, ok=True, source="zzz_gap")
        else:
            print(f"    ✘ 返回 {r.returncode}")
            _fl.append(dungeon=d, times=runs, ok=False, source="zzz_gap")

    # 每条已经在循环里通过 _fl.append 原子写过了，这里不用再写整份
    print()
    print(f"  完成 {ok_n}/{len(todo)} 项，记账写入 {_fl.LOG.name}")
    return 0 if ok_n == len(todo) else 1


def main() -> int:
    # **`--run` 会真刷本（花电量）**（BUG-076，2026-11-29）。
    #
    # `tools.json` 里原来写着 `"destructive": false` —— 而 `--run` 会调
    # `od_material_farm --run`，**真花电量**；`--then-build` 还会接着花材料。
    #
    # `destructive` 不是装饰：`--help` 据此打警告，`gen_manifest` 把它写进
    # `tools.json` 给接手的 agent 看。标 false 等于告诉调用方「随便跑」。
    ap = _Parser(destructive=True,
        description="通用养成链条：读游戏缺口 → 排副本 → 出计划")
    ap.add_argument("agent", help="角色名")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--run", action="store_true",
                    help="真刷（不加只出计划）")
    ap.add_argument("--max-elec", type=int, default=240,
                    help="本轮电量上限，默认 240（一次满电）。"
                         "超出自动截断次数，剩下的留给下一轮")
    ap.add_argument("--again", action="store_true",
                    help="今天已经刷过也再刷（默认会拦）。透传给 `od_material_farm`")
    ap.add_argument("--then-build", action="store_true",
                    help="刷完之后接着把材料花掉（调 `zzz_daily --run --skip farm`）。"
                         "不加就只刷不用 —— 材料躺在仓库里")
    args = ap.parse_args()

    # **`--json` 的 stdout 必须只有 JSON**（BUG-081，2026-11-29）。
    #
    # 原来 `plan()` 里有一堆进度 print（「面板确认是…」「切到…」「滚动读全…」），
    # 然后才 `print(json.dumps(d))` —— stdout 是**几十行人类文本 + 最后一段 JSON**。
    #
    # 任何 `json.loads(stdout)` 的调用方都会炸；而 `tools.json` 里
    # `zzz_gap` 的 `json_output` 是 **true** —— **契约写着给 JSON，实际不给**。
    #
    # 现在 `--json` 时把 `plan()` 的 stdout 重定向到 stderr（**不丢信息**，
    # 只是挪到该去的地方），stdout 只留 JSON。
    if args.json:
        import contextlib
        import io
        _buf = io.StringIO()
        with contextlib.redirect_stdout(_buf):
            d = plan(args.agent)
        _progress = _buf.getvalue()
        if _progress:
            sys.stderr.write(_progress)
            sys.stderr.flush()
    else:
        d = plan(args.agent)

    if not d.get("ok"):
        if args.json:
            print(json.dumps(d, ensure_ascii=False, indent=2))
        else:
            print(f"✘ {d.get('error')}")
        return 4

    if args.json:
        print(json.dumps(d, ensure_ascii=False, indent=2))
        return 0

    print(f"角色：{d['角色']}　定位 {d['定位'] or '?'}　属性 {d['属性'] or '?'}")
    print()

    # 先打缺口原文（官方数据）
    print("═══ 官方缺口（读自游戏，不是估算）═══")
    for sec in d["分节"]:
        ms = sec.get("材料") or []
        if not ms:
            continue
        print(f"\n【{sec['节']}】" + (f"  丁尼 {sec['丁尼']}" if sec.get("丁尼") else ""))
        for m in ms:
            print(f"  {m['材料']:<18}所需 {m.get('所需','?'):>6}"
                  f"　已有 {m.get('已有','?'):>6}　仍需 {m.get('仍需','?'):>6}")

    print()
    print("═══ 刷本计划（按材料类型推副本，不是按角色硬编码）═══")
    if not d["行"]:
        # **「读不到」不等于「养满了」**（BUG-077，2026-11-29）。
        #
        # 原来这两个情况走**同一条输出**（「缺口是空的 —— 已经养满了？」）
        # 和**同一个退出码**（0）。于是「养成材料明细没加载出来」
        # 会被当成「这角色不用刷」—— 用户看到 0 收工，实际什么都没读到。
        #
        # `plan()` 的返回里有 `分节`（解析到的材料节）：
        #   · `分节` 为空 -> **根本没解析出材料** = 读失败
        #   · `分节` 非空但 `行` 为空 -> 材料读到了、只是都不缺 = **真的养满**
        if not (d.get("分节") or []):
            print("  ✘ 读到 **0 条材料** —— 这**不是**「养满了」，是**没读到**")
            print("     养成材料明细可能没加载出来（界面还在转圈 / 切错方案）。")
            print("     重跑一次：python tools/zzz_gap.py {}".format(args.agent))
            return 8                      # 8 = 读不到数据
        print(f"  缺口是空的 —— 读到 {len(d['分节'])} 节材料，都不缺 "
              f"→ 这个角色**确实**养满了")
        return 0
    print(f"  {'材料':<18}{'仍需':>6}  {'副本':<26}{'次数':>4}{'电量':>6}")
    _缺少 = 0
    for r in d["行"]:
        mark = "周" if r["周本"] else "  "
        # **缺具体副本名的要标出来**（数据缺口）。
        # `专业挑战室` 这种只有大类的，`farm_cmd` 会拒绝拼命令
        # （它需要子名），刷的时候会跳过 —— 提前在这里说清楚，
        # 别让用户以为这一项会自动刷。
        show = r["副本"]
        if r.get("缺子名"):
            show = f"{r['副本']} ⚠缺副本名"
            _缺少 += 1
        print(f"  {r['材料']:<18}{r['仍需']:>6}  {show:<26}"
              f"{r['次数']:>4}{r['电量']:>6} {mark}")

    print()
    print(f"  合计电量 {d['总电量']}　按 240/轮算 {(d['总电量'] + 239) // 240} 轮")
    print()
    print("  「周」= 恶名狩猎，每周 3 次免费（免费时电量记 0）")
    if _缺少:
        print()
        print(f"  ⚠ 有 {_缺少} 项**不知道具体是哪个副本**（只有大类）。")
        print(f"     这些**不会自动刷** —— `farm_cmd` 需要子副本名，")
        print(f"     缺了它会拒绝拼命令（而不是拼个残缺命令去刷错本）。")
        print(f"     补法：在 `tools/dungeon_data.json` 里加一张"
              f"「材料 → 具体挑战」的对照表。")
    rc = do_farm(d["行"], max_elec=args.max_elec, run_it=args.run,
                 again=getattr(args, "again", False))

    # **刷完要把材料花掉，不然链条断在中间**（2026-11-29）。
    #
    # 用户的说法最准：「这两个如果指名要养成某个角色的话不是应该连在一起的吗，
    # 形成自动养成刷本链条」。
    #
    # 原来 `zzz_gap --run` 到此为止 —— **材料刷回来了，但没人用**。
    # 而「用材料养成」是 `zzz_daily` 的活（它的步骤表：
    #   音擎强化/改装 → 等级培训+晋升 → 技能转化+升级 → 核心技
    #   → 驱动盘换装 → 驱动盘升级 → **刷本**）
    #
    # 所以这里接上第三环，并 **`--skip farm`** ——
    # 刷本刚由 `zzz_gap` 按缺口做过了，`zzz_daily` 再刷一遍就是重复花电量。
    if args.then_build and args.run:
        print()
        print("╔" + "═" * 62 + "╗")
        print("║ 接着把材料花掉（zzz_daily --run --skip farm）" + " " * 20 + "║")
        print("╚" + "═" * 62 + "╝")
        import subprocess as _sp
        cmd = [sys.executable, "-u", str(BASE / "tools" / "zzz_daily.py"),
               args.agent, "--run", "--skip", "farm"]
        print(f"  ▶ {' '.join(cmd[1:])}")
        r = _sp.run(cmd, cwd=str(BASE), text=True,
                    encoding="utf-8", errors="replace",
                    env={**__import__("os").environ,
                         "PYTHONIOENCODING": "utf-8", "PYTHONUTF8": "1"},
                    timeout=14400)
        if r.returncode != 0:
            print(f"  ⚠ 养成那步返回 {r.returncode}（材料可能没用完）")
            return r.returncode
        print("  ✔ 养成完成")
    elif args.then_build and not args.run:
        print()
        print("  （--then-build 只在 --run 时生效 —— 计划模式不花材料）")

    return rc


if __name__ == "__main__":
    sys.exit(main())
