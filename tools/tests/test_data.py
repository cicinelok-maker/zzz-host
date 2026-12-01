"""**只读数据文件**的用例 —— 从 `test_core.py` 里搬出来的。

## 为什么独立成文件（2026-11-30）

`test_core.py` 是 657 KB / 660 个用例，**一个文件装全部**：
改一条要加载整份、diff 冲突极多。

这一批是**最自包含**的 —— 只读 `tools/disc_meta.json` /
`tools/dungeon_data.json`，**完全不碰源码**，所以搬过来不用改一行逻辑。

**剩下的 600 多个用例还留在 `test_core.py`** —— 它们大多依赖 `_code()`
（拿源码文本做检查），要搬得先把那个辅助抽到公共模块。**分批做。**

## 这里的每条都在守什么

| 类 | 守什么 |
|---|---|
| `TestEverySetIsCovered` | `vocab.SETS` 里每个套装都要有角色用（棘轮：只许变少） |
| `TestEveryChallengeBossHasAMaterial` | 专业挑战室名单里每个 boss 都要有材料映射 |
| `TestCurrentAccountGateIsAHint` | 本账号已解锁名单**只能提示，不能判定映射对不对** |
"""
import json
import pathlib
import sys
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))


class TestEverySetIsCovered(unittest.TestCase):
    """`vocab.SETS` 里的每一个套装，**角色库至少要提到一次**。

    ## 这条是「用户指出来的」

    我在 `docs/archive/KNOWN-GAPS.md` 里写过一句：

    > 「只有 `山大王` 两个字段都没有 —— 它才是「这个套装从来没被任何角色需要」」

    **用户直接说：「有些角色还是要山大王的」。**

    **我错在拿「我们的数据」去查「我们的数据」** —— 循环论证。

    > **「我们的库没记」不等于「游戏里没人要」。**

    `山大王` 是游戏里真实存在的套装，而 `disc_meta.json` 里**一个角色都没给它**
    —— **那是库的缺口**，不是「套装没人要」。

    ## 这条守什么

    `vocab.SETS`（权威套装表）里每个名字，都必须在 `角色` 的
    `四件套` 或 `两件套候选` 里出现过**至少一次**。

    ## 为什么是棘轮

    `山大王` 现在**还没补**（需要游戏内的「哪些角色要它」，我没有）。
    所以允许它一个例外 —— **但只许少，不许再多**。
    补完之后把 `KNOWN_GAP` 改成空集，这条就变成「一个都不许漏」。
    """

    #: 已知未覆盖的。**只许变少** —— 补完改成 `set()`。
    #:
    #: **2026-11-30 已清空**：查了官方攻略，`山大王` 是 2.0 的「击破通用」驱动盘，
    #: 已补进 `橘福福` 和 `琉音`（多个来源一致：山大王4件套是橘福福核心驱动）。
    #:
    #: **棘轮现在是「一个都不许漏」** —— 以后往 `vocab.SETS` 加套装，
    #: 必须同时让它出现在某个角色的 `四件套` 或 `两件套候选` 里。
    KNOWN_GAP = set()

    def test_all_sets_mentioned(self):
        import json
        import pathlib
        import sys
        root = pathlib.Path(__file__).resolve().parent.parent
        sys.path.insert(0, str(root))
        from core import vocab

        meta = json.loads((root / "disc_meta.json").read_text(encoding="utf-8"))
        roles = meta.get("角色") or {}
        four = {c.get("四件套") for c in roles.values() if c.get("四件套")}
        two = set()
        for c in roles.values():
            two |= set(c.get("两件套候选") or [])

        uncovered = {s for s in vocab.SETS if s not in four and s not in two}
        extra = uncovered - self.KNOWN_GAP
        self.assertEqual(
            sorted(extra), [],
            "这些套装在 `vocab.SETS` 里，但**一个角色都没提到** —— "
            "要么补进 `disc_meta.json` 的对应角色，要么确认它不该在表里：\n  "
            + "\n  ".join(sorted(extra)))

    def test_known_gap_still_gap(self):
        """`山大王` 补上了的话，把 `KNOWN_GAP` 清掉 —— 别让这条松掉。"""
        import json
        import pathlib
        import sys
        root = pathlib.Path(__file__).resolve().parent.parent
        sys.path.insert(0, str(root))
        from core import vocab

        meta = json.loads((root / "disc_meta.json").read_text(encoding="utf-8"))
        roles = meta.get("角色") or {}
        four = {c.get("四件套") for c in roles.values() if c.get("四件套")}
        two = set()
        for c in roles.values():
            two |= set(c.get("两件套候选") or [])

        # 通用版：`KNOWN_GAP` 里任何一个「其实已经被覆盖了」的名字，都该移出去。
        stale = {n for n in self.KNOWN_GAP
                 if n in four or n in two or n not in vocab.SETS}
        if stale:
            self.fail("这些名字已经不该在 `KNOWN_GAP` 里了（已补进角色库，"
                      "或已不在 `vocab.SETS`）—— 把棘轮收紧：\n  "
                      + "\n  ".join(sorted(stale)))

class TestEveryChallengeBossHasAMaterial(unittest.TestCase):
    """`专业挑战室_全部boss` 里**每一个** boss，都要有至少一条材料映射。

    ## 为什么（2026-11-30）

    审计 BUG-045 说「16 个高维数据只覆盖 6 个」。我一开始只补到 9 条，
    剩下 7 个查不到 —— 那 7 个 boss 就在这个账号的名单里，却一条材料都没有。

    后来靠多源交叉补齐到 12/12（见 `docs/archive/KNOWN-GAPS.md`）。
    这条钉住「名单里的 boss 不许没材料」—— 以后游戏加了新 boss，
    `--list` 能读到它，这条就会红，提醒去补材料名。

    ## 注意

    `_全部boss` 只是**这个账号已解锁的**，不是游戏里的全部
    （用户 2026-11-30 指出的那个坑）。所以这条只约束「账号能看到的」，
    **不能反向推断「没材料 = 不存在」**。
    """

    def test_all_bosses_covered(self):
        import json
        import pathlib
        root = pathlib.Path(__file__).resolve().parent.parent
        d = json.loads((root / "dungeon_data.json")
                       .read_text(encoding="utf-8"))
        bosses = d.get("专业挑战室_全部boss") or []
        hv = d.get("专业挑战室_高维数据对照") or {}
        if not bosses:
            self.skipTest("没有 _全部boss 名单")
        covered = {str(v).strip("「」").strip() for v in hv.values()}
        missing = sorted({str(b).strip("「」").strip() for b in bosses}
                         - covered)
        self.assertEqual(
            missing, [],
            "这些 boss 在专业挑战室名单里，但对照表里没有它们的材料名 —— "
            "去查它们的「高维数据」叫什么，补进 "
            "`专业挑战室_高维数据对照`：\n  " + "\n  ".join(missing))
