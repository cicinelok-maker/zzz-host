"""从「快捷手册 → 训练」读角色特训进度（有 / 需要）。

## 为什么需要（2026-12-01，用户指出）

训练 Tab 上那两行进度条：

```
音擎能源      [图标] 20-100      [进度] 28/137    [前往]
代理人技能    [图标] 20-100      [进度] 0/49      [前往]
```

**用户说明：`28` 是**仓库有的**，`137` 是**需要的**。**

这正是「养成材料明细」里**缺的那两项**：

· 明细里只有 `代理人升级&晋升` / `代理人技能升级` 两节，
  **音擎那条压根不在明细里**
· 而训练 Tab **直接就有音擎能源的 28/137**

## 为什么用它而不是养成材料明细

| | 训练 Tab | 养成材料明细 |
|---|---|---|
| 进法 | `F2` → 点「训练」 | `世界→主菜单→更多功能→养成指南` → 点面板 → **滚下去** |
| 成本 | 约 8 秒 | 约 40 秒 + 滚动 |
| 覆盖 | 音擎 / 技能 | 等级 / 技能（**没有音擎**） |

**所以两个都要读，互为补充。**
"""
from __future__ import annotations

import pathlib
import re

BASE = pathlib.Path(__file__).resolve().parent.parent.parent
STATE = BASE / "state"

#: 训练 Tab 里能认出的分节名 -> 归到哪个系统
SECTIONS = {
    "音擎能源": "wengine",
    "代理人技能": "skill",
    "代理人晋升": "level",
    "音擎改装": "wengine",
}


def _snapshot(vs):
    """把当前屏的 (y, x, text) 排好序取出来。"""
    out = []
    for it in vs.items((300, 360, 1750, 1078)):
        t = (it.get("text") or "").strip()
        if t:
            out.append((int(it.get("cy") or 0), int(it.get("cx") or 0), t))
    out.sort()
    return out


def _read_name(items) -> str:
    """从整页 OCR 里认角色名。**只在顶部横幅还在视野里时有效。**

    `training_tab` 的角色名有两处：
    · 网格里是短名（`凯撒`）
    · 训练页顶部横幅是全名（`凯撒 · 金`）

    **两处都要认。** 认不出返回 `""`。
    """
    try:
        from core.agent_cfg import known as _known
        names = sorted(_known(), key=len, reverse=True)
    except Exception:
        names = []
    if not names:
        return ""
    # 优先在 y<420 的区域找（横幅 / 网格名都在那）
    for y, _x, t in items:
        if y > 420:
            continue
        for nm in names:
            if nm and nm in t:
                return t
    return ""


def _parse_screen(items) -> dict:
    """一屏 -> `{系统: {"有","需要"}}`。"""
    out: dict = {}
    prog = []
    heads = []
    for y, x, t in items:
        flat = t.replace(" ", "")
        if re.fullmatch(r"\d+/\d+", flat):
            prog.append((y, x, flat))
        else:
            # **分节名可能被屏幕边缘切掉一半**（实测出现 `区域巡防 特…`），
            # 所以用「包含」而不是「相等」。
            for _known_name in SECTIONS:
                if _known_name in t:
                    heads.append((y, x, _known_name))
                    break

    # 分节标题 + 它**下面**最近的进度条
    for hy, _hx, hname in heads:
        cands = [(py - hy, pt) for py, _px, pt in prog if py >= hy - 10]
        if not cands:
            continue
        cands.sort()
        _d, ptxt = cands[0]
        a, _, b = ptxt.partition("/")
        try:
            out[SECTIONS[hname]] = {"有": int(a), "需要": int(b)}
        except Exception:
            continue

    # **顶部横幅上的角色名**（2026-12-01 补：光看数字变化倒推「切没切」不可靠）
    name = _read_name(items)

    # ---- **「驱动盘」那一节：直接给「该刷哪个本 + 多少电」（2026-12-01）----
    #
    # 滚下去之后露出的是：
    #
    #     驱动盘
    #       伏龙与战车    [图标×2]   60    [前往]
    #       猎手与凶兽    [图标×2]   60    [前往]
    #
    # **游戏直接说了「这个角色该刷哪两个盘本」** —— 不用我们再查
    # `disc_meta.json` 的套装 -> 再查套装在哪个本。
    #
    # 而且给的是**两个本**，正好对应 `game_cfg.FARM_BOTH_DUNGEONS`
    # （用户 2026-11-24：「两个副本一起刷，哪个盘子好用哪个」）。
    #
    # 这两条**没有进度条**（只有副本名 + 电量 + 前往），所以走另一套解析。
    discs = []
    try:
        _dy = None
        for y, _x, t in items:
            if t == "驱动盘":
                _dy = y
                break
        if _dy is not None:
            # 拿已知副本名做锚（`dungeon_data.json` 里的区域巡防那一批）
            known_d = _known_dungeons()
            for y, _x, t in items:
                if y <= _dy:
                    continue
                nm = None
                if t in known_d:
                    nm = t
                else:
                    for kd in known_d:
                        if kd and kd in t:
                            nm = kd
                            break
                if not nm:
                    continue
                # 同一行（y 差 30 内）的纯数字就是电量
                cost = None
                for y2, _x2, t2 in items:
                    if abs(y2 - y) <= 30 and re.fullmatch(r"\d{1,3}", t2):
                        cost = int(t2)
                        break
                if not any(d["副本"] == nm for d in discs):
                    discs.append({"副本": nm, "电": cost})
    except Exception:
        discs = []

    return {"系统": out, "角色": name, "驱动盘": discs}


def _known_dungeons() -> list[str]:
    """`dungeon_data.json` 里「区域巡防」那一批副本名，长的排前面（先匹配全名）。"""
    try:
        import json
        p = pathlib.Path(__file__).resolve().parent.parent / "dungeon_data.json"
        d = json.loads(p.read_text(encoding="utf-8"))
        for key in ("区域巡防_全部", "区域巡防", "区域巡防_全部副本"):
            v = d.get(key)
            if isinstance(v, list) and v:
                return sorted([str(x) for x in v], key=len, reverse=True)
        # 兜底：从整套装的对照表里反推
        names = set()
        for k, v in (d.get("套装到副本") or {}).items():
            if isinstance(v, str):
                names.add(v)
        return sorted(names, key=len, reverse=True)
    except Exception:
        return []


def read(ui) -> dict:
    """读训练页，**滚着读完所有分节**。返回 `{系统: {...}, 角色: str}`。

    ## 为什么要滚动（2026-12-01，用户提醒：「那个面板能往下滑你知道吧」）

    训练页一屏只放得下「实战模拟室」那两节（代理人晋升 / 代理人技能），
    底部有个 ▼ 提示还能往下。**下面的三节才是关键**：

        区域巡防    <- 驱动盘
        专业挑战室  <- 核心技
        恶名狩猎    <- 核心技 boss 材料

    **不滚 = 只知道等级和技能，不知道磁盘和核心技。**
    这正是之前「明细里没有 core / wengine」的另一半原因。

    ## 滚法

    `select_agent` 里逐屏找名字用的是 `wheel(-1, wait=1.4)` —— 那是唯一稳定过的参数。
    **一次一格、等一会儿**，别甩。看到画面文本不再变就当到底了。
    """
    import time as _t

    vs, inp = ui.vs, ui.inp
    merged: dict = {}
    all_discs: list = []
    name = ""
    last_sig = ""

    # **滚之前先全屏读一次名字**（2026-12-01 修的）。
    #
    # 角色横幅在页面顶部（y≈270），滚下去就没了。
    # 而我为了读分节把扫描区收窄到 `y >= 360` —— **正好把横幅切在外面**，
    # 于是滚完之后 `角色` 永远是空字符串。
    #
    # 现在：进函数先全屏扫一遍拿名字（只在有横幅时能拿到），
    # 后面滚到哪都不影响。
    # **注意形状**：`vs.items()` 返回的是字典列表，而 `_read_name` 要 `(y, x, t)`。
    # 第一版直接把 `vs.items(...)` 传进去 —— 解包 `for y, _x, t in items`
    # 对字典会抛异常，被 `except` 吞掉，`name` 永远是 `""`。
    # **异常吞掉最容易掩盖这种「参数形状不对」的错。**
    try:
        vs.frame(force=True)
        _raw = []
        for it in vs.items((0, 0, 1920, 1080)):
            _txt = (it.get("text") or "").strip()   # **别用 `_t`** ——
            # 上面 `import time as _t` 已经占了这个名字，赋成字符串后
            # 后面 `_t.sleep()` 就炸（实测 AttributeError: 'str' has no 'sleep'）
            if _txt:
                _raw.append((int(it.get("cy") or 0),
                             int(it.get("cx") or 0), _txt))
        name = _read_name(_raw) or ""
    except Exception:
        name = ""

    # **滚 26 次**（2026-12-01 实测：一次 `wheel(-1)` 只移动约 35px，
    # 一屏 600px 要 17 下。原来只滚 12 下，于是「区域巡防」那些分节
    # 永远卡在屏幕边缘之外 —— 分节名被切掉一半，`in SECTIONS` 匹配不上）。
    for _k in range(26):
        vs.frame(force=True)
        items = _snapshot(vs)
        sig = "|".join(t for _y, _x, t in items)
        one = _parse_screen(items)
        for k, v in (one.get("系统") or {}).items():
            merged[k] = v          # 后面的屏覆盖前面的（滚下去后更完整）
        for d in (one.get("驱动盘") or []):
            if not any(x["副本"] == d["副本"] for x in all_discs):
                all_discs.append(d)
        if one.get("角色") and not name:
            name = one["角色"]

        if sig == last_sig:
            break                  # 画面没变 = 到底了
        last_sig = sig

        # **慢慢滚**：鼠标先移进面板，再一次一格
        try:
            inp.move(960, 800)
            inp.wheel(-1, wait=1.4)
        except Exception:
            break
        _t.sleep(0.4)

    return {"系统": merged, "角色": name, "驱动盘": all_discs}


def still_need(ui) -> dict:
    """训练页 -> `{系统: 还差多少}`。只返回读到的。"""
    d = read(ui)
    return {k: max(0, v["需要"] - v["有"]) for k, v in d.items() if v.get("需要")}


def path_of(agent: str) -> pathlib.Path:
    return STATE / f"training_{agent}.json"


def save(agent: str, data: dict, shown_name: str = "") -> pathlib.Path:
    """缓存训练页读到的 有/需要/驱动盘。

    **`shown_name` 是屏幕上读到的角色名**（可能带全名，如 `凯撒 · 金`）。
    存它是为了下次读缓存时核对「这份数据到底是给谁的」——
    用户 2026-12-01 追问过两次「你怎么确定是凯撒」，
    **没有这一项就只能靠「数字变了」倒推。**
    """
    import time as _t
    p = path_of(agent)
    p.parent.mkdir(parents=True, exist_ok=True)
    from core import atomic as _aw
    _aw.write_json(p, {
        "_ts": _t.strftime("%Y-%m-%dT%H:%M:%S"),
        "_source": "快捷手册·训练",
        "_角色": shown_name or "",
        "_查询": agent,
        "系统": (data or {}).get("系统") or {},
        "驱动盘": (data or {}).get("驱动盘") or [],
    })
    return p
def load(agent: str) -> dict:
    """读缓存，返回 `{"系统": {...}, "驱动盘": [...], "角色": str}`。

    **角色名对不上就返回空** —— 说明这份缓存是给别人的。

    什么时候会这样：用「凯撒」跑完之后，用户手动在游戏里把特训目标换成了别人。
    缓存还在，但已经不对了。**宁可返回空（下游会兜底），
    也不要把别人的数据当自己的。**
    """
    import json as _j
    p = path_of(agent)
    if not p.exists():
        return {}
    try:
        d = _j.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return {}
    shown = str(d.get("_角色") or "")
    if shown and agent not in shown:
        return {}
    return {
        "系统": d.get("系统") or {},
        "驱动盘": d.get("驱动盘") or [],
        "角色": shown,
    }


def age_hours(agent: str) -> float | None:
    """"缓存多久之前。没有返回 None。"""
    import json as _j
    import time as _t
    p = path_of(agent)
    if not p.exists():
        return None
    try:
        d = _j.loads(p.read_text(encoding="utf-8"))
        t0 = _t.strptime(d.get("_ts") or "", "%Y-%m-%dT%H:%M:%S")
        return (_t.time() - _t.mktime(t0)) / 3600.0
    except Exception:
        return None


def cached_needs(agent: str) -> dict:
    """缓存 -> `{系统: bool}`（True=缺）。

    **只返回读到的系统**；没读到的不在字典里 —— 调用方据此区分
    「不缺」和「不知道」。
    """
    d = (load(agent) or {}).get("系统") or {}
    out = {}
    for k, v in d.items():
        try:
            need = int(v.get("需要") or 0) - int(v.get("有") or 0)
        except Exception:
            continue
        if v.get("需要"):
            out[k] = need > 0
    return out


def disc_dungeons(agent: str) -> list:
    """缓存里「该刷哪两个驱动盘副本」。返回 `[{"副本": 名, "电": int}]`。

    **这是游戏自己给的建议**（训练页「驱动盘」那一节）——
    比我们查 `disc_meta.json` 的套装、再查套装在哪个本要直接。
    """
    return list((load(agent) or {}).get("驱动盘") or [])
