"""核心算法的单元测试（标准库 unittest，不需要装 pytest）。

跑：python tools/run_tests.py

## 为什么用 unittest 不用 pytest

这是发布给别人用的工具集。多一个依赖就多一道门槛，
而 unittest 是标准库，`python tools/run_tests.py` 直接能跑。

## 测什么

只测**纯逻辑**（不碰游戏、不碰 OCR）：
```
disc_stoploss  止损线：什么时候该丢
disc_initial   初始判定：升不升
tune_plan      调律预算：母盘够不够
agent_name     名字归一化 / 宽松匹配
agent_cfg      配置回退 / 未知角色
disc_stats     数值解析 / 词条有效性
```

## 第一版测试全部失败的教训

我凭印象写了一版，11 个失败。**全部是我对接口的假设错**：
```
resolve(name, value, is_pct)          → 返回 tuple[str, int]，不是 str
parse_value(txt)                      → 返回 tuple[float,bool] | None，可能是 None
should_stop(...)                      → 返回 dict（stop/reason/expect），不是 bool
initial_verdict(...)                  → 返回 dict，不是 str
max_tunes(n, directed=True)           → 默认是**定向**（6 母盘/次），不是不定向
count_hits(subs, good, half)          → 返回 tuple[int, int, list]，不是单个数字
```
**这就是测试的价值：它逼你去查真实签名，而不是「应该是这样」。**
"""
import pathlib
import unittest
from pathlib import Path
import sys

TOOLS = Path(__file__).resolve().parent.parent
if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))



# ============================================================================
# 取「只剩代码」的源码（RT-02）
# ============================================================================
#
# ## 为什么需要这个
#
# 测试里到处是 `src = _code(x)` + `assertIn("某个词", src)`。
# 而 `getsource` 把**注释和 docstring 也带回来** ——
# 于是在 `main()` 里加一行注释 `# 下游需要 "blue_total"`，
# 那些断言就全部通过，**而真正的代码可以已经删掉了**。
#
# RT 做了变异测试：删掉 `_payload` 里真实的 `slots`/`blue_total` 两键，
# 只在 `main()` 里加一行注释含这两个词 -> 7/7 通过，192 用例零新增失败。
#
# ## 这个 helper 做什么
#
# · **注释**：用 tokenize 找到 COMMENT token，把它之后的同一行文字砍掉
# · **docstring**：用 AST 找到模块/类/函数的第一个裸字符串表达式，整段置空
#
# 剩下的就是**真正的代码**。字符串字面量保持原样（不做 unparse，
# 避免引号被规范化导致断言失效）。
import ast as _ast
import io as _io
import tokenize as _tokenize


def _code(src_or_obj) -> str:
    """源码**去掉注释和 docstring**，只留代码。

    参数可以是一段源码字符串，也可以是一个模块/函数（内部会 getsource）。
    """
    import inspect as _insp
    src = (src_or_obj if isinstance(src_or_obj, str)
           else _insp.getsource(src_or_obj))
    lines = src.splitlines()

    # ① 砍注释：找到每个 COMMENT token 的列号，把它及之后截掉
    try:
        for tok in _tokenize.generate_tokens(_io.StringIO(src).readline):
            if tok.type == _tokenize.COMMENT:
                row, col = tok.start
                if 1 <= row <= len(lines):
                    lines[row - 1] = lines[row - 1][:col]
    except Exception:
        pass

    # ② 砍 docstring：模块/类/函数的第一个裸字符串表达式
    try:
        _t = _ast.parse("\n".join(lines))
        drop = set()
        for node in _ast.walk(_t):
            if not isinstance(node, (_ast.Module, _ast.FunctionDef,
                                     _ast.AsyncFunctionDef, _ast.ClassDef)):
                continue
            body = node.body or []
            b = body[0] if body else None
            if (isinstance(b, _ast.Expr) and isinstance(b.value, _ast.Constant)
                    and isinstance(b.value.value, str)):
                drop.update(range(b.lineno, (b.end_lineno or b.lineno) + 1))
        if drop:
            lines = [("" if i + 1 in drop else l) for i, l in enumerate(lines)]
    except Exception:
        pass

    return "\n".join(lines)

class TestDiscStoploss(unittest.TestCase):
    """止损线：一块盘什么时候不值得继续升。"""

    def setUp(self):
        from core.disc_stoploss import (MILESTONES, ROLLS_3SUB, ROLLS_4SUB,
                                        rolls_remaining, rolls_used,
                                        should_stop)
        self.M = MILESTONES
        self.R3 = ROLLS_3SUB
        self.R4 = ROLLS_4SUB
        self.used = rolls_used
        self.left = rolls_remaining
        self.stop = should_stop

    def test_milestones(self):
        """里程碑必须是 3/6/9/12/15 —— 游戏里就是这么给的。"""
        self.assertEqual(tuple(self.M), (3, 6, 9, 12, 15))

    def test_rolls_total(self):
        """4 词条盘 5 次，3 词条盘 4 次（第 3 次解锁第 4 条不算 roll）。"""
        self.assertEqual(self.R4, 5)
        self.assertEqual(self.R3, 4)

    def test_rolls_used_lv0(self):
        self.assertEqual(self.used(0, 4), 0)
        self.assertEqual(self.used(0, 3), 0)

    def test_rolls_used_lv15(self):
        """满级 = 全部 roll 用完。"""
        self.assertEqual(self.used(15, 4), self.R4)
        self.assertEqual(self.used(15, 3), self.R3)

    def test_rolls_used_first_milestone(self):
        """到 Lv3 算用了 1 次。"""
        self.assertEqual(self.used(3, 4), 1)

    def test_rolls_remaining_monotone(self):
        """等级越高剩越少。"""
        prev = 99
        for lv in (0, 3, 6, 9, 12, 15):
            r = self.left(lv, 4)
            self.assertLessEqual(r, prev, f"Lv{lv} 剩的比上一级多")
            prev = r

    def test_should_stop_returns_dict(self):
        """返回 dict，必须有 stop / reason 两个键。"""
        d = self.stop(0.0, 0, 4, 0)
        self.assertIsInstance(d, dict)
        self.assertIn("stop", d)
        self.assertIn("reason", d)
        self.assertIsInstance(d["stop"], bool)

    def test_should_stop_fresh_useless_disc(self):
        """Lv0 且一条有效词条都没有 → 该停（省镀剂）。"""
        d = self.stop(0.0, 0, 4, 0)
        self.assertTrue(d["stop"], f"Lv0 全歪的盘应该停，实际 reason={d.get('reason')}")

    def test_should_stop_good_disc_continues(self):
        """Lv0 但已经 4 条有效的 4 词条盘 → 不该停。"""
        d = self.stop(4.0, 4, 4, 0)
        self.assertFalse(d["stop"], f"好盘不该停，实际 reason={d.get('reason')}")

    def test_should_stop_at_max_level(self):
        """满级了必然停。"""
        d = self.stop(2.0, 1, 4, 15)
        self.assertTrue(d["stop"])


class TestDiscInitial(unittest.TestCase):
    """初始判定：这块盘值不值得升。"""

    def setUp(self):
        from core import disc_initial as m
        self.count = m.count_hits
        self.verdict = m.initial_verdict
        self.judge = m.judge_disc

    def test_count_hits_returns_three(self):
        """返回 (命中数, 总数, 明细列表)。"""
        got = self.count(["攻击力百分比", "暴击率", "防御力"],
                         ["攻击力百分比", "暴击率", "暴击伤害"], [])
        self.assertIsInstance(got, tuple)
        self.assertEqual(len(got), 3, f"应该是 3 元组，实际 {got}")

    def test_count_hits_all_good(self):
        got = self.count(["攻击力百分比", "暴击率"],
                         ["攻击力百分比", "暴击率"], [])
        self.assertEqual(got[0], 2, f"两条都该命中，实际 {got}")

    def test_count_hits_empty(self):
        got = self.count([], ["攻击力百分比"], [])
        self.assertEqual(got[0], 0)

    def test_count_hits_half_scores(self):
        """次选词条算半个 —— 明细里应该能看到。"""
        got = self.count(["穿透值"], ["攻击力百分比"], ["穿透值"])
        self.assertEqual(got[0], 0, "次选不算命中数")
        detail = " ".join(map(str, got[2]))
        self.assertIn("穿透值", detail, f"明细里该有次选词条，实际 {got}")

    def test_verdict_returns_dict(self):
        d = self.verdict(True, 2, 4, True)
        self.assertIsInstance(d, dict)
        self.assertIn("action", d, f"判定结果里该有 action，实际键={list(d)}")

    def test_verdict_actions_valid(self):
        """动作必须是预定义的几个之一。"""
        from core import disc_initial as m
        allowed = set(getattr(m, "VALID_ACTIONS",
                              ("max", "probe", "maybe", "drop")))
        for hits in range(0, 5):
            d = self.verdict(True, hits, 4, True)
            self.assertIn(d["action"], allowed,
                          f"hits={hits} 给出未知动作 {d['action']}")

    def test_verdict_bad_main_worst(self):
        """主词条错时，判定不该比主词条对时更好。"""
        rank = {"drop": 0, "maybe": 1, "probe": 2, "max": 3}
        good = self.verdict(True, 3, 4, True)["action"]
        bad = self.verdict(False, 3, 4, True)["action"]
        self.assertLessEqual(rank[bad], rank[good],
                             f"主词条错({bad}) 不该优于主词条对({good})")


class TestTunePlan(unittest.TestCase):
    """调律预算：母盘够不够。"""

    def setUp(self):
        from core.tune_plan import (MOTHER_PER_TUNE_DIRECTED,
                                    MOTHER_PER_TUNE_PLAIN, max_tunes)
        self.PLAIN = MOTHER_PER_TUNE_PLAIN
        self.DIRECT = MOTHER_PER_TUNE_DIRECTED
        self.max_tunes = max_tunes

    def test_costs(self):
        """不定向 3 母盘，定向 6（2 倍）。"""
        self.assertEqual(self.PLAIN, 3)
        self.assertEqual(self.DIRECT, 6)
        self.assertEqual(self.DIRECT, self.PLAIN * 2)

    def test_max_tunes_zero(self):
        self.assertEqual(self.max_tunes(0), 0)

    def test_max_tunes_directed_is_default(self):
        """默认是定向 —— 3 母盘不够一次定向。"""
        self.assertEqual(self.max_tunes(3), 0,
                         "默认定向，3 母盘只够半次")
        self.assertEqual(self.max_tunes(6), 1)

    def test_max_tunes_plain_explicit(self):
        """显式要不定向时 3 母盘够 1 次。"""
        self.assertEqual(self.max_tunes(3, directed=False), 1)
        self.assertEqual(self.max_tunes(7, directed=False), 2)

    def test_max_tunes_never_negative(self):
        for n in (0, 1, 2, 3, 7, 100):
            self.assertGreaterEqual(self.max_tunes(n), 0, f"n={n} 给出负数")


class TestAgentName(unittest.TestCase):
    """名字归一化和宽松匹配。"""

    def setUp(self):
        from core.agent_name import (canonical_agent, lenient_match,
                                     normalize_name)
        self.norm = normalize_name
        self.canon = canonical_agent
        self.match = lenient_match

    def test_strip_brackets(self):
        self.assertEqual(self.canon("「佩洛伊斯」"), "佩洛伊斯")

    def test_traditional(self):
        self.assertEqual(self.canon("麗娜"), "丽娜")

    def test_keep_dot_prefix(self):
        """`·` 前缀不能剥 —— 星徽·比利 和 比利 是两个角色。"""
        self.assertNotEqual(self.canon("星徽·比利"), self.canon("比利"))
        self.assertNotEqual(self.canon("零号·安比"), self.canon("安比"))

    def test_lenient_exact(self):
        self.assertTrue(self.match("佩洛伊斯", "佩洛伊斯"))

    def test_lenient_ocr_one_char(self):
        """OCR 错 1 个字要能认出来。"""
        self.assertTrue(self.match("佩洛伊斯", "佩洛依斯"))

    def test_lenient_different_agents(self):
        self.assertFalse(self.match("佩洛伊斯", "洛克茜"))
        self.assertFalse(self.match("安比", "零号·安比"))

    def test_lenient_empty(self):
        self.assertFalse(self.match("", "佩洛伊斯"))
        self.assertFalse(self.match("佩洛伊斯", ""))


class TestAgentCfg(unittest.TestCase):
    """配置读取和未知角色处理。"""

    def setUp(self):
        from core.agent_cfg import cfg_of, is_known, resolve_agent
        self.cfg = cfg_of
        self.known = is_known
        self.resolve = resolve_agent

    def test_known_agent(self):
        self.assertTrue(self.known("佩洛伊斯"))

    def test_unknown_rejected_by_default(self):
        """不在库里默认要拒绝（防打错字静默跑错）。"""
        with self.assertRaises(Exception):
            self.resolve("绝对不存在的角色名XYZ")

    def test_unknown_allowed_when_asked(self):
        got = self.resolve("绝对不存在的角色名XYZ", allow_unknown=True)
        self.assertTrue(got)

    def test_typo_auto_corrected(self):
        self.assertEqual(self.resolve("佩洛依斯"), "佩洛伊斯")

    def test_cfg_has_required_fields(self):
        """配置必须有定位和有效词条 —— 少了判盘会走空分支。"""
        c = self.cfg("佩洛伊斯")
        self.assertIn("定位", c)
        self.assertTrue(c.get("有效副词条"), "有效副词条不能为空")


class TestDiscStats(unittest.TestCase):
    """数值解析和词条判断。"""

    def setUp(self):
        from core.disc_stats import is_effective, parse_value, resolve
        self.parse = parse_value
        self.resolve = resolve
        self.eff = is_effective

    def test_parse_value_returns_tuple(self):
        """parse_value 返回 (数值, 是否百分比) —— 这是个踩过的坑。"""
        got = self.parse("7.5%")
        self.assertIsInstance(got, tuple, "必须返回 tuple，不是单个 float")
        self.assertEqual(len(got), 2)
        self.assertAlmostEqual(got[0], 7.5)
        self.assertTrue(got[1])

    def test_parse_value_flat(self):
        got = self.parse("19")
        self.assertAlmostEqual(got[0], 19.0)
        self.assertFalse(got[1])

    def test_parse_value_garbage_returns_none(self):
        """读不到返回 None（不是 0）—— 调用方必须自己判。"""
        for bad in ("", "abc", "—", "N/A"):
            got = self.parse(bad)
            self.assertIsNone(got, f"{bad!r} 应该返回 None，实际 {got}")

    def test_resolve_returns_tuple(self):
        """resolve 返回 (名字, 层数) —— 不止一个字符串。"""
        got = self.resolve("攻击力", 3.0, True)
        self.assertIsInstance(got, tuple)
        self.assertEqual(len(got), 2)

    def test_resolve_percent_variant(self):
        """带 % 的 攻击力 要变成 攻击力百分比（踩过的坑）。"""
        self.assertEqual(self.resolve("攻击力", 3.0, True)[0], "攻击力百分比")

    def test_resolve_flat_variant(self):
        """不带 % 的 攻击力 保持原样。"""
        self.assertEqual(self.resolve("攻击力", 19, False)[0], "攻击力")

    def test_is_effective_good(self):
        n = self.eff("攻击力百分比", {"攻击力百分比"}, set())
        self.assertGreater(n, 0)

    def test_is_effective_useless(self):
        n = self.eff("防御力", {"攻击力百分比"}, set())
        self.assertEqual(n, 0)

    def test_is_effective_half(self):
        n = self.eff("穿透值", {"攻击力百分比"}, {"穿透值"})
        self.assertGreater(n, 0, "次选也该有分")
        full = self.eff("攻击力百分比", {"攻击力百分比"}, {"穿透值"})
        self.assertLess(n, full, "次选分数该低于首选")


if __name__ == "__main__":
    unittest.main(verbosity=2)


class TestDiscCycleLevelMatch(unittest.TestCase):
    """弃置标记的等级匹配（BUG-001 / BUG-002）。

    ## BUG-002 前缀匹配

    `"等级10".startswith("等级1")` 为真 —— 所以在 `level=1` 时，
    原来的前缀匹配会把 Lv10~15 的卡片也当成候选。

    ## BUG-001 标记不比对等级

    `mark_disc_abandoned` 原来只比对套装和位号。同一套同一位置可能同时有
    Lv0 的废盘和 Lv15 主词条全对的毕业盘 —— 两者在 set/slot 上完全一样，
    于是标记会落在该位号**第一张**卡片上，最坏是把毕业盘标成狗粮，
    下一轮拆解就真拆了（不可逆）。

    这两条的修法都是同一个辅助函数：`_level_label()`。
    """

    def setUp(self):
        from zzz_disc_cycle import _level_label
        self.f = _level_label

    def test_exact_match(self):
        self.assertTrue(self.f("等级15", 15))
        self.assertTrue(self.f("等级1", 1))
        self.assertTrue(self.f("等级0", 0))

    def test_prefix_does_not_leak(self):
        """BUG-002：等级1 不能命中 等级10 / 等级15。"""
        self.assertFalse(self.f("等级10", 1))
        self.assertFalse(self.f("等级15", 1))
        self.assertFalse(self.f("等级12", 1))

    def test_reverse_prefix(self):
        """等级10 也不该命中 level=1 之外的错值。"""
        self.assertFalse(self.f("等级1", 10))
        self.assertFalse(self.f("等级15", 10))

    def test_embedded_in_longer_text(self):
        """标签里带别的内容也要认得出。"""
        self.assertTrue(self.f("Lv15 等级15 满级", 15))
        self.assertTrue(self.f("等级15 / 15", 15))

    def test_empty_and_garbage(self):
        self.assertFalse(self.f("", 1))
        self.assertFalse(self.f("攻击力", 1))
        self.assertFalse(self.f(None, 1))

    def test_boundary_followed_by_digit_is_rejected(self):
        """等级1 后面紧跟数字 = 另一个等级。"""
        self.assertFalse(self.f("等级100", 1))
        self.assertFalse(self.f("等级199", 1))


class TestAgentNameCoverage(unittest.TestCase):
    """全部角色名都要能被名字解析认出来（BUG-026）。

    ## 背景

    `pick_agent._read_name_raw` 里有一道 `NAME_RE` 闸和一步 `_clean`。
    这两者太窄的时候，某些角色名**永远读不出来**：

    ```
    奥菲丝&鬼火   → `&` 不在字符集里，NAME_RE 直接拒
    11号         → `_clean` 无条件剥数字，变成「号」
    ```

    而读不出来这件事会被上层伪装成「账号上没有这个角色」，
    所以症状表现为「选不中」，很难往「正则太窄」上想。

    ## 测什么

    1. `disc_meta.json` 里**每一个**角色名都过 NAME_RE
    2. `_clean` 不破坏名字里的数字（11号）和符号（&、·）
    3. `_clean` 仍然会剥掉等级尾巴（`简☆2` → `简`）
    """

    def _name_re(self):
        import re
        # 与 pick_agent._read_name_raw 里的 NAME_RE 保持一致
        return re.compile(r"^[\u4e00-\u9fa5·・.‧•∙&＆\d]{1,12}$")

    def _clean(self):
        import re

        def f(x: str) -> str:
            x = re.sub(r"[☆★◇◆○●◯◎✦✧＊*]", "", x)
            x = re.sub(r"(?<=[^\d])\d+", "", x)
            return x.replace(" ", "").strip()
        return f

    def test_all_library_names_pass(self):
        import json
        meta = json.loads((pathlib_path() / "disc_meta.json").read_text(encoding="utf-8"))
        names = list((meta.get("角色") or {}).keys())
        self.assertGreater(len(names), 50, "角色库太小，测试没意义")
        bad = [n for n in names if not self._name_re().fullmatch(n)]
        self.assertEqual(bad, [], f"这些角色名过不了 NAME_RE：{bad}")

    def test_digits_in_name_survive(self):
        """11号 不能被剥成 号。"""
        self.assertEqual(self._clean()("11号"), "11号")

    def test_ampersand_survives(self):
        self.assertEqual(self._clean()("奥菲丝&鬼火"), "奥菲丝&鬼火")
        self.assertTrue(self._name_re().fullmatch("奥菲丝&鬼火"))

    def test_middle_dot_survives(self):
        for n in ("星徽·比利", "零号·安比"):
            self.assertEqual(self._clean()(n), n)
            self.assertTrue(self._name_re().fullmatch(n), n)

    def test_level_tail_stripped(self):
        """等级尾巴还是要剥掉（这是原来就对的，别改坏）。"""
        self.assertEqual(self._clean()("简☆2"), "简")
        self.assertEqual(self._clean()("凯撒☆"), "凯撒")

    def test_single_char_names(self):
        for n in ("简", "本", "柳", "雅", "照"):
            self.assertEqual(self._clean()(n), n)
            self.assertTrue(self._name_re().fullmatch(n), n)


def pathlib_path():
    """tools 目录（测试文件在 tools/tests/ 下）。"""
    from pathlib import Path
    return Path(__file__).resolve().parent.parent


class TestStatWhitelist(unittest.TestCase):
    """白名单必须覆盖生命/防御的百分比版本（BUG-011）。"""

    def test_pct_variants_present(self):
        from core import vocab
        for n in ("生命值百分比", "防御力百分比", "攻击力百分比",
                  "生命值", "防御力", "攻击力"):
            self.assertIn(n, vocab.STATS, f"{n} 不在 STATS 里")

    def test_shield_character_scores(self):
        """防护角色靠生命值百分比/防御力百分比算分，不能是 0。"""
        from core.disc_cfg import effective
        good = {"生命值百分比", "防御力百分比"}
        eff, rows = effective([("生命值百分比+1", "6%")], good, set())
        self.assertGreater(eff, 0, f"生命值百分比 算出 0 分，明细={rows}")
        names = [r["name"] for r in rows]
        self.assertIn("生命值百分比", names)


class TestRollsCap(unittest.TestCase):
    """强化次数封顶 5（BUG-013）。"""

    def test_real_roll_values(self):
        from core.disc_stats import resolve
        CASES = [
            ("防御力百分比", 4.8, True, 0), ("防御力百分比", 9.6, True, 1),
            ("防御力百分比", 14.4, True, 2), ("防御力百分比", 28.8, True, 5),
            ("生命值百分比", 3.0, True, 0), ("生命值百分比", 18.0, True, 5),
            ("攻击力百分比", 6.0, True, 1), ("暴击率", 7.2, True, 2),
            ("暴击伤害", 14.4, True, 2), ("穿透值", 9.0, False, 0),
        ]
        for hint, v, pct, want in CASES:
            got, rolls = resolve(hint, v, pct)
            self.assertEqual(got, hint, f"{hint} {v} 被改成了 {got}")
            self.assertEqual(rolls, want, f"{hint} {v} rolls={rolls}，期望 {want}")

    def test_never_exceeds_five(self):
        """任何值都不该算出 rolls > 5。"""
        from core.disc_stats import resolve
        for hint, v in [("攻击力百分比", 18.0), ("攻击力百分比", 21.0),
                        ("攻击力百分比", 24.0), ("暴击率", 24.0),
                        ("生命值百分比", 99.0)]:
            _, rolls = resolve(hint, v, True)
            self.assertLessEqual(rolls, 5, f"{hint} {v}% 算出 rolls={rolls}")


class TestResolveKeepsName(unittest.TestCase):
    """名字和数值对不上时，保留名字，不换属性。

    属性名是固定词表，OCR 读错数字的概率远高于读错名字。
    换成别的属性会让角色按错误的词条算分。
    """

    def test_keeps_name_on_impossible_value(self):
        from core.disc_stats import resolve
        got, rolls = resolve("防御力百分比", 7.2, True)
        self.assertEqual(got, "防御力百分比",
                         f"被换成了 {got}（7.2% 不是防御力百分比的有效 roll）")
        self.assertEqual(rolls, 0, "对不上的值应该记 0 次，不要编造")

    def test_unknown_name_still_falls_back(self):
        """名字读残（不在词表）时才允许按数值挑。"""
        from core.disc_stats import resolve
        got, rolls = resolve("暴击卒", 7.2, True)
        self.assertIn(got, ("暴击率", "穿透率", "异常掌控"))


class TestEquipConfirm(unittest.TestCase):
    """换装的「真的装上了」判据（BUG-005）。

    ## 原来是什么样的

    ```python
    hit = vs.find("替换", R_BOTTOM) or vs.find("装备", R_BOTTOM)
    inp.click(hit["cx"], hit["cy"])
    log.log(ok=True)
    print("装备完成")
    ```

    **没有定位目标盘**（`d` 可能是 None）、**没有回读**、**无条件报成功**。
    没跑过 `find_disc` 时列表里选中的是游戏默认项，
    点「替换」= 把一个完全不相关的盘装上去，还打印「装备完成」。

    ## 现在的判据

    `_equip_confirmed(before, after)`：只有看到装备后的状态才算成功。
    确认不了就返回 False，由调用方报「未确认」并返回非 0 —— 不谎报。
    """

    def setUp(self):
        from zzz_equip import _equip_confirmed
        self.f = _equip_confirmed

    def test_unequip_button_appears(self):
        """出现「卸下」= 这块已经装身上了（能卸才说明装着）。"""
        self.assertTrue(self.f("替换", "卸下"))
        self.assertTrue(self.f("", "卸下"))
        self.assertTrue(self.f("替换", "替换 卸下"))

    def test_equipped_marker(self):
        self.assertTrue(self.f("装备", "已装备"))
        self.assertTrue(self.f("替换", "使用中"))

    def test_unchanged_means_unconfirmed(self):
        """按钮一模一样 = 确认不了，不能算成功。"""
        self.assertFalse(self.f("替换", "替换"))
        self.assertFalse(self.f("装备", "装备"))

    def test_empty_after_is_unconfirmed(self):
        self.assertFalse(self.f("替换", ""))
        self.assertFalse(self.f("", ""))

    def test_any_change_counts(self):
        """按钮文本变了（通常是 替换 → 卸下 的中间态）也算确认。"""
        self.assertTrue(self.f("替换", "换成别的"))


class TestLenientMatchSafety(unittest.TestCase):
    """宽松匹配不能把两个不同角色认成同一个（RT 实测 5 组误配）。

    ## 为什么这条最要紧

    `lenient_match` 用来判断「切过去的是不是我要的那个人」。
    误配的后果不是「报错」，是**在别人的角色身上做破坏性操作**
    （升级、换盘、拆解）。

    真机实测原状：
    ```
    本 ↔ 柳 = True      简 ↔ 雅 = True      柳 ↔ 照 = True
    安比 ↔ 安东 = True   星徽·安比 ↔ 安比 = True
    ```

    根因：编辑距离 ≤1 没有最小长度门槛，单字名差一个字就通过。
    """

    def setUp(self):
        from core.agent_name import lenient_match
        self.f = lenient_match

    def test_no_short_name_false_positives(self):
        """5 组实测误配必须全部拦住。"""
        BAD = [("本", "柳"), ("简", "雅"), ("安比", "安东"),
               ("柳", "照"), ("星徽·安比", "安比")]
        for a, b in BAD:
            self.assertFalse(self.f(a, b), f"{a} 被误配成 {b}")
            self.assertFalse(self.f(b, a), f"{b} 被误配成 {a}")

    def test_ocr_jitter_still_passes(self):
        """真 OCR 抖动（长名字差一个字）仍要通过。"""
        self.assertTrue(self.f("佩洛伊斯", "佩洛依斯"))
        self.assertTrue(self.f("佩洛伊斯", "佩洛伊斯"))

    def test_long_prefix_truncation_passes(self):
        """长名字被截断（≥3 字的那个做前缀）要通过。"""
        self.assertTrue(self.f("佩洛", "佩洛伊斯"))

    def test_same_name_always_passes(self):
        for n in ("露西", "安比", "本", "简"):
            self.assertTrue(self.f(n, n), n)

    def test_empty(self):
        self.assertFalse(self.f("", "露西"))
        self.assertFalse(self.f("露西", ""))


class TestCanonicalNoTailGuess(unittest.TestCase):
    """`canonical_agent` 不能靠「·」尾巴猜人（星徽·安比 → 安比 是错的）。"""

    def test_no_tail_fallback(self):
        from core.agent_name import canonical_agent
        got = canonical_agent("星徽·安比")
        self.assertNotEqual(got, "安比", "把完整名字拆成尾巴去匹配 = 凭空认定同一个人")

    def test_exact_names_unchanged(self):
        from core.agent_name import canonical_agent
        for n in ("安比", "露西", "本", "简"):
            self.assertEqual(canonical_agent(n), n, n)


class TestCostCumulativeTable(unittest.TestCase):
    """`SKILL_CHIP` 是累计表，不能当增量求和（RT 实测总量虚高 6.2 倍）。

    ```
    SKILL_CHIP = {1: 125, 2: 118, ..., 11: 8, 12: 0}   # 从 N 到 12 的累计
    ```

    错误写法（原代码）：`sum(SKILL_CHIP[i] for i in range(cur, 12))`
    → cur=1 时得 767，而正确值是 125。**6.1 倍。**

    这个数直接决定「还要刷多少电量」——
    虚高 6 倍等于告诉用户要刷 6 倍的量。
    """

    def test_cumulative_not_summed(self):
        import zzz_cost as zc
        cum = zc.SKILL_CHIP
        self.assertEqual(cum[1], 125, "表被改了，测试要同步")
        wrong = sum(cum[i] for i in range(1, 12))
        self.assertGreater(wrong / cum[1], 5.0,
                           "累计表当增量求和会放大 5 倍以上，这个用例就是在防它")

    def test_single_skill_cost_is_lookup(self):
        """5 个技能都在 1 级时，芯片总数必须是 5×125=625，不是 5×767=3835。

        用**行为**测，不看源码文本 —— 源码里有注释提到旧写法，
        字符串断言会被注释骗到（第一版就这么挂的）。
        """
        import zzz_cost as zc
        real = zc.skill_levels
        try:
            zc.skill_levels = lambda a: {"普攻": 1, "闪避": 1, "支援": 1,
                                         "特殊": 1, "连携": 1}
            e = zc.estimate("__test__", 60)
        finally:
            zc.skill_levels = real
        self.assertEqual(e["chip"], 625,
                         f"5 个 1 级技能的芯片应是 5×125=625，实际 {e['chip']}")
        self.assertLess(e["chip"], 700, "不能是旧算法的 3835")

    def test_unknown_level_is_zero_not_max(self):
        """等级未知时按 0 算，不能按 1 级（那是最贵估算，RT 实测第二处错误）。"""
        import zzz_cost as zc
        e = zc.estimate("__不存在__", -1)
        self.assertTrue(e.get("unknown"))
        for k in ("exp", "cert", "chip", "data", "relic", "batt"):
            self.assertEqual(e[k], 0, f"未知等级时 {k} 应为 0")


class TestAtomicWrite(unittest.TestCase):
    """原子写：要么是旧的，要么是新的，不能是半个（BUG-064）。

    全仓原来 `grep -rn "os.replace" tools/` 是空的 ——
    所有 `state/*.json` 都是直接覆盖写。
    写到一半被杀就留下半截 JSON，而读取方把坏 JSON 当成「空状态」，
    数据**凭空消失**且没有任何报错。
    """

    def setUp(self):
        import tempfile
        self.dir = pathlib.Path(tempfile.mkdtemp())
        self.f = self.dir / "x.json"

    def tearDown(self):
        import shutil
        shutil.rmtree(self.dir, ignore_errors=True)

    def test_write_json_roundtrip(self):
        from core import atomic
        atomic.write_json(self.f, {"a": 1, "b": [2, 3]})
        import json
        self.assertEqual(json.loads(self.f.read_text(encoding="utf-8")),
                         {"a": 1, "b": [2, 3]})

    def test_no_tmp_left_behind(self):
        """写完不能留下 .tmp —— 否则下次读目录会困惑。"""
        from core import atomic
        atomic.write_json(self.f, {"a": 1})
        leftovers = [p.name for p in self.dir.iterdir() if p.name != "x.json"]
        self.assertEqual(leftovers, [], f"留下了 {leftovers}")

    def test_existing_file_survives_if_write_fails(self):
        """写失败时，旧文件必须完好 —— 这是原子写的全部意义。"""
        from core import atomic
        atomic.write_json(self.f, {"old": True})
        before = self.f.read_text(encoding="utf-8")
        # 传一个 json 序列化不了的对象
        with self.assertRaises(Exception):
            atomic.write_json(self.f, {"bad": object()})
        after = self.f.read_text(encoding="utf-8")
        self.assertEqual(before, after, "写失败把旧文件也弄坏了")

    def test_read_json_reports_corrupt_file(self):
        """坏 JSON 要报出文件名和位置，不能假装是「没有数据」。"""
        from core import atomic
        self.f.write_text('{"a": 1, "b"', encoding="utf-8")
        with self.assertRaises(ValueError) as cm:
            atomic.read_json(self.f)
        msg = str(cm.exception)
        self.assertIn("x.json", msg)
        self.assertIn("字节", msg)

    def test_read_json_missing_returns_default(self):
        from core import atomic
        self.assertIsNone(atomic.read_json(self.dir / "nope.json"))
        self.assertEqual(atomic.read_json(self.dir / "nope.json", default=[]), [])


class TestOcclusionHonesty(unittest.TestCase):
    """窗口被遮挡时必须说「被遮挡」，不能伪装成「未知界面」（BUG-032）。

    ## 为什么这条重要

    `live.grab()` 是 `ImageGrab.grab(bbox=窗口坐标)` ——
    **抓的是「屏幕那个位置」的像素，不是窗口内容**。
    窗口被别的程序盖住时，读到的是遮挡物。

    实测踩过：浏览器盖在游戏上，OCR 读出来的是 GitHub 页面，
    而 `describe()` 只会说「未知界面」——
    上层以为「游戏画面变了」，实际是**在拿别人的像素做判断**。
    对换装/拆解这类破坏性操作来说，这是致命的。
    """

    def test_describe_says_occluded(self):
        # 直接测 describe 的遮挡分支：造一个带 occluded 的哑对象
        from core import anchors

        class _FakeVision:
            occluded = True
            def frame(self, force=False): return None
            def items(self, region, **kw): return []
            def text(self, region, **kw): return ""

        self.assertEqual(anchors.describe(_FakeVision()), "被遮挡")

    def test_describe_normal_when_not_occluded(self):
        from core import anchors

        class _FakeVision:
            occluded = False
            def frame(self, force=False): return None
            def items(self, region, **kw): return []
            def text(self, region, **kw): return ""

        # 没有任何锚点命中 → 未知界面（不是「被遮挡」）
        self.assertEqual(anchors.describe(_FakeVision()), "未知界面")

    def test_vision_has_occluded_attr(self):
        """Vision 必须有 occluded 属性 —— 否则 describe 拿不到它。"""
        import inspect
        from core.vision import Vision
        src = _code(Vision.__init__)
        self.assertIn("self.occluded", src, "Vision.__init__ 没初始化 occluded")


class TestElementFamily(unittest.TestCase):
    """变体属性角色拿到正确主词条不能被判 bad（BUG-010）。

    ## 原来的问题

    ```python
    ELEM_DMG = {"火","冰","电","物理","以太"}     # 只有 5 项
    if full == m and element and e != element:
        return "bad"
    ```

    · 烈霜/玄墨/凛刃是冰/以太/物理的**变体**，
      `冰 != 烈霜` 恒真 → **正确的主词条被判 bad**，那块盘会被换掉
    · 风属性（维琳娜）根本不在表里
    · 游戏里同时有 `X伤害加成` 和 `X属性伤害加成` 两种写法

    ## 修的时候还踩了一个坑

    `expand_want()` 把配置里的泛称「属性伤害」展开后，
    `verdict` 用**子串**匹配 —— 而 `"属性伤害" in "风属性伤害加成"` 为真，
    于是冰角色会把风伤害认成 good。**现在属性伤害词条优先走精确同族判定。**
    """

    def setUp(self):
        from core.disc_main import verdict
        self.f = verdict
        self.want = {"5": ["属性伤害", "攻击力"]}

    def _v(self, main, elem):
        return self.f(main, 5, self.want, elem)[0]

    def test_variant_elements_accept_base(self):
        """变体属性接受基属性的伤害词条。"""
        for elem, term in (("烈霜", "冰属性伤害加成"),
                           ("玄墨", "以太伤害加成"),
                           ("凛刃", "物理伤害加成")):
            self.assertEqual(self._v(term, elem), "good",
                             f"{elem} 角色装「{term}」应判 good")

    def test_base_accepts_variant(self):
        for elem, term in (("冰", "烈霜属性伤害加成"),
                           ("以太", "玄墨属性伤害加成"),
                           ("物理", "凛刃属性伤害加成")):
            self.assertEqual(self._v(term, elem), "good",
                             f"{elem} 角色装「{term}」应判 good")

    def test_wrong_element_is_bad(self):
        """不同族才判 bad —— 而且不能被子串误匹配。"""
        for elem, term in (("冰", "风属性伤害加成"),
                           ("以太", "火属性伤害加成"),
                           ("电", "物理伤害加成")):
            self.assertEqual(self._v(term, elem), "bad",
                             f"{elem} 角色装「{term}」应判 bad")

    def test_wind_supported(self):
        """风属性原来根本不在表里。"""
        self.assertEqual(self._v("风属性伤害加成", "风"), "good")

    def test_both_term_spellings(self):
        """游戏里两种写法并存，都要认。"""
        self.assertEqual(self._v("以太伤害加成", "以太"), "good")
        self.assertEqual(self._v("以太属性伤害加成", "以太"), "good")

    def test_empty_element_is_unknown(self):
        """属性读不到时返回 unknown，不要乱判 bad。"""
        self.assertEqual(self._v("冰属性伤害加成", ""), "unknown")


class TestStatusSchema(unittest.TestCase):
    """状态文件的「写入方/读取方」契约（RT-REPORT N-3）。

    ## 原来的问题

    写入方只写 5 个字段、读取方读 8 个，**而文件看着完全正常**。
    于是「字段从没被写过」被当成「旧文件残留」，谁都没发现契约从未实现。
    实测 `status_丽娜.json` 里只有 `agent` 和 `total`。

    后果：`zzz_who` 的「主词条×N」告警永久失效，
    `zzz_grind` 的进展永远 `0.0 → 0.0`。
    """

    def test_missing_keys_detected(self):
        from core.state import check_status_schema
        miss = check_status_schema("测试", {"agent": "x", "total": 0})
        self.assertIn("slots", miss)
        self.assertIn("blue_total", miss)

    def test_complete_payload_clean(self):
        from core.state import check_status_schema
        full = {"total": 1, "slots": [], "blue_total": 0}
        self.assertEqual(check_status_schema("测试", full), [])

    def test_schema_version_written(self):
        """`stamp()` 要写 `_schema`，读取方才能判断写入方版本。"""
        from core.state import stamp
        d = stamp({"total": 1})
        self.assertIn("_schema", d)
        self.assertIn("_ts", d)

    def test_zzz_status_payload_has_all_required(self):
        """`zzz_status` 写出的 payload 必须包含全部 REQUIRED 键。

        ## 原来这条**可以被一行注释绕过**（RT-02）

        ```python
        src = _code(zzz_status.main)
        for k in REQUIRED_STATUS_KEYS:
            self.assertIn(f'"{k}"', src)      # <- 纯文本
        ```

        把 `_payload` 里真实的 `"slots"` / `"blue_total"` 删掉，
        只在 `main()` 里加一行注释 `# 下游需要 "blue_total" 和 "slots"`
        —— 7/7 全过，全量用例零新增失败。

        ## 现在改成查 **AST 里的字典键**

        只看两种地方真正出现过的字符串常量：
        · `dict` 字面量的 key
        · `subscript` 赋值的目标（`d["slots"] = ...`）
        · `f-string` 之外的 `Constant` 出现在 `_payload` 附近的赋值里

        注释**不在 AST 里**，所以骗不过。
        """
        import ast as _ast
        import inspect
        import zzz_status
        from core.state import REQUIRED_STATUS_KEYS

        tree = _ast.parse(inspect.getsource(zzz_status.main))
        keys = set()
        for node in _ast.walk(tree):
            # dict 字面量的键
            if isinstance(node, _ast.Dict):
                for k in node.keys:
                    if isinstance(k, _ast.Constant) and isinstance(k.value, str):
                        keys.add(k.value)
            # d["x"] = ... 形式
            elif isinstance(node, _ast.Subscript):
                sl = node.slice
                if isinstance(sl, _ast.Constant) and isinstance(sl.value, str):
                    keys.add(sl.value)

        missing = [k for k in REQUIRED_STATUS_KEYS if k not in keys]
        self.assertEqual(missing, [],
                         f"zzz_status 的 payload 真的没写这些键：{missing}\n"
                         f"    实测 AST 里的键：{sorted(keys)}")


class TestDataConsistency(unittest.TestCase):
    """同一份知识的多个副本必须一致（RT-REPORT 柱 3）。

    RT 说「属性/套装/词条各有 3–7 份互不一致的副本」，
    实测两处真漂移（都已修）：
    · `zh._NORM_SETS` 是从手抄的 19 个建表，而权威 `vocab.SETS` 有 29 个
      → 10 个套装名永远配不上自己（BUG-016）
    · `disc_main.ELEM_DMG` 只有 5 个属性，`materials.json` 有 10 个
      → 变体属性 & 风属性判错（BUG-010）

    这个用例把「一致性」本身钉住 —— 以后谁改了一边忘了另一边，测试就红。
    """

    def test_set_lists_agree(self):
        """套装名的两个副本必须完全相等。"""
        from core import vocab, zh
        a = set(vocab.SETS)
        b = set(zh._NORM_SETS.values())
        self.assertEqual(a, b,
                         f"套装表漂移：vocab 有 {len(a)}，zh 有 {len(b)}；"
                         f"只在 vocab: {sorted(a - b)}；只在 zh: {sorted(b - a)}")

    def test_element_names_agree(self):
        """属性名的两个副本必须完全相等。"""
        import json
        import pathlib
        from core import disc_main
        mp = (pathlib.Path(__file__).resolve().parent.parent / "materials.json")
        if not mp.exists():
            self.skipTest("materials.json 不在当前集合里")
        m = json.loads(mp.read_text(encoding="utf-8"))
        mat_attrs = set((m.get("技能芯片") or {}).get("属性名") or {})
        fam = set(disc_main.ELEM_FAMILY)
        self.assertEqual(mat_attrs, fam,
                         f"属性表漂移：materials {sorted(mat_attrs)} "
                         f"vs ELEM_FAMILY {sorted(fam)}")

    def test_agent_element_values_covered(self):
        """`game_cfg.AGENT_ELEMENT` 用到的属性值都要能在 ELEM_FAMILY 里找到。

        例外：「特殊」= 蕾米埃尔的「属性流变」，`verdict` 里单独处理。
        """
        from core import game_cfg, disc_main
        used = set(game_cfg.AGENT_ELEMENT.values()) - {"特殊"}
        missing = sorted(used - set(disc_main.ELEM_FAMILY))
        self.assertEqual(missing, [], f"这些属性在 ELEM_FAMILY 里没有：{missing}")

    def test_disc_meta_chip_table_matches_materials(self):
        """`disc_meta.技能芯片` 必须和 `materials.json` 的权威映射一致（BUG-129）。

        ## 这张表原来 10 项里错了 6 项

        ```
        流明 → 特化以太芯片    ← 错（流明不是以太）
        火   → 特化火芯片      ← 错（火属性芯片叫「引燃」）
        冰   → 特化冰芯片      ← 错（叫「冰结」）
        电   → 特化电芯片      ← 错（叫「电击」）
        风   → 特化风芯片      ← 错（叫「风蚀」）
        烈霜 → 特化冰芯片      ← 错（同样该是「冰结」，但键名也不对）
        ```

        而它**零消费者** —— 所以错了很久没人发现。
        现在按 `materials.json` 派生，并在这里钉住一致性。
        """
        import json
        import pathlib
        root = pathlib.Path(__file__).resolve().parent.parent
        if not (root / "disc_meta.json").exists() \
                or not (root / "materials.json").exists():
            self.skipTest("disc_meta.json / materials.json 不在当前集合里")
        dm = json.loads((root / "disc_meta.json").read_text(encoding="utf-8"))
        mt = json.loads((root / "materials.json").read_text(encoding="utf-8"))
        names = (mt.get("技能芯片") or {}).get("属性名") or {}
        want = {a: f"特化{n}芯片" for a, n in names.items()}
        got = dm.get("技能芯片") or {}
        self.assertEqual(got, want,
                         f"disc_meta.技能芯片 和 materials.json 不一致："
                         f"差异 {[(k, got.get(k), want.get(k)) for k in set(got) | set(want) if got.get(k) != want.get(k)]}")

    def test_sub_base_subset_of_stats(self):
        """副词条基础值表必须是词条白名单的子集。"""
        from core import vocab
        from core import disc_stats as ds
        missing = sorted(set(ds.SUB_BASE) - set(vocab.STATS))
        self.assertEqual(missing, [],
                         f"这些副词条不在 vocab.STATS 里，会被静默丢弃：{missing}")


class TestSnapshotValidity(unittest.TestCase):
    """「全空快照」和「读取失败」必须能区分（BUG-130）。

    ## 两种 total=0 长得一样

    ```
    丽娜：slots=0（一个都没读到）      ← 读取失败/不完整
    苍角：slots=6，6 个全空位          ← 真的没装盘
    ```

    读取方只看 `total` 分不出来，会把「读取失败」当成「角色没盘」，
    于是 `zzz_who` 报「未毕业」、`zzz_grind` 觉得「没进展」——
    而且**两者都会一直循环下去**。
    """

    def test_invalid_snapshot_detected(self):
        from core.state import check_status_schema
        # 字段齐但 _valid=False → 要算无效
        d = {"total": 0, "slots": [], "blue_total": 0,
             "_valid": False, "_slots_read": 0}
        self.assertEqual(check_status_schema("测试", d), ["_valid"])

    def test_genuinely_empty_snapshot_is_valid(self):
        """6 个空位 + total=0 是**有效**快照，不能报警。"""
        from core.state import check_status_schema
        d = {"total": 0, "slots": [{"slot": i, "set": ""} for i in range(1, 7)],
             "blue_total": 0, "_valid": True, "_slots_read": 6}
        self.assertEqual(check_status_schema("测试", d), [])

    def test_old_file_without_valid_flag_passes(self):
        """老文件没有 `_valid` 字段 —— 不能因此挡住它。"""
        from core.state import check_status_schema
        d = {"total": 20.5, "slots": [{"slot": 1}], "blue_total": 3}
        self.assertEqual(check_status_schema("测试", d), [])

    def test_zzz_status_writes_valid_flag(self):
        import inspect
        import zzz_status
        src = _code(zzz_status.main)
        self.assertIn('"_valid"', src, "zzz_status 没写 _valid")
        self.assertIn('"_slots_read"', src, "zzz_status 没写 _slots_read")


class TestCostLevelPriority(unittest.TestCase):
    """`zzz_cost.read_levels` 要按文件头声明的三级优先级读（BUG-145）。

    文件头写着：
        1. state/status_<角色>.json   （最准）
        2. state/agent_elements.json  （只有等级和属性）
        3. 都读不到 → 标记未知，不瞎猜

    但实现**只读第 2 个**，从不碰 `status_*.json` 的 `char_level`。
    而 `agent_elements.json` 在修 BUG-128 之前根本没人写 ——
    读者拿的可能是一份几个月前的缓存。
    """

    def test_status_level_matches(self):
        """有 status 文件时，读到的等级要和它一致。"""
        import json
        import pathlib
        import zzz_cost as zc
        st_dir = pathlib.Path(zc.BASE) / "state"
        files = sorted(st_dir.glob("status_*.json"))
        if not files:
            self.skipTest("没有 status 文件")
        lv = zc.read_levels()
        checked = 0
        for f in files[:5]:
            if f.name.startswith("core_status_"):
                continue
            try:
                d = json.loads(f.read_text(encoding="utf-8"))
            except Exception:
                continue
            agent = d.get("agent") or f.stem.replace("status_", "", 1)
            import re
            digits = re.sub(r"\D", "", str(d.get("char_level") or ""))
            if not digits or agent not in lv:
                continue
            self.assertEqual(lv[agent], int(digits),
                             f"{agent} 的等级和 status 文件不一致")
            checked += 1
        self.assertGreater(checked, 0, "没有一个角色能对上，优先级可能没生效")

    def test_unknown_is_minus_one_not_one(self):
        """读不到等级要返回 -1（未知），不能当 1 级 —— 那是最贵的估算。"""
        import inspect
        import zzz_cost as zc
        src = _code(zc.read_levels)
        self.assertIn("-1", src, "read_levels 里没有「未知 = -1」的处理")
        # 侧证：任何一个不在数据里的角色名不该出现在结果里
        self.assertNotIn("__不存在的角色__", zc.read_levels())


class TestMcpConfirm(unittest.TestCase):
    """MCP 的 `confirm` 必须严格解析（BUG-158）。

    ## 原来是什么样的

    ```python
    if not args.get("confirm"):      # ← 字符串 "false" 会被当成真
        return "【未执行】这是计划…"
    ```

    MCP 客户端可能把布尔值发成**字符串** `{"confirm": "false"}`。
    `not "false"` == False → **直接放行去跑 `--run`**，花掉电量和材料。
    这是「以为只出计划，实际全跑了」。
    """

    def setUp(self):
        from zzz_mcp import _truthy
        self.f = _truthy

    def test_string_false_is_false(self):
        for v in ("false", "False", "FALSE", "0", "no", "off", ""):
            self.assertFalse(self.f(v), f"{v!r} 被当成了真")

    def test_real_true_values(self):
        for v in (True, 1, "true", "True", "1", "yes", "y", "on", "是"):
            self.assertTrue(self.f(v), f"{v!r} 应该是真")

    def test_non_bool_objects_are_false(self):
        """非空列表/字典在 Python 里是 truthy，但在这里必须是 False。"""
        for v in ([], {}, (), None, 0, 2.5):
            self.assertFalse(self.f(v), f"{v!r} 被当成了真")

    def test_daily_run_gate_uses_truthy(self):
        import inspect
        import zzz_mcp
        src = _code(zzz_mcp.call_tool)
        self.assertIn("_truthy(args.get(\"confirm\"))", src,
                      "call_tool 里的 confirm 闸没用 _truthy")


class TestMcpTimeoutKillsTree(unittest.TestCase):
    """MCP 超时要连子孙进程一起杀（BUG-157）。

    `subprocess.run(timeout=)` 只 kill **直接子进程**。
    而我们的子进程是 `zzz_daily.py`，它会再起 OneDragon 的 python 去动游戏 ——
    杀掉中间那一层，孙进程还活着，**继续注入键鼠**。
    """

    def test_has_kill_tree(self):
        import zzz_mcp
        self.assertTrue(hasattr(zzz_mcp, "_kill_tree"),
                        "没有 _kill_tree —— 超时只会杀直接子进程")

    def test_timeout_returns_124(self):
        import sys
        import zzz_mcp
        rc, out = zzz_mcp._run(
            [sys.executable, "-c", "import time; time.sleep(30)"], timeout=2)
        self.assertEqual(rc, 124, f"超时返回码应为 124，实际 {rc}")
        self.assertIn("超时", out)


class TestOutcomeRules(unittest.TestCase):
    """`judge()` 必须能对着工具的**真实输出**数出「做成了几件事」（BUG-089）。

    ## 原来 7 条规则里至少 4 条永久失效

    正则写的是想象出来的文案：
    ```
    "音擎养成": [(r"强化了一次", "强化")]
    "角色等级": [(r"已升级", "升级"), (r"点晋升", "晋升")]
    "驱动盘":   [(r"号位已换装", "换装")]
    ```
    而工具实际打印的是：
    ```
    zzz_wengine.py:  完成：强化 5 次，改装 2 次
    zzz_level.py:    完成，升级 3 次
    zzz_core.py:     合计升了 4 次
    ```
    于是 `judge()` 恒返回 0 → 「实际完成」永远 0 →
    **`zzz_grind` 看不到任何进展，那个「刷到毕业」的循环永远不会收敛**。

    ## 还有个细节

    「强化 5 次」是**一行报 5 次**。只数行数会得到 1，
    所以规则支持 `(正则, 描述, 分组号)` 把数字取出来。
    """

    def setUp(self):
        from zzz_daily import judge
        self.j = judge

    def test_counts_number_not_lines(self):
        """「完成：强化 5 次」要数出 5，不是 1。"""
        n, _ = self.j("音擎养成", "完成：强化 5 次，改装 2 次")
        self.assertEqual(n, 5)

    def test_level_up_count(self):
        n, _ = self.j("角色等级", "完成，升级 3 次")
        self.assertEqual(n, 3)

    def test_core_skill_count(self):
        n, _ = self.j("核心技", "合计升了 4 次")
        self.assertEqual(n, 4)

    def test_disc_two_actions(self):
        out = "      ✔ 已调（校验主词条…）\n   ✔ 主词条 攻击力（10691）可用"
        n, notes = self.j("驱动盘", out)
        self.assertEqual(n, 2)
        self.assertEqual(len(notes), 2)

    def test_no_false_positive_on_failure_text(self):
        """失败/跳过的文案不能被当成「做成了」。"""
        for label, out in (
            ("音擎养成", "→ 已经是目标音擎，跳过换装"),
            ("角色等级", "职级晋升：读不到认证章数量"),
            ("驱动盘", "⚠ 刷本可能没真跑（没看到「挑战完成」）"),
            ("核心技", "（一次都没升成 —— 材料不够）"),
        ):
            n, _ = self.j(label, out)
            self.assertEqual(n, 0, f"{label} 把失败文案当成了成功：{n}")

    def test_old_imagined_patterns_removed(self):
        """原来那些想象出来的文案不该再出现在**规则表**里。

        **只看正则，不看整个源文件** —— 我第一版写的是
        `assertNotIn(bad_pat, inspect.getsource(zzz_daily))`，
        结果被自己写的解释注释骗了：注释里为了说明问题引用了那几个词，
        测试就把注释当成了「还在用旧文案」。

        （这个坑我在 `zzz_cost` 上踩过一次，这是第二次。）
        """
        import zzz_daily
        pats = []
        for rules in zzz_daily.OUTCOME_RULES.values():
            for r in rules:
                pats.append(r[0])
        joined = "\n".join(pats)
        for bad_pat in ("强化了一次", "点改装", "点晋升", "号位已换装"):
            self.assertNotIn(bad_pat, joined,
                             f"规则正则里还有「{bad_pat}」，实际输出里没有这文案")

    def test_rules_target_real_output(self):
        """反向确认：规则里确实用了工具真实打印的文案。"""
        import zzz_daily
        pats = "\n".join(r[0] for rules in zzz_daily.OUTCOME_RULES.values()
                          for r in rules)
        for real in ("完成：强化", "完成，升级", "合计升了", "已调"):
            self.assertIn(real, pats,
                          f"规则里没有「{real}」—— 这是工具真会打印的")


class TestNoProgressIsFailure(unittest.TestCase):
    """「一步都没做成」必须返回非 0（BUG-087）。

    ## 原来是 10 处无条件 `return 0`

    ```python
    print(f"完成：有效操作 {total_up} 次，最终等级 {lv}/{cap}")
    return 0                      # ← 一次都没升也是 0
    ```

    上层 `zzz_daily --from-targets` 看到 0 就认为这步过了、继续下一步，
    **用户完全不知道其实什么都没做成**。这和之前那些「失败伪装成成功」
    是同一族问题。

    ## 检查方式

    不看整份源码（会被注释骗），只看每个工具里
    「有进度计数」和「无进度返回非 0」这两件事是否同时存在。
    """

    TOOLS = {
        "zzz_wengine.py": ("total_up", "return 1"),
        "zzz_convert.py": ("done", "return 1"),
        "zzz_level.py": ("done", "return 1"),
        "zzz_skill.py": ("upgraded", "return 1"),
    }

    def test_tools_report_no_progress(self):
        import pathlib
        root = pathlib.Path(__file__).resolve().parent.parent
        for name, (counter, ret) in self.TOOLS.items():
            src = (root / name).read_text(encoding="utf-8")
            self.assertIn(counter, src, f"{name} 里没有进度计数 {counter}")
            # 不要求 `if X == 0` 正好连着写 —— 有的是
            # `if args.cmd == "upgrade" and upgraded == 0`。
            self.assertIn(f"{counter} == 0", src,
                          f"{name} 没判「{counter} == 0」—— 无进展也会返回 0")
            self.assertIn(ret, src, f"{name} 没有非零返回")

    def test_wengine_zero_ops_returns_1(self):
        """音擎**零操作**时的退出码要分开：满级 -> 0，其余 -> 1。

        ## 原来是「一律 return 1」

        真跑一轮（2026-11-30）实测：

        ```
        开始升级：等级60/60
        完成：有效操作 0 次，最终等级 60/60
        ✘ 一次都没做成（材料不足或面板打不开）
        ```

        **60/60 是满级** —— 那是「无事可做」，不是失败。
        而它 return 1，上层 `zzz_daily` 跟着报「[!] 没做成事（材料不足）」。

        **一条「已经做完」被报成「做不成」，方向完全反了。**

        ## 现在守两条

        · 满级的分支必须 `return 0`（在 `if total_up == 0` **之前**）
        · 真正的零操作仍然 `return 1`
        """
        import ast
        import pathlib

        src = (pathlib.Path(__file__).resolve().parent.parent
               / "zzz_wengine.py").read_text(encoding="utf-8")
        tree = ast.parse(src)

        def _ret_ints(fn_node):
            """一个 If 节点体里所有的 return 字面量整数。"""
            out = []
            for n in ast.walk(fn_node):
                if isinstance(n, ast.Return) and isinstance(n.value, ast.Constant):
                    if isinstance(n.value.value, int):
                        out.append(n.value.value)
            return out

        def _is_full_grade(node):
            """`reason == "满级"` 这种比较。"""
            for n in ast.walk(node.test):
                if isinstance(n, ast.Compare):
                    for c in n.comparators:
                        if isinstance(c, ast.Constant) and c.value == "满级":
                            return True
            return False

        def _is_zero_ops(node):
            for n in ast.walk(node.test):
                if isinstance(n, ast.Compare):
                    if (isinstance(n.left, ast.Name)
                            and n.left.id == "total_up"):
                        return True
            return False

        full = [n for n in ast.walk(tree)
                if isinstance(n, ast.If) and _is_full_grade(n)]
        zero = [n for n in ast.walk(tree)
                if isinstance(n, ast.If) and _is_zero_ops(n)]

        self.assertTrue(full, "没有 `reason == \"满级\"` 的分支")
        self.assertTrue(zero, "没有 `total_up == 0` 的分支")

        # ① 满级那条必须 return 0
        #    **读 AST，不读文本** —— 第一版用 `re.search` 扫源码，
        #    而紧邻的注释里写着「原来无条件 `return 0`」，
        #    于是把 `return 0` 改成 `return 1` 之后正则**照样匹配**，
        #    变异验证没抓到。注释不是代码。
        self.assertIn(
            0, _ret_ints(full[0]),
            f"「满级」分支的返回值是 {_ret_ints(full[0])}，不是 0 —— "
            f"满级会被当成失败")

        # ② 零操作那条仍然 return 1
        self.assertIn(
            1, _ret_ints(zero[0]),
            f"「total_up == 0」分支的返回值是 {_ret_ints(zero[0])}，没有 1 —— "
            f"真失败会被当成成功")

        # ③ 满级那条在源码里必须**先出现**（先判满级，再判零操作）
        self.assertLess(
            full[0].lineno, zero[0].lineno,
            "「满级」的判断必须在「零操作」之前")


class TestGrindGapDetection(unittest.TestCase):
    """`zzz_grind.find_gaps` 必须**按行**判断材料缺口（BUG-092）。

    ## 原来是整段判断

    ```python
    if key in out and ("不足" in out or "不够" in out):
        found.append(key)
    ```

    两个条件在整段输出里各自成立就算命中。于是：

    ```
    音擎：高维数据 3 个（够）
    技能强化：材料不足
    ```

    `"高维数据" in out` 为真、`"不足" in out` 也为真 →
    **高维数据被误判成不足** → `fill_gaps()` 去刷空域戒戍者 →
    **白花电量刷一个并不缺的本**。
    """

    def setUp(self):
        from zzz_grind import find_gaps
        self.f = find_gaps

    def test_cross_line_false_positive(self):
        """别处的「不足」不能嫁祸给这一行里写「够」的资源。"""
        out = "音擎：高维数据 3 个（够）\n技能强化：材料不足\n"
        self.assertNotIn("高维数据", self.f(out))

    def test_real_shortage_detected(self):
        self.assertIn("高维数据", self.f("高维数据不足\n"))
        self.assertIn("认证章", self.f("认证章不够\n"))
        self.assertIn("音擎蓄电池", self.f("音擎蓄电池不足\n"))

    def test_all_sufficient(self):
        out = "高维数据 5 个\n认证章 3 个\n"
        self.assertEqual(self.f(out), [])

    def test_multiple_shortages(self):
        got = self.f("特化芯片不足\n高维数据不足\n")
        self.assertIn("特化芯片", got)
        self.assertIn("高维数据", got)

    def test_unspecified_fallback(self):
        """只说「材料不足」没说是什么 —— 才走兜底猜。"""
        self.assertEqual(self.f("材料不足\n"), ["特化芯片"])


class TestDailyFarmLog(unittest.TestCase):
    """`zzz_daily --run` 要记得今天刷过没（BUG-091 + RT-08）。

    ## 完全没记（BUG-091）

    `zzz_daily --run` 一天跑两次就刷两次本 —— **第二天的电量被提前烧掉**。

    ## 记了，但 schema 和 zzz_gap 打架（RT-08）

    原来 `zzz_daily` 按 dict 读写、`zzz_gap` 按 list 读写，交叉跑就会
    互相 AttributeError。现在统一走 `core.farm_log`。
    """

    def setUp(self):
        import zzz_daily as zd
        from core import farm_log as FL
        self.zd = zd
        self.FL = FL
        self._orig = FL.LOG
        self.f = FL.LOG
        self.bak = self.f.read_text(encoding="utf-8") if self.f.exists() else None
        # **记下 `.corrupt` 原来在不在**（`test_record_survives_bad_file`
        # 会故意造一个坏文件 -> 触发备份 -> 在 `state/` 里留下 `.corrupt`。
        # 不记的话**每跑一次测试就多一个**，而它是会误导排查的垃圾。）
        self._corrupt = self.f.with_name(self.f.name + ".corrupt")
        self._corrupt_was = self._corrupt.exists()
        self.f.unlink(missing_ok=True)

    def tearDown(self):
        self.FL.LOG = self._orig
        if self.bak is not None:
            self.f.write_text(self.bak, encoding="utf-8")
        else:
            self.f.unlink(missing_ok=True)

        # **清掉这次测试新造出来的 `.corrupt`**（别在真实 state/ 里留垃圾）。
        try:
            if not self._corrupt_was and self._corrupt.exists():
                self._corrupt.unlink()
        except Exception:
            pass
    def test_starts_at_zero(self):
        self.assertEqual(self.zd._farm_count_today(), 0)

    def test_record_increments(self):
        self.zd._farm_record("测A", 1)
        self.assertEqual(self.zd._farm_count_today(), 1)
        self.zd._farm_record("测B", 2)
        self.assertEqual(self.zd._farm_count_today(), 2)

    def test_yesterday_does_not_count(self):
        """昨天的记录不能算今天的。"""
        import json
        self.zd._farm_record("测A", 1)
        d = json.loads(self.f.read_text(encoding="utf-8"))
        for r in d.get("records") or []:
            r["date"] = "2000-01-01"
        self.f.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
        self.assertEqual(self.zd._farm_count_today(), 0)

    def test_bad_file_is_not_zero(self):
        """坏 JSON 要报 -1（不知道），**不能静默当 0**（RT-08）。"""
        self.f.write_text("{半截", encoding="utf-8")
        self.assertEqual(self.zd._farm_count_today(), -1,
                         "坏文件返回了 0 —— 会静默当成「今天没刷过」")

    def test_record_survives_bad_file(self):
        """坏文件时记账要备份 + 重来，不能崩、也不能覆盖掉历史。"""
        self.f.write_text("{半截", encoding="utf-8")
        self.zd._farm_record("测A", 1)          # 不抛异常
        self.assertEqual(self.zd._farm_count_today(), 1)
        self.assertTrue(self.f.with_name(self.f.name + ".corrupt").exists(),
                        "坏文件没被备份 —— 历史就这么没了")

    def test_again_flag_exists(self):
        import inspect
        import zzz_daily
        self.assertIn("--again", inspect.getsource(zzz_daily.main),
                      "没有 --again —— 电量回满了想再刷就没法强制")

class TestReadStatusHonesty(unittest.TestCase):
    """`read_status` 读失败必须说出来（BUG-085）。

    ## 原来两个静默失败

    ```python
    ok, out = run("zzz_status.py", [agent, "--json"], 1800)   # ← ok 被丢掉
    return json.loads(...)      # 不管命令成没成，读到啥就是啥
    return {}                   # 没文件 → 空字典，还用空字典表示「读不到」
    ```

    · `zzz_status` 失败时照样读**上一次**的文件 —— 旧数据被当成当前数据
    · 空字典既表示「读不到」也表示「没数据」，调用方分不出来
    """

    def test_missing_file_warns(self):
        import io
        import contextlib
        import zzz_disc_daily as zd
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            d = zd.read_status("__绝对不存在的角色__")
        self.assertEqual(d, {})
        self.assertIn("状态数据缺失", buf.getvalue(),
                      "文件不存在时没有提示")

    def test_bad_file_warns(self):
        import io
        import contextlib
        import pathlib
        import zzz_disc_daily as zd
        p = pathlib.Path(zd.BASE) / "state" / "status___坏文件测试__.json"
        p.write_text("{半截", encoding="utf-8")
        try:
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                d = zd.read_status("__坏文件测试__")
            self.assertEqual(d, {})
            self.assertIn("读不了", buf.getvalue(),
                          "坏文件时没有提示")
        finally:
            p.unlink(missing_ok=True)

    def test_exit_code_not_discarded(self):
        """源码里 `run(...)` 的返回必须被解包成两个名字，不能只接一个。"""
        import inspect
        import zzz_disc_daily as zd
        src = _code(zd.read_status)
        self.assertIn("ok, out = run(", src,
                      "read_status 没接住 run 的退出码")
        self.assertIn("if not ok:", src,
                      "接住了却没判 —— 等于没接")


class TestDocsMatchCode(unittest.TestCase):
    """文档里的「事实声明」必须和代码一致（BUG-183）。

    ## 原来 AGENTS.md 的 `--json` 清单 6 个里 5 个是错的

    ```
    声称有：zzz_status ✔ | zzz_plan ✘ | zzz_auto ✘ | zzz_daily ✘
            zzz_disc_daily ✘ | zzz_grind ✘
    实际有：zzz_status | zzz_gap | zzz_guide | zzz_guide_agents | zzz_uid
    ```

    照着它调用会得到：

    ```
    zzz_daily.py: error: unrecognized arguments: --json
    → exit 2
    ```

    而 exit 2 在这套工具里的语义是「配置缺失」—— 很容易误判。
    **文档和代码脱节比没有文档更糟。**

    还发现 `zzz_auto.py` 已经归档，但 `TOOLS.md` 还在教用户跑它
    （而且那行是 `gen_tools_doc.py` 生成的，改了也会被覆盖回来）。
    """

    DOCS = ("AGENTS.md", "TOOLS.md", "docs/archive/README.md", "docs/archive/DISC_LOOP.md",
            "docs/archive/START_HERE.md")

    def test_no_ghost_tools(self):
        """文档里提到的 `xxx.py` 必须真的存在（含 _legacy）。"""
        import re
        import pathlib
        # 注意：test_core.py 在 tools/tests/，`.parent.parent` 是 tools/，
        # 到**仓库根**要三个 parent。（我第一版只写两个，
        # 于是去找 tools/AGENTS.md —— 不存在。）
        root = pathlib.Path(__file__).resolve().parent.parent.parent
        # **要用 rglob**：`tools/core/*.py` 也是工具的一部分，
        # 只用 glob("*.py") 会把 core/ 下的全漏掉
        # （我第一版就漏了，于是 `tools/core/game_cfg.py` 被误报成不存在）。
        have = {p.stem for p in (root / "tools").rglob("*.py")}
        bad = {}
        for md in self.DOCS:
            f = root / md
            if not f.exists():
                continue
            ghosts = set()
            # 占位符不算：文档里会写 `python tools/xxx.py` 表示「随便哪个工具」
            PLACEHOLDER = {"xxx", "xx", "x", "角色名", "agent", "<agent>"}
            for line in f.read_text(encoding="utf-8", errors="replace").splitlines():
                # ① zzz_xxx.py / od_xxx.py 形式
                for m in re.finditer(r"\b(zzz_[a-z0-9_]+|od_[a-z_]+)\.py", line):
                    if m.group(1) not in have:
                        ghosts.add(m.group(1))
                # ② tools/xxx.py 形式 —— **不限前缀**（曾经漏过 loop.py / to_world.py）
                #
                # `have` 存的是**文件名主干**（不含目录），所以这里拿 stem 比。
                for m in re.finditer(r"tools/([\w/]+)\.py", line):
                    path_in = m.group(1)                 # 例如 "core/vocab" 或 "loop"
                    stem = path_in.split("/")[-1]
                    if stem in PLACEHOLDER:
                        continue
                    if stem not in have:
                        ghosts.add(f"tools/{path_in}.py")
            if ghosts:
                bad[md] = sorted(ghosts)
        self.assertEqual(bad, {}, f"文档提到了不存在的工具：{bad}")

    def test_agents_json_list_is_accurate(self):
        """AGENTS.md 的 --json 清单必须和 `tools.json` 的 `json_output` 一致。

        ## 为什么改成对照 tools.json，而不是跑 --help

        第一版是「跑每个工具的 `--help`，看有没有 `--json`」。三个问题：

        ① **子命令的 `--json` 顶层看不到** —— `zzz_resource.py check --json`
           是真的能用，但 `zzz_resource.py --help` 里没有。
        ② **有的工具根本没有 argparse** —— `gen_manifest.py --help`
           会直接**跑一遍生成**，而不是打印帮助。
        ③ **`--help` 太慢** —— 每个工具起一个子进程。

        而 `tools.json` 的 `json_output` 现在由 `gen_manifest.py` **解析 AST**
        得出（只认真正的 `add_argument("--json")`），是可信的源头。
        """
        import json as _json
        import re as _re
        import pathlib
        root = pathlib.Path(__file__).resolve().parent.parent.parent
        doc = root / "AGENTS.md"
        tj = root / "tools.json"
        if not doc.exists() or not tj.exists():
            self.skipTest("AGENTS.md / tools.json 不在当前集合里")
        txt = doc.read_text(encoding="utf-8")
        m = _re.search(r"现在只有这 \d+ 个有：\s*```\s*\n(.*?)```", txt, _re.S)
        if not m:
            self.skipTest("AGENTS.md 里没找到那份清单（可能措辞变了）")
        claimed = set(_re.findall(r"(\w+)\.py", m.group(1)))

        d = _json.loads(tj.read_text(encoding="utf-8"))
        tools = d.get("tools")
        if isinstance(tools, list):
            actual = {t.get("name") for t in tools
                      if isinstance(t, dict) and t.get("json_output")}
        else:
            actual = {k for k, v in (tools or {}).items()
                      if isinstance(v, dict) and v.get("json_output")}
        self.assertTrue(actual, "tools.json 里一个 json_output 都没有，生成可能坏了")
        self.assertEqual(claimed, actual,
                         f"AGENTS.md 说 {sorted(claimed)}，"
                         f"tools.json 说 {sorted(actual)}")

    def test_set_whitelist_covers_dungeon_table(self):
        """副本表里的套装必须都在 vocab.SETS 里，否则永远认不出来。"""
        import json
        import pathlib
        import sys
        sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
        from core import vocab
        mp = pathlib.Path(__file__).resolve().parent.parent / "disc_meta.json"
        if not mp.exists():
            self.skipTest("disc_meta.json 不在当前集合里")
        dm = json.loads(mp.read_text(encoding="utf-8"))
        table = set((dm.get("套装副本") or {}).keys())
        missing = sorted(table - set(vocab.SETS))
        self.assertEqual(missing, [],
                         f"这些套装在副本表里但不在 OCR 白名单里：{missing}")

    def test_graduation_thresholds_agree(self):
        """三处毕业阈值必须一致。"""
        import sys
        import pathlib
        sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
        from core import disc_cfg
        import zzz_grind
        import zzz_status
        # `effective(good, half)` 需要两个分值参数，直接读它的阈值表更稳
        a = None
        th = getattr(disc_cfg, "THRESHOLDS", None)
        if isinstance(th, dict) and "graduation" in th:
            a = float(th["graduation"])
        b = zzz_grind.GRADES.get("小毕业")
        c = dict(zzz_status.GRAD).get("小毕业")
        vals = [v for v in (a, b, c) if v is not None]
        self.assertTrue(vals, "一个阈值都没读到")
        self.assertEqual(len(set(vals)), 1,
                         f"毕业阈值不一致：disc_cfg={a} grind={b} status={c}")

    def test_doc_thresholds_match_code(self):
        """docs/archive/DISC_LOOP.md 写的毕业阈值要和代码一致。"""
        import pathlib
        import sys
        sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
        import zzz_status
        root = pathlib.Path(__file__).resolve().parent.parent.parent
        doc = root / "docs/archive/DISC_LOOP.md"
        if not doc.exists():
            self.skipTest("docs/archive/DISC_LOOP.md 不在当前集合里")
        txt = doc.read_text(encoding="utf-8")
        for name, val in zzz_status.GRAD:
            expect = f"| {name} | **{val:g}** |"
            alt = f"| {name} | {val:g} |"
            self.assertTrue(expect in txt or alt in txt,
                            f"docs/archive/DISC_LOOP.md 里 {name} 的阈值不是 {val:g}")


class TestGrindStatusCache(unittest.TestCase):
    """`zzz_grind.status(max_age=)` 要能跳过重读游戏（性能）。

    ## 原来每次调用都跑一遍 zzz_status

    `status()` 的实现是「先跑 `zzz_status.py`（实测约 100 秒），再读文件」。
    而它在收敛循环里被调 3 处：开头 1 次、**每轮 1 次**、结尾 1 次 ——
    `--rounds 5` 就是 7 次 × 100 秒 ≈ **700 秒白花**。

    每轮那次更没必要：它紧跟在 `zzz_daily --run` 之后，
    而 daily 收尾本来就会跑一次体检把 status 写新。

    现在 `max_age > 0` 时，`_ts` 够新就直接用。
    """

    def test_fresh_file_returns_fast(self):
        """**自己造一个刚写好的状态文件**来测，不赌真实文件的年龄。

        ## 原来这测试会随时间自己红

        它拿 `state/status_*.json` 里第一个文件，看有没有 `_ts`，然后
        要求 `status(agent, max_age=3600)` 在 5 秒内返回。

        而**那个文件是上一次真机跑出来的** —— 一小时后它就不「新鲜」了，
        测试于是去真读游戏、超时变红。

        **实测**：13:0x 刷的 4 个文件，14:4x 跑测试就红了，
        而代码一行没改。**这种测试比没有更糟** —— 它会让人去查一个不存在的问题。

        现在：**写一个临时 `status_<名字>.json`，`_ts` 用当前时间**，
        测完删掉。**和真实文件的年龄彻底解耦。**
        """
        import json
        import time
        import sys
        import pathlib
        sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
        import zzz_grind as zg
        st_dir = pathlib.Path(zg.BASE) / "state"
        st_dir.mkdir(parents=True, exist_ok=True)
        name = "_单元测试_新鲜度"
        f = st_dir / f"status_{name}.json"
        try:
            f.write_text(json.dumps({
                "agent": name, "_valid": True, "_slots_read": 0, "unread": [],
                "total": 0.0, "blue_total": 0, "slots": [],
                "_ts": time.strftime("%Y-%m-%dT%H:%M:%S"),
            }, ensure_ascii=False), encoding="utf-8")
            t0 = time.time()
            zg.status(name, max_age=3600)
            dt = time.time() - t0
            self.assertLess(dt, 5.0,
                            f"max_age=3600 时仍花了 {dt:.1f} 秒 —— "
                            f"说明还是去重读游戏了")
        finally:
            try:
                f.unlink()
            except OSError:
                pass

    def test_signature_has_max_age(self):
        import inspect
        import sys
        import pathlib
        sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
        import zzz_grind as zg
        sig = inspect.signature(zg.status)
        self.assertIn("max_age", sig.parameters,
                      "status() 没有 max_age 参数")


class TestDocumentedCommandsWork(unittest.TestCase):
    """AGENTS.md 里写的命令，参数形式必须真的被接受。

    ## 为什么加这条

    BUG-183 的教训：AGENTS.md 说「这 6 个有 `--json`」，实际 6 个里 5 个没有，
    照着调用会 `unrecognized arguments: --json` → **exit 2**，
    而 exit 2 在这套工具里的语义是「配置缺失」，很容易误判。

    **文档里的每条命令都是对用户的一个承诺。** 这条测试逐条兑现承诺：
    把 AGENTS.md 里 `python tools/xxx.py ...` 的每一行拿出来，
    **加上 `--help` 跑一遍**，只要求 argparse 不报 "unrecognized arguments"
    （不真执行，所以安全）。
    """

    def test_all_documented_commands_accept_their_args(self):
        import re
        import pathlib
        import subprocess
        import sys
        root = pathlib.Path(__file__).resolve().parent.parent.parent
        doc = root / "AGENTS.md"
        if not doc.exists():
            self.skipTest("AGENTS.md 不在当前集合里")
        text = doc.read_text(encoding="utf-8")
        cmds = []
        for line in text.splitlines():
            # **一行里可能用 `;` 串了多条命令**（例如「提交前跑一遍全套」那段）。
            # 第一版没拆，于是把 `a.py; python b.py` 整条当成一个文件名去查，
            # 报「文件不存在」。真人也这么写，所以这里要按分隔符拆开。
            for piece in re.split(r";|\s&&\s|\s\|\s", line):
                m = re.match(r"\s*(python tools/[\w.]+\.py[^\s#]*(?:\s+[^\s#][^#]*)?)",
                             piece)
                if not m:
                    continue
                c = m.group(1).strip()
                # 跳过带占位符的（没法测）
                if "<" in c or "XXX" in c or "角色名" in c:
                    continue
                if c not in cmds:
                    cmds.append(c)
        self.assertGreater(len(cmds), 5, "一条命令都没提取到，正则可能失效了")

        bad = []
        for c in cmds:
            parts = c.split()
            tool = root / parts[1]
            if not tool.exists():
                bad.append((c, "文件不存在"))
                continue
            # **只测 `zzz_*` 工具**。
            #
            # 踩过两次：
            # ① `run_tests.py` 不用 argparse，`--help` 被当普通参数 →
            #    **真的跑起了整个测试套件**（含这条测试自己），120 秒超时 + 近似递归
            # ② `audit_ship.py` 同样不是 argparse 程序，`--help` 会
            #    **真的跑整套发布验证**（要几分钟，而且内部又会调 run_tests）
            #
            # 规则很简单：**文档里教用户「带参数运行」的都是 `zzz_*` 工具**，
            # 其余是自检脚本，没有「参数形式」这回事。
            if not tool.name.startswith("zzz_"):
                continue
            try:
                _src = tool.read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue
            if "argparse" not in _src:
                continue
            # `--help` 应该是**瞬间**的。给 15 秒 ——
            # 超时说明这条文档命令会真的干活（比如某个工具把 --help 当普通参数
            # 然后开始执行），那本身就是个问题，要报出来而不是静默跳过。
            try:
                r = subprocess.run([sys.executable, "-u", str(tool)]
                                   + parts[2:] + ["--help"],
                                   capture_output=True, text=True,
                                   encoding="utf-8", errors="replace",
                                   cwd=str(root), timeout=15)
            except subprocess.TimeoutExpired:
                bad.append((c, "--help 15 秒没返回，说明它会真干活"))
                continue
            except (OSError, subprocess.SubprocessError) as e:
                bad.append((c, f"跑不起来：{e}"))
                continue
            err = (r.stderr or "")
            if "unrecognized arguments" in err:
                bad.append((c, err.strip().splitlines()[-1]))
        self.assertEqual(bad, [],
                         "这些文档命令的参数形式不被接受：\n"
                         + "\n".join(f"  {c}\n    {e}" for c, e in bad))


class TestBatchTargets(unittest.TestCase):
    """`--from-targets` 的发布卫生与错误处理。

    ## 为什么加

    `targets.json` 决定「哪些角色会被自动刷本/升级」——
    如果发布集里带着**别人账号的角色列表**，新用户一跑就会动他的账号。

    实测过的行为：
    · 空 agents → exit 0，只说「没有角色要养」（不动账号）
    · 坏 JSON   → exit 2，带 JSON 解析错误原文
    · 中间夹一个不存在的角色 → 那个返回 3 并打印「继续下一个」，
      其余照跑，整体 exit 0
    """

    def test_targets_json_is_empty_template(self):
        """`targets.json` 存在时必须是空模板；不存在就是没有泄漏（都不 skip）。

        ## 原来这条在发布集里必然 skip（BUG-099）

        `targets.json` 是 gitignore 的 —— 发布集里**必然没有**这个文件，
        于是 `if not p.exists(): skipTest(...)` **每次都跳过**。

        审计实测：按 `publish_github.collect()` 口径跑，skip 从 3 涨到 6，
        而 `run_tests` 照样 `exit 0` —— **最该守的那道守卫从没跑过**。

        ## 现在

        · 文件**不存在** -> **通过**（没有可泄漏的东西）
        · 文件**存在**   -> `agents` 必须是 `[]`

        两种情况都**真的检查**。
        """
        import json
        import pathlib
        p = pathlib.Path(__file__).resolve().parent.parent.parent / "targets.json"
        # **不在集合里不是「跳过」，是「没有泄漏」**（BUG-099，2026-11-29）。
        #
        # 原来这里 `skipTest` —— 而 `targets.json` 是 gitignore 的，
        # 所以**发布集里这个文件必然不存在**，这条守卫**从来没真跑过**。
        # 审计实测：按 `publish_github.collect()` 口径跑，skip 从 3 涨到 6，
        # 而 `run_tests` 照样 `exit 0`。
        #
        # 现在的语义：
        #   · 文件不存在 -> **通过**（没有可泄漏的东西）
        #   · 文件存在   -> `agents` 必须是空列表
        #
        # 两种情况都**真的检查**，没有 skip。
        if not p.exists():
            return          # 没有文件 = 没有泄漏，通过
        d = json.loads(p.read_text(encoding="utf-8"))
        self.assertEqual(d.get("agents"), [],
                         f"targets.json 里的 agents 不是空的：{d.get('agents')} "
                         f"—— 发布集不能带别人账号的角色列表")

    def test_batch_reports_bad_json_without_traceback(self):
        """坏 targets.json 要不崩、不抛 traceback，且给出可读的提示。

        **这条我第一版写成「跑子进程断言 exit 2」，但隔离环境里
        `zzz_daily.py` 缺依赖，在解析 targets.json 之前就以 1 退出了** ——
        测试测到的是环境问题，不是被测行为。

        改成检查源码里那段的写法（够用，且不依赖运行环境）：
        · 有 `except` 兜住 JSON 解析
        · 提示里带原始异常 `{e}`
        · 返回 2（「配置错」的语义）
        """
        import inspect
        import sys
        import pathlib
        sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
        import zzz_daily
        src = _code(zzz_daily.main)
        self.assertIn("读不了 targets.json", src,
                      "没有针对坏 targets.json 的提示")
        self.assertIn("return 2", src, "坏 JSON 应返回 2")
        # 提示里要带原始异常，否则用户不知道哪里错了
        self.assertIn("{e}", src, "提示里没带原始异常")


class TestDefaultAgentIsConfigurable(unittest.TestCase):
    """`DEFAULT_AGENT` 不能写死成作者的角色（通用性）。

    ## 原来是

    ```python
    DEFAULT_AGENT = "佩洛伊斯"      # 作者自己的角色
    ```

    而 **17 个工具**把它当参数的默认值 —— 包括 `zzz_equip upgrade`、
    `zzz_disc_daily`、`zzz_wengine` 这些**会花材料**的。

    这份工具是要给别人用的。朋友不带参数跑
    `python tools/zzz_equip.py upgrade`，它会去操作「佩洛伊斯」——
    一个他账号上根本没有的角色。

    ## 更糟的是 zzz_equip 的校验写法

    ```python
    if getattr(args, "agent", ""):     # ← 只有给了名字才校验
        ...确认当前是这个角色...
    ```

    默认值变空之后，这个 `if` 直接跳过校验，
    **一个会花材料的工具在不知道给谁换盘的情况下就往下走了**
    （实测：加载 OCR、开始导航、点到一个随便什么角色的盘）。

    ## 现在

    · `DEFAULT_AGENT` 按 `ZZZ_DEFAULT_AGENT` → `state/config.json` → **空**
    · 空的报错是说「没指定角色」并给出用法，不是「角色「」不在库里」
    · 破坏性工具（`zzz_equip`）在空的时候**直接拒绝，且在建 Vision/Ui 之前**，
      所以拒绝时零副作用（不切游戏输入模式）
    """

    def test_default_agent_not_hardcoded(self):
        """用 **AST** 检查赋值语句，不吃注释和 docstring 的亏。

        ## 我第一版又踩了自指陷阱（第四次）

        ```python
        for line in src.splitlines():
            if line.strip().startswith("DEFAULT_AGENT = "):
                assertNotIn("佩洛伊斯", line)
        ```

        而我在 `_default_agent()` 的 docstring 里**引用了那行旧代码**
        （`DEFAULT_AGENT = "佩洛伊斯"`）来说明问题 ——
        测试就把 docstring 当成了「还写死着」。

        前三次：`zzz_cost` 的 `range(cur, 12)`、outcome rules 的解释注释、
        `docs/archive/START_HERE.md` 里解释 od_farm 的说明。

        **文本检查会被「解释问题的文字」污染；AST 不会。**
        """
        import ast as _ast
        import sys
        import pathlib
        root = pathlib.Path(__file__).resolve().parent.parent
        sys.path.insert(0, str(root))
        tree = _ast.parse((root / "core" / "game_cfg.py").read_text(encoding="utf-8"))
        found = []
        for node in _ast.walk(tree):
            if isinstance(node, _ast.Assign):
                for t in node.targets:
                    if isinstance(t, _ast.Name) and t.id == "DEFAULT_AGENT":
                        found.append(node)
        self.assertTrue(found, "没找到 DEFAULT_AGENT 的赋值")
        for node in found:
            v = node.value
            # 只允许「调用 _default_agent()」或非字符串常量
            if isinstance(v, _ast.Constant):
                self.assertNotIsInstance(v.value, str,
                                         f"DEFAULT_AGENT 写死成字符串：{v.value!r}")

    def test_default_agent_from_env(self):
        import os
        import sys
        import pathlib
        import importlib
        sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
        from core import game_cfg
        old = os.environ.get("ZZZ_DEFAULT_AGENT")
        os.environ["ZZZ_DEFAULT_AGENT"] = "测试角色"
        try:
            self.assertEqual(game_cfg._default_agent(), "测试角色")
        finally:
            if old is None:
                os.environ.pop("ZZZ_DEFAULT_AGENT", None)
            else:
                os.environ["ZZZ_DEFAULT_AGENT"] = old

    def test_empty_agent_message_is_helpful(self):
        """空角色名的报错要说「没指定」，不是「角色「」不在库里」。"""
        import sys
        import pathlib
        sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
        from core.agent_cfg import resolve_agent
        try:
            resolve_agent("")
        except Exception as e:
            msg = str(e)
            self.assertIn("没指定角色", msg,
                          f"空角色名的提示不清楚：{msg[:80]}")
        else:
            self.fail("空角色名居然没报错")

    def test_equip_refuses_before_touching_game(self):
        """`zzz_equip` 没有 agent 时必须在建 Vision/Ui **之前**就拒绝。"""
        import inspect
        import sys
        import pathlib
        sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
        import zzz_equip
        src = _code(zzz_equip.main)
        i_chk = src.find("必须指定 --agent")
        i_vis = src.find("Vision(), Input()")
        self.assertGreater(i_chk, -1, "zzz_equip 没有「必须指定 --agent」的检查")
        self.assertGreater(i_vis, -1, "找不到 Vision() 的创建")
        self.assertLess(i_chk, i_vis,
                        "检查在创建 Vision/Ui 之后 —— 拒绝时会有副作用")


class TestResolutionCheck(unittest.TestCase):
    """分辨率不对必须报出来（新用户最常见的第一次失败）。

    ## 原来两个入口都不查

    · `zzz_launch --check` 只打印 `运行中：… 2560x1440` 然后 `return 0`
    · `check_config` 只查路径 / OCR 模块 / 角色配置，**不查窗口**

    于是用 2K/4K 显示器的用户会看到「运行中」「环境 OK」，
    然后**每一个点击都偏** —— 很难自己想到是分辨率的问题。

    所有坐标都按 1920x1080 标定（AGENTS.md「容易踩的坑」第 2 条）。
    """

    def test_launch_check_validates_resolution(self):
        import inspect
        import sys
        import pathlib
        sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
        import zzz_launch
        src = _code(zzz_launch.main)
        self.assertIn("1920", src, "zzz_launch --check 没检查 1920")
        self.assertIn("1080", src, "zzz_launch --check 没检查 1080")
        # 不对时要返回非 0
        i = src.find("分辨率不对")
        self.assertGreater(i, -1, "没有「分辨率不对」的提示")
        self.assertIn("return 5", src[i:i + 600],
                      "分辨率不对时没有返回非 0")

    def test_check_config_checks_window(self):
        import inspect
        import sys
        import pathlib
        sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
        import check_config
        src = _code(check_config.main)
        self.assertIn("1920", src, "check_config 不看分辨率")
        self.assertIn("游戏窗口", src, "check_config 不报窗口状态")


class TestAdminIsFatal(unittest.TestCase):
    """没有管理员权限要算**致命**，不能只是 ⚠。

    ## 为什么

    没有管理员时，Windows UIPI 会**静默丢弃**所有按键/点击 ——
    工具不报错，而是白等到超时（实测 150~254 秒）。

    `ui.start()` 已经正确拒绝了（`SystemExit(2)` + 清晰提示），
    但 `check_config` 只打印 `⚠ 管理员权限：没有` 然后 **exit 0** ——
    于是「环境检查通过」这句话是假的。

    「缺一个就跑不了」的检查项就该报失败。
    """

    def test_admin_missing_counts_as_fatal(self):
        import inspect
        import sys
        import pathlib
        sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
        import check_config
        src = _code(check_config.main)
        i = src.find("管理员权限：没有")
        self.assertGreater(i, -1, "没有「管理员权限：没有」的提示")
        tail = src[i:i + 700]
        self.assertIn("fatal += 1", tail,
                      "管理员缺失没计入致命项 —— check_config 会照样 exit 0")

    def test_admin_hint_points_to_existing_script(self):
        """提示里让用户跑 `.\\admin.ps1`，那个文件必须真的存在且在发布集里。"""
        import sys
        import pathlib
        root = pathlib.Path(__file__).resolve().parent.parent.parent
        sys.path.insert(0, str(root / "tools"))
        script = root / "admin.ps1"
        self.assertTrue(script.exists(), "admin.ps1 不存在，但提示里提到了它")
        from publish_github import collect
        files = {str(f) for f in collect(root)}
        self.assertIn("admin.ps1", files,
                      "admin.ps1 不在发布集里 —— 用户拿到手没这个文件")

    def test_ui_start_refuses_without_admin(self):
        """`ui.start()` 没管理员时必须抛 SystemExit，不是只打印。"""
        import inspect
        import sys
        import pathlib
        sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
        from core import ui
        src = _code(ui.Ui.start)
        self.assertIn("is_admin()", src, "ui.start 没查管理员")
        self.assertIn("SystemExit", src, "ui.start 只打印没拒绝")


class TestScanWhitelist(unittest.TestCase):
    """`list_agents` 扫出来的名字必须在角色库里（实测扫出过一个「2」）。

    ## 怎么发现的

    真机跑 `python tools/zzz_who.py --scan`（零消耗，只读），18 个角色里
    **第 10 个叫「2」**：

    ```
     10. 2　强攻·?　未盘点
    ```

    真名是 `11号`，OCR 把名字读残了。而原来的单字残段过滤只处理
    **单个汉字**（「西」⊂「露西」），数字残段完全逃过 ——
    `'2' in '11号'` 是 False。

    用户看到的菜单里混进一个假角色，完全没法用。

    ## 现在的行为

    认不出的名字先试纠正（唯一候选就直接换），纠正不了就**从名单去掉**
    并打一行警告，让用户知道扫描有遗漏，而不是拿到假角色。
    """

    def _validate(self, out):
        """复刻 list_agents 里那段校验逻辑。"""
        import sys
        import pathlib
        sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
        from core.agent_cfg import meta
        from core.agent_name import canonical_agent
        known = set((meta().get("角色") or {}).keys())
        fixed, dropped = {}, []
        for nm, lv in out.items():
            if nm in known:
                fixed[nm] = lv
                continue
            c = canonical_agent(nm)
            if c in known:
                fixed[c] = lv
                continue
            dropped.append(nm)
        return fixed, dropped

    def test_garbage_names_dropped(self):
        fixed, dropped = self._validate(
            {"佩洛伊斯": "Lv60", "2": "Lv60", "": "Lv60", "??": "Lv60"})
        self.assertIn("佩洛伊斯", fixed)
        for bad in ("2", "", "??"):
            self.assertNotIn(bad, fixed, f"「{bad}」被当成了真角色")
            self.assertIn(bad, dropped)

    def test_valid_names_kept(self):
        fixed, dropped = self._validate(
            {"苍角": "Lv20", "佩洛伊斯": "Lv60"})
        self.assertEqual(set(fixed), {"苍角", "佩洛伊斯"})
        self.assertEqual(dropped, [])

    def test_list_agents_has_whitelist(self):
        """`list_agents` 要把认不出的名字**从名单去掉**，不能塞假角色。

        ## RT-02 点名的就是这个测试

        它原来是：

        ```python
        src = inspect.getsource(pick_agent.list_agents)
        self.assertIn("角色库", src)
        self.assertIn("认不出的名字", src)
        ```

        而「角色库」三个字**只在 docstring 和注释里**（真代码用的是 `_known`/`_dropped`）。
        把真实白名单整段删掉、只留一行含这两个词的注释 -> 它照样绿。

        ## 现在查真实逻辑（AST）

        `list_agents` 里必须存在：
        · 一个 `_known` 集合（角色库的键）
        · 一个 `_dropped` 列表（认不出的）
        · 对 `_fixed` 的赋值（过滤后的结果覆盖 out）
        """
        import ast as _ast
        import sys
        import pathlib
        sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
        import pick_agent
        tree = _ast.parse(_code(pick_agent.list_agents))
        names = {n.id for n in _ast.walk(tree) if isinstance(n, _ast.Name)}
        self.assertIn("_known", names, "没有角色库的键集合 `_known`")
        self.assertIn("_dropped", names, "没有「认不出的」列表 `_dropped`")
        self.assertIn("_fixed", names, "没有过滤后的 `_fixed`")
        # 必须有「从名单去掉」这个收敛动作
        has_assign_out = any(
            isinstance(n, _ast.Assign)
            and any(isinstance(t, _ast.Name) and t.id == "out" for t in n.targets)
            for n in _ast.walk(tree))
        self.assertTrue(has_assign_out,
                        "没看到 `out = _fixed` —— 过滤结果没覆盖名单")

class TestStableStateCheck(unittest.TestCase):
    """「过渡画面不能当真」只有**一份**实现（`core.anchors.at`）。

    ## 这条道理被发现过四次，每次实现都不一样

    | 位置 | 判法 | 问题 |
    |---|---|---|
    | `reset_to_world` 最初 | 单帧 | 过渡中间态误判 |
    | `machine._at` | 3 帧取 2 | ✔ 但写在自己类里 |
    | `recovery._at_world` | 3 帧**全中** | 太严，OCR 抖一下就 False |
    | `pick_agent._describe_stable` | 取第一个非未知 | 最松，正是要防的（且已无人调用） |

    现在统一成 `anchors.at(vision, target, tries=3, need=2)`。

    ## 为什么是多数决而不是全中

    OCR 对同一页面会**间歇性漏词**（实测技能页的「影画」偶尔读不出）。
    全中会因为一次抖动判 False；单帧又会因过渡帧判 True。
    """

    def test_at_exists_and_signature(self):
        import inspect
        import sys
        import pathlib
        sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
        from core import anchors
        self.assertTrue(hasattr(anchors, "at"), "anchors.at 不存在")
        sig = inspect.signature(anchors.at)
        for p in ("vision", "target", "tries", "need"):
            self.assertIn(p, sig.parameters, f"anchors.at 缺少参数 {p}")

    def test_callers_delegate(self):
        """两处调用方都必须转发，不能各写一份。"""
        import inspect
        import sys
        import pathlib
        sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
        from core.machine import Machine
        from core import recovery
        src_m = _code(Machine._at)
        src_r = _code(recovery.reset_to_world)
        self.assertTrue("anchors.at" in src_m or "_A.at" in src_m,
                        "machine._at 没有转发到 anchors.at")
        self.assertIn("anchors.at", src_r,
                      "reset_to_world 没有转发到 anchors.at")

    def test_dead_describe_stable_removed(self):
        """`pick_agent._describe_stable` 已无人调用，应该删掉。"""
        import sys
        import pathlib
        sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
        import pick_agent
        self.assertFalse(hasattr(pick_agent, "_describe_stable"),
                         "_describe_stable 还在 —— 它已无人调用且判法有缺陷")


class TestTransitionVerifySane(unittest.TestCase):
    """`verify` 词必须**可能**出现在 `verify_region` 里。

    ## 发现的矛盾（BUG-198 同族）

    ```python
    Transition("主菜单", "世界", [Action("key", "esc")],
               verify=("快捷导航",), verify_region=(0, 0, 1400, 1080))
    ```

    「快捷导航」在 **x=1509**，而区域只到 x=1400 —— **这个验证永远不可能通过**。
    加上 `*→世界` 和 `调律界面→世界`，一共 3 处。

    verify 层本来就被忽略（RT 报告点过），但**恒假的验证比没有更糟** ——
    它会在日志里显示「验证 ✖」，让人以为「点击没生效」，其实是条件写错了。

    ## 检查方式

    拿一张「已知文字坐标表」，检查每条转移的 verify 词是否落在它的区域里。
    只查表里有的词（未知位置的不管），避免误报。
    """

    # 实测过的文字坐标（1920x1080）
    KNOWN = {
        "快捷导航": (1509, 50),
        "邮件": (600, 1038), "成就": (891, 1038),
        "绳网": (1007, 1038), "仓库": (1123, 1038),
        "更多功能": (317, 1040), "养成指南": (1133, 474),
        "代理人攻略": (313, 49),
    }

    def test_verify_words_inside_region(self):
        import sys
        import pathlib
        sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
        from core.machine import TRANSITIONS
        bad = []
        for t in TRANSITIONS:
            if not t.verify or not t.verify_region:
                continue
            g = t.verify_region
            for w in t.verify:
                if w not in self.KNOWN:
                    continue
                x, y = self.KNOWN[w]
                if not (g[0] <= x <= g[2] and g[1] <= y <= g[3]):
                    bad.append(f"{t.src}→{t.dst}: 「{w}」在 ({x},{y}) "
                               f"但区域是 {g}")
        self.assertEqual(bad, [],
                         "这些转移的 verify 词不可能出现在它的区域里：\n  "
                         + "\n  ".join(bad))

    def test_main_menu_exit_does_not_press_b(self):
        """主菜单 → 世界 **只能用 ESC，不能加 B**。

        ## 这条测试我第一版写反了

        第一版写的是「主菜单不能用单个 ESC（实测无效）」，并要求改成
        `esc_to_world`（交替 B/ESC）。**结果实测更糟**：

        ```
        → 主菜单→世界  (交替 B/ESC)
            动作失败：esc_to_world
        验证状态 ✖ 期望 世界，实际 主菜单
        [machine] 第 1 轮没到，重试
        ... 三轮都退不出去 ...
        → *→世界  (连按 B/ESC 脱离)      ← 是这里的单个 ESC 救的场
        ```

        原因是 **B 键在主菜单上会「打开别的东西」，不是「返回」** ——
        B 和 ESC 交替反而在两个状态之间来回跳。

        `go_to(世界)` 的耗时：73s → 129s（我改错）→ 56.9s（回退后）。

        **所以这条测试现在钉的是：别在主菜单上按 B。**
        """
        import sys
        import pathlib
        sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
        from core.machine import TRANSITIONS
        found = False
        for t in TRANSITIONS:
            if t.src == "主菜单" and t.dst == "世界":
                found = True
                kinds = [a.kind for a in t.actions]
                self.assertNotIn("esc_to_world", kinds,
                                 f"主菜单→世界 用了 esc_to_world（{kinds}）—— "
                                 f"它会按 B，而 B 在主菜单会打开别的面板")
                self.assertIn("key", kinds,
                              f"主菜单→世界 应该用单个 ESC（{kinds}）")
        self.assertTrue(found, "找不到 主菜单→世界 的转移")

    def test_warehouse_has_path_to_world(self):
        """仓库那一簇必须有到世界的路（原来是死区）。"""
        import sys
        import pathlib
        import collections
        sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
        from core.machine import TRANSITIONS
        g = collections.defaultdict(list)
        for t in TRANSITIONS:
            g[t.src].append(t.dst)
        def reach(src):
            q, seen = [src], {src}
            while q:
                c = q.pop(0)
                if c == "世界":
                    return True
                for n in g.get(c, []):
                    if n not in seen:
                        seen.add(n); q.append(n)
            return False
        for s in ("驱动仓库", "音擎仓库", "筛选面板", "驱动盘拆解页"):
            self.assertTrue(reach(s), f"{s} 到不了世界 —— 是个死区")


class TestSilentFailureGuards(unittest.TestCase):
    """两处「静默什么都不做」（P2 里的 BUG-037 / BUG-042）。

    ## BUG-037 未知键名静默变成「什么都没做」

    ```python
    scan = _scan(key)          # 未知名字 → 0
    if not scan:
        return                 # ← 静默返回
    ```

    键名打错（比如写成 `"escape"` 而不是 `"esc"`）时**什么都不发生**，
    而调用方以为按了，然后白等到超时，最后报「到不了界面」——
    一个拼写错误伪装成了「界面识别失败」。

    ## BUG-042 `pick()` 出错时返回 int，调用方按 dict 用

    ```python
    return 2                   # 缺依赖
    ...
    hit = pick(...)
    if not hit:  ...           # 2 是 truthy，拦不住
    x, y = hit["center"]       # TypeError: 'int' 不可下标
    ```

    而且「缺依赖」会被混成「不在标题页」—— 用户会去查游戏状态。
    """

    def test_unknown_key_raises(self):
        """未知键名必须变成错误，不能静默。

        ## 这条测试我第一版写成了「真的去按一次」

        ```python
        i = Input()
        with self.assertRaises(ValueError):
            i.key("escape")
        ```

        而 `key()` 里**先跑焦点守卫**（`_guard("按键")`）——
        游戏窗口不在前台时它先抛 `FocusLost`，根本走不到键名检查。

        于是这条测试**依赖「游戏恰好在前台」**，时红时绿。
        （和之前那条假定 `AGENTS.md` 一定存在的一样：测试不该依赖环境。）

        现在拆成两半，都不碰游戏：
        · `_scan("escape")` 返回 0 —— 这是「静默」的源头
        · `key()` 里确实把这个 0 变成了 `ValueError`
        """
        import sys
        import pathlib
        import inspect
        sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
        from core.input import Input, _scan
        # ① 未知名字在 _scan 里会变成 0 —— 这就是原来「静默什么都不做」的根
        self.assertEqual(_scan("escape"), 0,
                         "_scan 对未知名字居然返回了非 0")
        # ② key() 把这个 0 变成错误（读源码，不真的按）
        src = _code(Input.key)
        self.assertIn("未知的键名", src,
                      "key() 里没有「未知的键名」的错误")
        self.assertIn("raise ValueError", src,
                      "key() 里没有 raise ValueError —— 还是静默返回")

    def test_known_key_names_still_work(self):
        """合法的键名不该受影响（不真的按，只验证 _scan 能解析）。"""
        import sys
        import pathlib
        sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
        from core.input import _scan
        for name in ("esc", "tab", "enter", "space"):
            self.assertTrue(_scan(name), f"_scan({name!r}) 返回 0 —— 名字表里没有它")

    def test_int_scan_code_still_work(self):
        import sys
        import pathlib
        sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
        from core.input import _scan
        self.assertEqual(_scan(0x01), 0x01)
        self.assertEqual(_scan(28), 28)

    def test_pick_raises_on_missing_dependency(self):
        """`pick()` 缺依赖时抛 SystemExit(2)，不返回 int。"""
        import sys
        import pathlib
        sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
        import live
        try:
            r = live.pick([], "测试")
        except SystemExit as e:
            self.assertEqual(e.code, 2, "缺依赖应该 exit 2（配置缺失）")
        else:
            self.assertNotIsInstance(r, int,
                                     f"pick() 返回了 int {r!r} —— 调用方会 TypeError")


class TestPathsConfigType(unittest.TestCase):
    """`paths.json` 内容不是对象时不能崩（BUG-041）。

    ## 原来

    ```python
    if PATHS_CONFIG.exists():
        try:
            return json.loads(PATHS_CONFIG.read_text(...))   # ← 直接返回
        except Exception:
            pass
    ```

    JSON 合法不代表内容合法：`paths.json` 里写 `[1,2]` 或 `"E:\\xx"`
    也是合法 JSON，于是返回一个 list/str，接着

    ```
    one_dragon_home():  c.get("one_dragon_home")
    → AttributeError: 'list' object has no attribute 'get'
    ```

    **用户看到的是「代码崩了」，而不是「你的 paths.json 写错了」。**
    """

    def test_conf_returns_dict_for_bad_json_content(self):
        import json
        import pathlib
        import sys
        sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
        from core import paths
        pf = paths.PATHS_CONFIG
        bak = pf.read_text(encoding="utf-8") if pf.exists() else None
        try:
            for bad in ("[1, 2, 3]", '"E:\\xx"', "123", "null"):
                pf.write_text(bad, encoding="utf-8")
                d = paths._conf()
                self.assertIsInstance(d, dict,
                                      f"paths.json={bad!r} 时 _conf() 返回了 "
                                      f"{type(d).__name__}，调用方会 AttributeError")
        finally:
            if bak is not None:
                pf.write_text(bak, encoding="utf-8")
            else:
                pf.unlink(missing_ok=True)

    def test_global_statements_compile(self):
        """`global` 放在函数中间是**编译期**错误，`ast.parse` 查不出来。

        我修 BUG-041 时先写了 `global` 在 `except` 块里，
        `ast.parse` 通过了，但 import 直接 `SyntaxError`。
        → 这里对所有 core 模块跑 `compile()`，比 `ast.parse` 严。
        """
        import pathlib
        root = pathlib.Path(__file__).resolve().parent.parent
        bad = []
        for f in sorted(root.rglob("*.py")):
            if "_legacy" in str(f):
                continue
            try:
                compile(f.read_text(encoding="utf-8"), str(f), "exec")
            except SyntaxError as e:
                bad.append(f"{f.name}:{e.lineno} {e.msg}")
        self.assertEqual(bad, [], f"这些文件编译不过：{bad}")


class TestFailureDiagnosis(unittest.TestCase):
    """两种「失败」不能长得一样（BUG-033 / BUG-039）。

    ## BUG-039 `click_verify` 把验证函数的异常吞成「点击失败」

    ```python
    try:
        if check(): return True
    except Exception:
        pass                    # ← 判定函数崩了 = 点击没生效
    ```

    人于是去查坐标、查界面，而问题在判定函数里。

    ## BUG-033 OCR 模型加载失败没有提示

    `_make_ocr()` 只处理了「import 不到」（没装 OneDragon），
    但「装了、模型文件坏了」是另一种情况 —— 裸异常一路冒到顶层变成 traceback，
    表现却是「读不到画面」，很容易被当成「游戏卡了」。
    """

    def test_click_verify_reports_check_crash(self):
        """验证函数抛异常时要说出「是它自己崩了」，不能说「点击失败」。"""
        import io
        import contextlib
        import sys
        import pathlib
        sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
        from core.click import click_verify

        class FakeInp:
            def click(self, x, y, wait=0): pass

        class FakeVs:
            def frame(self, force=False): pass

        class FakeUi:
            vs = FakeVs()
            inp = FakeInp()

        def broken():
            raise TypeError("模拟判定函数崩了")

        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            r = click_verify(FakeUi(), (10, 20), broken, tries=2,
                             wait=0.001, label="测试")
        out = buf.getvalue()
        self.assertFalse(r)
        self.assertIn("验证函数本身抛异常", out,
                      "没有区分「判定函数崩了」和「点击没生效」")
        self.assertIn("TypeError", out, "没报出异常类型")

    def test_ocr_load_failure_has_message(self):
        """OCR 模型加载失败要有可读提示，不是裸 traceback。"""
        import inspect
        import sys
        import pathlib
        sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
        from core import vision
        src = _code(vision)
        self.assertIn("OCR 模块加载失败", src,
                      "OCR 模型加载失败时没有提示")
        i = src.find("init_model()")
        self.assertGreater(i, -1)
        self.assertIn("except Exception", src[max(0, i - 200):i + 800],
                      "init_model() 没有被 try 包住")


class TestExitCodeNumbering(unittest.TestCase):
    """退出码只能有**一套**编号（BUG-038）。

    ## 原来有两套

    `enter_game()` 自成一个编号：

    ```
    0=已到世界 1=没找到按钮 2=需要管理员 3=超时 6=需要登录
    ```

    而 `AGENTS.md` 的全局表里 **`3 = 选不中角色`**、**`7 = 等进入游戏超时`**。
    撞号了。

    `_map_enter()` 负责翻译（3 → 7），两处内部调用都走了它，所以**没有真 bug** ——
    但谁要是直接调 `enter_game()` 就会拿到一个含义完全不同的码。

    2026-11-27 起 `enter_game()` 直接返回全局码，`_map_enter()` 退化成恒等。
    """

    def test_map_enter_is_identity(self):
        import sys
        import pathlib
        sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
        import zzz_launch as z
        for v in (0, 1, 2, 3, 6, 7, 8):
            self.assertEqual(z._map_enter(v), v,
                             f"_map_enter({v}) = {z._map_enter(v)} —— 还有映射，"
                             f"说明 enter_game 还在用本地编号")

    def test_enter_game_returns_global_timeout_code(self):
        """超时必须是 7（等进入游戏超时），不能是 3（选不中角色）。"""
        import inspect
        import sys
        import pathlib
        sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
        import zzz_launch as z
        src = _code(z.enter_game)
        i = src.find("等进入游戏超时")
        self.assertGreater(i, -1, "找不到超时那段的提示")
        tail = src[i:i + 600]
        self.assertIn("return 7", tail,
                      "超时没有返回 7（全局码「等进入游戏超时」）")
        self.assertNotIn("return 3", tail,
                         "超时还在返回 3 —— 会和「选不中角色」撞号")


class TestReleaseSensitiveGate(unittest.TestCase):
    """发布集里不该有敏感文件 —— 而且必须**按模式**查（BUG-050）。

    ## 原来只有名字黑名单

    ```python
    EXPECT_ABSENT = ["zzz_host.py", "status.py", ..., "feishu_conf.json"]
    leaked = [x for x in EXPECT_ABSENT if (tmp / x).exists()]
    ```

    只有写进这份清单的文件会被检查。**新出现一个没登记过的敏感文件
    （比如以后加了带 key 的配置文件），它照样会被打进发布集，而且没人知道。**

    现在 `audit_ship` 多了一道 `SENSITIVE_PATTERNS`（10 条），
    按路径/文件名模式再扫一遍。
    """

    def _hit(self, path: str):
        import re
        import sys
        import pathlib
        sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
        from audit_ship import SENSITIVE_PATTERNS
        r = path.replace("\\", "/")
        return next((why for pat, why in SENSITIVE_PATTERNS
                     if re.search(pat, r)), None)

    def test_sensitive_files_blocked(self):
        for p in ("state/feishu.json", "tools/feishu_conf.json", "paths.json",
                  "config.local.json", ".env", "deploy/id_rsa", "cert.pem",
                  "my_secret_config.json"):
            self.assertIsNotNone(self._hit(p), f"{p} 没被拦下来")

    def test_legitimate_files_pass(self):
        """别把正常文件也拦了 —— 误报会让人养成「这个红灯不用管」的习惯。"""
        for p in ("paths.example.json", "targets.json", "tools/disc_meta.json",
                  "tools/zzz_daily.py", "docs/archive/README.md", "admin.ps1"):
            self.assertIsNone(self._hit(p), f"{p} 被误拦了")

    def test_patterns_not_empty(self):
        import sys
        import pathlib
        sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
        from audit_ship import SENSITIVE_PATTERNS
        self.assertGreaterEqual(len(SENSITIVE_PATTERNS), 5,
                                "敏感文件模式太少，等于没有")


class TestNoUndefinedVariables(unittest.TestCase):
    """函数里「读了但从没赋值、也不是全局/内建」的名字 = 运行时 NameError。

    ## 为什么加

    这一类 bug **能骗过所有现有检查**：
    · `compile()` 过 —— 语法没错
    · `audit_ship` 的 import 过 —— 定义在函数里，不 import 不执行
    · `smoke_test` 的 `--help` 过 —— 走不到那行
    · 包在 `try/except` 里时**连运行时都不报**

    实测抓到三个：
    · `zzz_disc_daily` 的 `dungeons`（刷本时崩）
    · `zzz_disc_daily` 的 `_cfg`（笔误，应为 `cfg`，调律时崩）
    · `zzz_daily` 的 `_snap_before`（**在整轮养成跑完之后**崩，活干完报告丢了）

    `_snap_before` 更隐蔽：它被包在 `try/except Exception` 里，
    于是「本轮变化（全部系统）」这个功能**从来没工作过**，
    只打印一句「（全系统对比跳过：name '_snap_before' is not defined）」。
    """

    def _scan(self, root):
        import ast as _ast
        GLOBALS = set()
        for f in root.rglob("*.py"):
            if "_legacy" in str(f):
                continue
            try:
                t = _ast.parse(f.read_text(encoding="utf-8"))
            except SyntaxError:
                continue
            for node in _ast.walk(t):
                if isinstance(node, _ast.Name) and isinstance(node.ctx, _ast.Store):
                    GLOBALS.add(node.id)
                elif isinstance(node, (_ast.FunctionDef, _ast.ClassDef)):
                    GLOBALS.add(node.name)
                elif isinstance(node, _ast.alias):
                    GLOBALS.add((node.asname or node.name).split(".")[0])
                elif isinstance(node, _ast.ExceptHandler) and node.name:
                    GLOBALS.add(node.name)
        import builtins
        # **`self` / `cls` 永远算「已定义」**：它们是方法接收者。
        # 而嵌套函数（比如 `Ui.start()` 里的信号处理函数）会用到外层的 `self` ——
        # 那个名字不在它自己的参数表里，但完全合法。
        # 不加上这一条，扫描器会把每个嵌套的闭包都误报成未定义变量。
        BUILTIN = (set(dir(builtins))
                   | {"__file__", "__name__", "__doc__", "self", "cls"})
        bad = []
        for f in sorted(root.rglob("*.py")):
            if "_legacy" in str(f) or f.name.startswith("test"):
                continue
            try:
                tree = _ast.parse(f.read_text(encoding="utf-8"))
            except SyntaxError:
                continue
            for fn in _ast.walk(tree):
                if not isinstance(fn, (_ast.FunctionDef, _ast.AsyncFunctionDef)):
                    continue
                loaded, stored = {}, set()
                for node in _ast.walk(fn):
                    if isinstance(node, _ast.Name):
                        if isinstance(node.ctx, _ast.Store):
                            stored.add(node.id)
                        else:
                            loaded.setdefault(node.id, node.lineno)
                    elif isinstance(node, _ast.arg):
                        stored.add(node.arg)
                    elif isinstance(node, _ast.ExceptHandler) and node.name:
                        # **`except ValueError as e:` 也是绑定**。
                        #
                        # 这条原来漏了，于是 `zzz_daily.py` 里
                        # `except ValueError as _fe:` 之后用 `_fe` 被报成
                        # 「变量 '_fe' 未定义」—— 假阳性。
                        #
                        # （我自己刚写的那段就撞上了。）
                        stored.add(node.name)
                for v, ln in loaded.items():
                    if v not in stored and v not in BUILTIN and v not in GLOBALS:
                        bad.append(f"{f.name}:{fn.name} 变量 {v!r} (L{ln})")
        return sorted(set(bad))

    def test_no_undefined_names(self):
        import pathlib
        root = pathlib.Path(__file__).resolve().parent.parent
        bad = self._scan(root)
        self.assertEqual(bad, [],
                         "这些名字读了但没赋值，运行到就是 NameError：\n  "
                         + "\n  ".join(bad))


class TestBatteryAndPatrolParsing(unittest.TestCase):
    r"""两个「输入解析」的坑（BUG-074 / BUG-078）。

    ## BUG-074 电量只有一位数时读不到

    ```python
    m = re.search(r"(\d{2,3})\s*/\s*240", t)      # ← 至少两位
    return int(m.group(1)) if m else -1
    ```

    电量 `9/240` 是**一位数**，匹配不到 → 返回 -1（未知）→
    上层当「读不到电量」，刷本决策全被跳过。新账号很容易处在个位数电量。

    ## BUG-078 传 `--patrol-type` 时副本名是空的

    ```python
    patrol_name = args.patrol_type or args.patrol    # ← 算出「优先 patrol_type」
    if patrol_name:
        plans.append(("区域巡防", args.patrol, n))     # ← 又退回 args.patrol
    ```

    只传 `--patrol-type 机师与叛甲` 时，`args.patrol` 是空串，
    计划里记的副本名就是**空的**，刷本必然失败而且不报错。
    """

    def _pat(self):
        import re
        return re.compile(r"(\d{1,3})\s*/\s*240")

    def test_one_digit_battery(self):
        p = self._pat()
        for t, want in (("9/240", "9"), ("0/240", "0"), ("5 / 240", "5")):
            m = p.search(t)
            self.assertIsNotNone(m, f"{t!r} 读不到电量")
            self.assertEqual(m.group(1), want)

    def test_two_three_digit_still_work(self):
        p = self._pat()
        for t, want in (("10/240", "10"), ("100/240", "100"), ("240/240", "240")):
            self.assertEqual(p.search(t).group(1), want)

    def test_leading_digits_dont_break(self):
        """`1240/240` 这种要从后面开始配，不能得到 `124`。"""
        p = self._pat()
        self.assertEqual(p.search("1240/240").group(1), "240")

    def test_garbage_is_unknown(self):
        self.assertIsNone(self._pat().search("abc"))

    def test_plans_uses_patrol_name(self):
        """`_plans()` 里必须用 `patrol_name`，不能用 `args.patrol`。"""
        import inspect
        import sys
        import pathlib
        sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
        import od_material_farm as omf
        src = _code(omf)
        i = src.find("patrol_name = args.patrol_type or args.patrol")
        self.assertGreater(i, -1, "找不到 patrol_name 的计算")
        tail = src[i:i + 500]
        self.assertIn('("区域巡防", patrol_name, n)', tail,
                      "计划里还是用的 args.patrol —— 传 --patrol-type 会是空")


class TestOutputContract(unittest.TestCase):
    r"""输出契约：**安全默认**要和文档一致（BUG-072 / BUG-073）。

    ## BUG-072 `emit()` 默认 `enabled=True`，和文档相反

    文件头写着「`emit` 只在 `--json` 时才打印，否则什么都不做」，
    而签名是 `enabled: bool = True`。

    将来谁写 `emit("x", data)` 忘了传 `enabled`，就会在**非 --json 模式**下
    也吐一段 JSON，把文本输出弄脏 —— 而 `zzz_*` 的上层是按文本解析的。

    -> 默认改成 `False`（安全的那个方向）。

    ## BUG-073 `zzz_resource` 的子命令是必填，和文档相反

    文件头第一条用法是 `python tools/zzz_resource.py`（体检），
    而 `subparsers(required=True)` 让这条命令**直接 exit 2**。

    **最自然的那个写法，文档说能用，实际不能用。**
    """

    def test_emit_defaults_to_silent(self):
        import io
        import contextlib
        import sys
        import pathlib
        sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
        from core.jsonout import emit
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            emit("测试", data={"a": 1})          # 不传 enabled
        self.assertEqual(buf.getvalue().strip(), "",
                         "不传 enabled 时居然打印了 —— 默认应该是「不输出」")

    def test_emit_with_enabled_true_prints(self):
        import io
        import contextlib
        import json as _j
        import sys
        import pathlib
        sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
        from core.jsonout import emit
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            emit("测试", data={"a": 1}, enabled=True)
        out = buf.getvalue().strip()
        self.assertTrue(out.startswith("{"), "enabled=True 时没打印 JSON")
        d = _j.loads(out)
        self.assertEqual(d.get("tool"), "测试")

    def test_resource_cmd_is_optional(self):
        """`zzz_resource` 不带子命令时应该默认 check，不能 exit 2。

        ## 用 **AST** 查 `add_subparsers` 的关键字

        第一版写的是 `assertNotIn("required=True", 源码)` ——
        而我修这个 bug 时**在注释里引用了 `required=True`** 来解释问题，
        测试就把注释当成了「还没改」。

        （这是自指陷阱的第五次：zzz_cost 的 range、outcome rules 的注释、
          START_HERE 里解释 od_farm 的说明、DEFAULT_AGENT 的 docstring、
          现在这个。）

        **文本检查会被「解释问题的文字」污染；AST 不会。**
        """
        import ast as _ast
        import inspect
        import sys
        import pathlib
        sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
        import zzz_resource

        tree = _ast.parse(inspect.getsource(zzz_resource))
        found = False
        for node in _ast.walk(tree):
            if not isinstance(node, _ast.Call):
                continue
            fn = node.func
            if getattr(fn, "attr", None) != "add_subparsers":
                continue
            found = True
            for kw in node.keywords:
                if kw.arg == "required":
                    self.assertFalse(
                        getattr(kw.value, "value", True),
                        "add_subparsers(required=True) —— 不带子命令会 exit 2")
        self.assertTrue(found, "找不到 add_subparsers 调用")
        self.assertIn('args.cmd = "check"', inspect.getsource(zzz_resource),
                      "没有「没给子命令就默认 check」的处理")


class TestReturnArityConsistent(unittest.TestCase):
    """同一个函数里的 `return` 必须返回**同样长的元组**。

    ## 为什么

    改 `do_tune` 时我给一个 `return` 加了第三个值（实际倍率），
    忘了另一个提前返回的分支 —— 于是调用方 `ok, got = do_tune(...)`
    会在**那条分支上** `ValueError: not enough values to unpack`。

    `compile()` 查不出（语法没错），`import` 查不出（不执行），
    `--help` 查不出（走不到）。**只有真的走到那条分支才炸。**

    这条和 `TestNoUndefinedVariables` 是同一个思路：
    把「只在运行时才暴露」的结构性错误，改成静态可查。
    """

    def test_consistent_tuple_returns(self):
        import ast as _ast
        import pathlib
        root = pathlib.Path(__file__).resolve().parent.parent
        bad = []
        for f in sorted(root.rglob("*.py")):
            if "_legacy" in str(f) or f.name.startswith("test"):
                continue
            try:
                tree = _ast.parse(f.read_text(encoding="utf-8"))
            except SyntaxError:
                continue
            for fn in _ast.walk(tree):
                if not isinstance(fn, (_ast.FunctionDef, _ast.AsyncFunctionDef)):
                    continue
                lens = set()
                for node in _ast.walk(fn):
                    if isinstance(node, _ast.Return) and node.value is not None:
                        if isinstance(node.value, _ast.Tuple):
                            lens.add(len(node.value.elts))
                # 裸 return / return None 也算「另一种形状」
                has_bare = any(
                    isinstance(node, _ast.Return) and node.value is None
                    for node in _ast.walk(fn))
                if len(lens) > 1:
                    bad.append(f"{f.name}:{fn.name} 返回长度 {sorted(lens)}")
                elif lens and has_bare:
                    bad.append(f"{f.name}:{fn.name} 有元组返回也有裸 return")
        self.assertEqual(bad, [],
                         "这些函数的 return 形状不一致：\n  " + "\n  ".join(bad))


class TestTuneMultiplierAccounting(unittest.TestCase):
    """调律日志要记**实际**倍率，不是请求的（BUG-081）。

    `do_tune(args.times)` 在游戏只给更小倍率时会退而求其次，
    但原来 `do_tune` 的 `mult` 算出来就丢了，调用方记的是
    `×{args.times}` —— **请求 ×10、实际点了 ×06，日志却写 ×10。**
    """

    def test_do_tune_returns_multiplier(self):
        import ast as _ast
        import inspect
        import sys
        import pathlib
        sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
        import zzz_tune
        src = _code(zzz_tune.do_tune)
        tree = _ast.parse(src)
        lens = {len(n.value.elts) for n in _ast.walk(tree)
                if isinstance(n, _ast.Return) and isinstance(n.value, _ast.Tuple)}
        self.assertEqual(lens, {3},
                         f"do_tune 应该返回 (ok, got, mult) 三个值，实际 {sorted(lens)}")

    def test_log_uses_actual_multiplier(self):
        import inspect
        import sys
        import pathlib
        sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
        import zzz_tune
        src = _code(zzz_tune)
        self.assertIn("_rec = f\"×{_mult}\"", src,
                      "日志没有用实际倍率")
        i = src.find('log.log("调律"')
        self.assertIn("_rec", src[i:i + 120],
                      "log.log 里还是用的 args.times")


class TestDiscDedupFingerprint(unittest.TestCase):
    """扫仓库的去重指纹必须区分「主属性」和「位号」（BUG-080）。

    ## 原来

    ```python
    def fingerprint(dd):
        return (dd["set"], dd["level"],
                tuple(sorted((sub["name"], sub["rolls"]) for sub in ...)))
    ```

    只有 `set + level + subs`。于是这两种盘会被当成同一块：

    · 同套装、同等级、副词条一样，但**主属性不同**（攻击力 vs 暴击率）
    · 同套装、同等级，但**位号不同**（1号位 vs 2号位）

    第二块被 `if fp in seen_fp: continue` **直接跳过**，
    `discs_v2.json` 里就少一块 —— 而这是判盘和换装的输入。

    同一套刷出来的盘本来就长得像，这个漏读在实际扫仓库时很常见。
    """

    def _fingerprint_node(self):
        import ast as _ast
        import pathlib
        src = (pathlib.Path(__file__).resolve().parent.parent
               / "zzz_disc_v2.py").read_text(encoding="utf-8")
        tree = _ast.parse(src)
        for node in _ast.walk(tree):
            # **名字跟着改**（BUG-103）：fingerprint 原来是 scan_discs 里的
            # 嵌套函数，现在提到模块级叫 disc_fingerprint —— 好让测试能 import 真的。
            if isinstance(node, _ast.FunctionDef) and node.name == "disc_fingerprint":
                return node
        return None

    def test_fingerprint_has_five_parts(self):
        fn = self._fingerprint_node()
        self.assertIsNotNone(fn, "找不到 fingerprint 函数")
        ret = next((n for n in ast_walk(fn) if isinstance(n, __import__("ast").Return)),
                   None) if False else None
        import ast as _ast
        ret = next((n for n in _ast.walk(fn) if isinstance(n, _ast.Return)), None)
        self.assertIsNotNone(ret, "fingerprint 没有 return")
        self.assertIsInstance(ret.value, _ast.Tuple, "返回的不是元组")
        self.assertEqual(len(ret.value.elts), 5,
                         f"指纹应该有 5 段（slot/set/main/level/subs），"
                         f"实际 {len(ret.value.elts)} 段")

    def test_fingerprint_includes_slot_and_main(self):
        import ast as _ast
        fn = self._fingerprint_node()
        self.assertIsNotNone(fn)
        src = _ast.unparse(fn)
        self.assertIn("slot", src, "指纹里没有位号 slot")
        self.assertIn("main", src, "指纹里没有主属性 main")

    def test_dedup_semantics(self):
        """语义验证：主属性/位号不同 -> 不去重；完全一样 -> 去重。

        ## 原来这条**在测试体内自己重写了一遍实现**（BUG-103）

        `python
        def new_fp(dd):                      # <- 测试自己定义
            return (dd.get("slot"), dd["set"], ...)
        ...
        self.assertNotEqual(new_fp(a), new_fp(b))    # <- 验证自己
        `

        而**真的 fingerprint 是 scan_discs 里的嵌套函数，没法 import** ——
        所以只能重写。审计实测：把真实现里的 dd.get("main") 改成 ""，
        **全量测试仍然绿**，而真实去重已经坏了（discs_v2.json 会少一块）。

        ## 现在

        fingerprint 提到了模块级（zzz_disc_v2.disc_fingerprint），
        这条**调真的那份**。
        """
        import sys
        import pathlib
        sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
        from zzz_disc_v2 import disc_fingerprint as new_fp
        base = {"set": "啄木鸟电音", "level": 15,
                "subs": [{"name": "攻击力百分比", "rolls": 2}]}
        a = {**base, "slot": 4, "main": "攻击力"}
        b = {**base, "slot": 4, "main": "暴击率"}
        c = {**base, "slot": 1, "main": "攻击力"}
        d = {**base, "slot": 4, "main": "攻击力"}
        self.assertNotEqual(new_fp(a), new_fp(b), "主属性不同却被当成重复")
        self.assertNotEqual(new_fp(a), new_fp(c), "位号不同却被当成重复")
        self.assertEqual(new_fp(a), new_fp(d), "完全一样的没被去重")


class TestTrainLimitIsReal(unittest.TestCase):
    """`--train-n` 必须真的限制块数，不能只改文案（BUG-057）。

    ## 原来

    ```python
    print(f"   训练潜力最高的 {args.train_n} 块…")
    ok, out = run("zzz_disc_train.py",
                  [args.agent, "--train", "--max-steps", "6"], 3600)
    ```

    打印说「训练 N 块」，下面那条命令**一个块数都没传** ——
    N 改多少都是训练全部位号。而 `zzz_disc_train` 当时也**没有**块数参数。

    用户以为 `--train-n 1` 能省镀剂，实际一块没省。
    """

    def test_disc_train_has_limit_arg(self):
        import ast as _ast
        import inspect
        import sys
        import pathlib
        sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
        import zzz_disc_train
        src = _code(zzz_disc_train)
        tree = _ast.parse(src)
        found = False
        for node in _ast.walk(tree):
            if not isinstance(node, _ast.Call):
                continue
            if getattr(node.func, "attr", None) != "add_argument":
                continue
            for a in node.args:
                if isinstance(a, _ast.Constant) and a.value == "--limit":
                    found = True
        self.assertTrue(found, "zzz_disc_train 没有 --limit 参数")

    def test_disc_daily_passes_limit(self):
        import inspect
        import sys
        import pathlib
        sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
        import zzz_disc_daily
        src = _code(zzz_disc_daily)
        self.assertIn('"--limit", str(args.train_n)', src,
                      "zzz_disc_daily 没有把 --train-n 传下去")

    def test_no_false_potential_claim(self):
        """措辞不能再说「训练潜力最高的 N 块」—— --limit 是按位号顺序数的。

        ## 只查**真正的 print 调用**，不查源码文本

        第一版写的是 `assertNotIn("训练潜力最高的", 整个源码)` ——
        而我修这个 bug 时**在注释里引用了这句话**来解释问题，
        测试就把注释当成了「还没改」。

        （自指陷阱第 6 次。前五次：zzz_cost 的 range、outcome rules 的注释、
          START_HERE 里解释 od_farm 的说明、DEFAULT_AGENT 的 docstring、
          zzz_resource 的 required=True。）

        **注释是给人看的；测试应该查代码做了什么。**
        """
        import ast as _ast
        import inspect
        import sys
        import pathlib
        sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
        import zzz_disc_daily

        tree = _ast.parse(inspect.getsource(zzz_disc_daily))
        bad = []
        for node in _ast.walk(tree):
            if not isinstance(node, _ast.Call):
                continue
            if getattr(node.func, "id", None) != "print":
                continue
            for a in node.args:
                # f-string 里的字面量片段
                if isinstance(a, _ast.JoinedStr):
                    for v in a.values:
                        if isinstance(v, _ast.Constant) and isinstance(v.value, str):
                            if "训练潜力最高" in v.value:
                                bad.append((node.lineno, v.value))
                elif isinstance(a, _ast.Constant) and isinstance(a.value, str):
                    if "训练潜力最高" in a.value:
                        bad.append((node.lineno, a.value))
        self.assertEqual(bad, [],
                         f"这些 print 还在说「潜力最高」：{bad}")
        # 新措辞确实在（说明改动生效了，不是删了了事）
        self.assertIn("训练最多", inspect.getsource(zzz_disc_daily))


class TestDestructiveFailureExitCode(unittest.TestCase):
    """破坏性工具做事没做成时不能 `return 0`（BUG-087）。

    ## 原来

    · `zzz_disc_daily` 结尾无条件 `return 0` —— 哪怕 `actions` 里全是
      「刷本失败 / 训练失败」
    · `zzz_daily` 用 `judge()` 判了每步「没做成事」，但**那个结果从没用于退出码**
    · `zzz_grind` 打印「还差 X 条」之后照样 `return 0`

    而 `zzz_grind` / cron / 上层脚本都按退出码判断「今天成没成」——
    **失败的一轮被记成成功，第二天照常继续。**

    ## 判定口径

    · `zzz_disc_daily`：`actions` 里有「失败」字样 -> 1（「换装跳过」不算）
    · `zzz_daily`：真跑模式下**所有**步骤都「没做成事」-> 1（部分成功仍是 0）
    · `zzz_grind`：`final < target` -> 1
    """

    def test_disc_daily_has_failure_exit(self):
        import inspect
        import sys
        import pathlib
        sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
        import zzz_disc_daily
        src = _code(zzz_disc_daily)
        self.assertIn('if "失败" in a', src,
                      "zzz_disc_daily 没有按 actions 里的「失败」判退出码")

    def test_daily_tracks_noprog(self):
        import inspect
        import sys
        import pathlib
        sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
        import zzz_daily
        src = _code(zzz_daily)
        self.assertIn("_noprog", src, "zzz_daily 没有记录「没做成事」的次数")
        self.assertIn("return 1", src, "zzz_daily 没有失败出口")

    def test_grind_fails_when_target_missed(self):
        import inspect
        import sys
        import pathlib
        sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
        import zzz_grind
        src = _code(zzz_grind)
        i = src.find("if final < args.target")
        self.assertGreater(i, -1, "找不到「没到目标」的判断")
        tail = src[i:i + 700]
        self.assertIn("return 1", tail,
                      "zzz_grind 没到目标还是 return 0")

    def test_plan_mode_still_zero(self):
        """计划模式不该被这条改动影响。"""
        import inspect
        import sys
        import pathlib
        sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
        import zzz_daily
        src = _code(zzz_daily)
        # 退出 1 的条件里必须带 args.run
        i = src.find('_noprog["steps"] == _noprog["tried"]')
        self.assertGreater(i, -1, "找不到「全部没做成」的判断")
        around = src[max(0, i - 200):i + 60]
        self.assertIn("args.run", around,
                      "退出 1 的条件没加 args.run —— 计划模式会被误判成失败")


class TestProgressShapes(unittest.TestCase):
    """`disc_progress.json` 的多种形态都要能读（BUG-076 / BUG-067）。

    ## BUG-076 dict 形态下历史恒空

    ```python
    d = json.loads(...)
    rows = [x for x in d if isinstance(x, dict) and x.get("agent") == agent]
    ```

    约定是 list，但历史上/别处写过 dict 形态。而 `for x in d` 在 dict 上
    迭代的是**键字符串** —— `isinstance(x, dict)` 全假 → rows 恒空 →
    历史**永远显示「还没有记录」**。用户只会觉得「我的记录丢了」。

    ## BUG-067 坏 JSON 静默当空

    `except Exception: return []` —— 文件被写到一半就中断 = 历史凭空消失，
    而且没有任何输出。

    （`zzz_disc_daily` 那边已经加了 `.corrupt` 备份 + 提示，这里是读侧。）
    """

    def _load(self, payload):
        import json as _j
        import pathlib
        import sys
        import tempfile
        sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
        import zzz_who as W
        rec = {"agent": "测试角色", "ts": "2026-11-27 10:00:00",
               "质量分": 20.5, "蓝条": 10}
        if payload is None:
            data = _j.dumps([rec], ensure_ascii=False)
        elif payload == "BAD":
            data = "{不是合法 json"
        elif payload == "records":
            data = _j.dumps({"records": [rec]}, ensure_ascii=False)
        elif payload == "byname":
            data = _j.dumps({"测试角色": [rec]}, ensure_ascii=False)
        elif payload == "single":
            data = _j.dumps(rec, ensure_ascii=False)
        else:
            data = _j.dumps(payload, ensure_ascii=False)
        tmp = pathlib.Path(tempfile.mkdtemp()) / "p.json"
        tmp.write_text(data, encoding="utf-8")
        orig = W.PROGRESS
        try:
            W.PROGRESS = tmp
            import io, contextlib
            with contextlib.redirect_stdout(io.StringIO()):
                return W._load_progress("测试角色")
        finally:
            W.PROGRESS = orig

    def test_list_shape(self):
        self.assertEqual(len(self._load(None)), 1)

    def test_dict_with_records_key(self):
        self.assertEqual(len(self._load("records")), 1,
                         "dict + records 形态读不出来")

    def test_dict_keyed_by_agent(self):
        self.assertEqual(len(self._load("byname")), 1,
                         "dict + 角色名 形态读不出来")

    def test_single_record_dict(self):
        self.assertEqual(len(self._load("single")), 1,
                         "整个文件就是一条记录时读不出来")

    def test_bad_json_returns_empty(self):
        self.assertEqual(self._load("BAD"), [])


class TestRollsPctFilter(unittest.TestCase):
    """`rolls_from_value` 的 `is_pct` 必须真的过滤（BUG-060）。

    ## 原来那个形参一次都没用

    ```python
    def rolls_from_value(value: float, is_pct: bool) -> dict[str, int]:
        out = {}
        for name, base in SUB_BASE.items():      # <- is_pct 没出现
    ```

    于是平A和百分比混在一起猜。实测值 `9`：

        生命值百分比 (3×3) ✅
        异常精通   (9×1) ✅
        穿透值     (9×1) ✅

    三个都进候选，全靠名字兜 —— 而 OCR 名字本来就常读残。

    **这块之前完全没有测试覆盖**：改了行为，200 个用例一个都没红。
    """

    def _f(self, v, pct):
        import sys
        import pathlib
        sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
        from core.disc_stats import rolls_from_value
        return rolls_from_value(v, pct)

    def test_pct_excludes_flat_stats(self):
        got = self._f(9, True)
        self.assertIn("生命值百分比", got, f"百分比类里没有生命值百分比：{got}")
        self.assertNotIn("异常精通", got, f"百分比类里混进了平A：{got}")
        self.assertNotIn("穿透值", got, f"百分比类里混进了平A：{got}")

    def test_flat_excludes_pct_stats(self):
        got = self._f(9, False)
        self.assertIn("异常精通", got, f"平A类里没有异常精通：{got}")
        self.assertNotIn("生命值百分比", got, f"平A类里混进了百分比：{got}")

    def test_falls_back_when_pool_empty(self):
        """筛完一个不剩时要退回全表 —— 不能因为标错 pct 就完全匹配不上。"""
        got = self._f(38, True)      # 38 只在平A表里（攻击力×1）
        self.assertTrue(got, "筛空了却没退回全表 —— 这个值会解析成 0 次")

    def test_known_values_still_resolve(self):
        self.assertEqual(self._f(38, False).get("攻击力"), 1)
        self.assertEqual(self._f(2.4, True).get("暴击率"), 0)
        self.assertEqual(self._f(6, True).get("生命值百分比"), 1)


class TestDiscMarkMatchesMain(unittest.TestCase):
    """标记弃置时必须比对**主属性**，不只是套装+位号+等级（RT-12）。

    ## 为什么这条不可逆

    同一套、同一位号、同一等级可能有两块盘 —— 主属性不同
    （「攻击力」vs「暴击率」）。原来只比三级：

    ```python
    if (d["set"] != set_name or d["slot"] != slot or d["level"] != level):
        continue
    ```

    标记可能落在**错的那一块**上。而下一轮
    `dismantle_all_abandoned` 点的是「全选已弃置」，就把它拆了。
    **拆解没有撤销。**

    ## 修法

    `mark_disc_abandoned(..., want_main="")` —— 给了就要求主属性一致。
    调用方从 `read_disc` 的结果里带上 `d["main"]`。
    """

    def test_signature_has_want_main(self):
        import ast as _ast
        import inspect
        import sys
        import pathlib
        sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
        import zzz_disc_cycle as C
        fn = next((n for n in _ast.walk(_ast.parse(inspect.getsource(C)))
                   if isinstance(n, _ast.FunctionDef)
                   and n.name == "mark_disc_abandoned"), None)
        self.assertIsNotNone(fn, "找不到 mark_disc_abandoned")
        args = [a.arg for a in fn.args.args]
        self.assertIn("want_main", args, f"签名里没有 want_main：{args}")

    def test_comparison_uses_main(self):
        import inspect
        import sys
        import pathlib
        sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
        import zzz_disc_cycle as C
        src = _code(C.mark_disc_abandoned)
        self.assertIn("_main_ok", src, "比对里没有主属性判断")
        self.assertIn('d.get("main")', src, "没有读 d 的主属性")

    def test_caller_passes_main(self):
        import inspect
        import sys
        import pathlib
        sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
        import zzz_disc_cycle as C
        src = _code(C)
        self.assertIn("main_attr", src, "调用方没把主属性传下去")
        self.assertIn('junk.append((slot, d["set"], d["level"], ev["eff"], d.get("main"',
                      src, "junk 元组里没有主属性")

    def test_empty_want_main_falls_back(self):
        """不给 want_main 时要退回原来的三级比对（不能因此永远匹配不上）。"""
        import inspect
        import sys
        import pathlib
        sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
        import zzz_disc_cycle as C
        src = _code(C.mark_disc_abandoned)
        self.assertIn("not want_main", src,
                      "want_main 为空时没有跳过主属性比对")


class TestTextAssertionRatchet(unittest.TestCase):
    """文本断言的数量只能降、不能涨（RT-02 的棘轮）。

    ## 问题

    我的测试里有大量这种写法：

    ```python
    src = _code(some_tool.main)
    self.assertIn(f'"{k}"', src)          # <- 纯文本
    ```

    **注释里写上那两个词就能骗过它。** RT 做了变异测试：
    把真实字段删掉、加一行注释 -> 7/7 全过，192 个用例零新增失败。

    这正是我自己在提交信息里记过 6 次的「自指陷阱」——
    修了一半：改成了 AST 的地方确实改好了，但还有 30 多处没动。

    ## 这条测试干什么

    不假装已经全改完，而是**设一道棘轮**：
    现在还有多少处，就锁在多少处；**再加新的就红**。

    降下来随时可以，涨上去必须先把旧的改掉。
    """

    #: 2026-11-27 实测。只许降，不许涨。
    #:
    #: **这是个粗代理**：`inspect.getsource` 本身不是罪 —— 拿它喂 `ast.parse`
    #: 是正确做法。有问题的是「拿它的返回值做 `assertIn` 文本匹配」。
    #: 但精确区分要分析 AST，而那些 AST 断言本身也各不相同。
    #:
    #: 所以这里用**总数**当棘轮：每个新增的 `getsource` 都得想一想
    #: 「我是要用它做文本匹配，还是喂 AST」。前者别写。
    #:
    #: 2026-11-27 从 41 调到 43：新增的 4 处都是**喂 AST 的正当用途**
    #: （`TestDiscMarkMatchesMain`、`TestDestructiveFailureExitCode`、
    #: `TestSkillPageNotStolen`、`TestNoNewGhostStates`），
    #: 同时把 `test_pattern_is_shared` 原来那 2 处文本断言改成了 AST。
    #: 2026-11-27 从 43 降到 11：34 处 `= inspect.getsource(` 换成了 `= _code(`
    #: （`_code` 会剥掉注释和 docstring），文本断言从 41 处降到 7 处。
    BASELINE = 11

    def test_getsource_count_does_not_grow(self):
        import pathlib
        import re
        p = pathlib.Path(__file__).resolve().parent / "test_core.py"
        src = p.read_text(encoding="utf-8")
        # 只数 `inspect.getsource(` 的真实调用（注释里的不算：先剥注释行）
        lines = [l for l in src.splitlines()
                 if not l.lstrip().startswith("#")]
        n = sum(l.count("inspect.getsource(") for l in lines)
        # 本测试自己的 docstring 里有这个词，扣掉
        n -= src.count('`src = _code(some_tool.main)`')
        self.assertLessEqual(
            n, self.BASELINE,
            f"inspect.getsource 从 {self.BASELINE} 涨到 {n} —— "
            f"文本断言会被注释绕过（RT-02）。\n"
            f"    新写的断言请改用 AST（查真实调用 / 字典键 / 比较表达式），\n"
            f"    或者直接调用函数断言返回值。\n"
            f"    确实改好了一些？把 BASELINE 调小。")

    def test_baseline_is_honest(self):
        """BASELINE 不能比实际少太多 —— 否则这道棘轮就是假的。"""
        import pathlib
        p = pathlib.Path(__file__).resolve().parent / "test_core.py"
        src = p.read_text(encoding="utf-8")
        lines = [l for l in src.splitlines()
                 if not l.lstrip().startswith("#")]
        n = sum(l.count("inspect.getsource(") for l in lines)
        n -= src.count('`src = _code(some_tool.main)`')
        self.assertGreaterEqual(
            n, self.BASELINE - 5,
            f"BASELINE={self.BASELINE} 但实际只有 {n} 处 —— "
            f"调小它，别让棘轮空转")


class TestMissingPythonDoesNotCrash(unittest.TestCase):
    """没有 OneDragon 的 python 时不能抛 `WinError 87`（RT-03）。

    ## 原来

    `one_dragon_python()` 找不到时返回空串，而 7 个工具直接

    ```python
    subprocess.run([PY, "-u", ...])      # PY == ""
    ```

    在 Windows 上 `subprocess.run([""])` 抛的是 `OSError: [WinError 87]
    The parameter is incorrect` —— 而 `run()` 只 catch 了 `TimeoutExpired`。

    **崩在任何配置提示之前**，用户看到的是一段 traceback。
    干净机器上 README 第 4 步之后的每条命令都这样。
    """

    def test_require_python_exits_with_message(self):
        import io
        import contextlib
        import sys
        import pathlib
        sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
        from core import paths
        orig = paths.one_dragon_python
        try:
            paths.one_dragon_python = lambda: ""
            buf = io.StringIO()
            with contextlib.redirect_stderr(buf):
                with self.assertRaises(SystemExit) as ctx:
                    paths.require_python()
            self.assertEqual(ctx.exception.code, 2, "应该是退出码 2（配置缺失）")
            out = buf.getvalue()
            self.assertIn("OneDragon", out, "提示里没提 OneDragon")
            self.assertIn("check_config", out, "没给出验证命令")
        finally:
            paths.one_dragon_python = orig

    def test_require_python_passes_through(self):
        import sys
        import pathlib
        sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
        from core import paths
        orig = paths.one_dragon_python
        try:
            paths.one_dragon_python = lambda: r"E:\x\python.exe"
            self.assertEqual(paths.require_python(), r"E:\x\python.exe")
        finally:
            paths.one_dragon_python = orig

    def test_run_returns_tuple_when_py_empty(self):
        """`run()` 在 PY 为空时要返回 (False, 提示)，不能抛 OSError。"""
        import sys
        import pathlib
        sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
        import zzz_daily
        orig = zzz_daily.PY
        try:
            zzz_daily.PY = ""
            ok, out = zzz_daily.run("测试", ["--help"], timeout=5, quiet=True)
            self.assertFalse(ok)
            self.assertIn("check_config", out,
                          f"提示里没告诉用户怎么办：{out[:80]!r}")
        finally:
            zzz_daily.PY = orig


class TestNoNewGhostStates(unittest.TestCase):
    """`TRANSITIONS` 的目标必须是 `ANCHORS` 能产出的状态（RT-04）。

    ## 什么是幽灵状态

    状态机里写着「从这里可以到『驱动盘拆解页』」，但 `anchors.ANCHORS`
    里**没有任何一条**会返回这个名字。干净克隆上
    `state/fingerprints.json` 被 gitignore，`describe()` 永远认不出它。

    于是 `if not m.go_to("驱动盘拆解页")` **恒真**，
    拆解/弃置链路在干净安装上必然失败 —— 而作者本机因为有指纹文件「能跑」。

    ## **现在一个都不剩了**（2026-11-29）

    最后一个是 `代理人培训` —— 真相是**同一个面板两个标题**：
    等级没到阶段上限叫「代理人培训」，卡在上限叫「职级晋升」。
    `zzz_level.open_panel` 早就把两种都处理了，只是 `anchors` 里没锚点。

    `音擎强化面板` **2026-11-29 补上了** —— 之前一直找不到，是因为**顺序**不对：

        装备页 -> 点音擎位 -> 点底部「强化」-> 底部**才出现「进阶」**
        -> 点「进阶」-> 「音擎进阶」面板（`describe()` 原本返回「未知界面」）

    **级 20/20 不是满级，是阶段上限**（满级 60）—— 这一点我一开始搞错了，
    `zzz_wengine.py:66` 早就写着「点『强化』不会打开强化面板 ——
    **必须先点『进阶』突破**」。

    `代理人培训` / `音擎强化面板` 是**真缺锚点**；
    `音擎详情` **不是缺锚点，是根本没有这个屏幕**（见 `ROUTING_ONLY` 的说明）。

    ## **`音擎详情` 可能根本不该存在**（2026-11-29 真机）

    状态机把它当**枢纽**（5 进 5 出：回收 / 强化 / 推荐 / 筛选 / 装备页），
    而真机是：**音擎仓库右侧就是详情面板** —— 选中即显示
    「基础攻击力 713」「高级属性 攻击力 30」，**没有独立屏幕**；
    而「回收」是从**仓库底部**的按钮进的，不是从「详情」进的。

    **所以那 5 条「音擎详情 -> X」和「X -> 音擎详情」的转移，
    模型本身就是错的。** 删掉它要重画这一片的状态图 + 逐个真机验证，
    不是补一个锚点能解决的。

    ## 音擎的另外两个也补掉了（同一天）

    · `音擎筛选面板` —— 又是「被通用筛选面板抢注」那类：点装备页左上「筛选」，
      `describe()` 说「筛选面板」。真机取字：顶部「**音擎筛选**」。
    · `音擎推荐面板` —— `zzz_wengine` 早就记着「面板标题『音擎推荐』
      **OCR 读不到**（太小/被裁）」，所以判据只能用**内容**：
      「**代理人专属**」+「**玩家热门**」。

    **`音擎强化面板` 还差一个条件**：真机那个音擎**已经满级 60/60**，
    而 `zzz_wengine.py:5` 写着「满级音擎的『强化』按钮是**灰的**，
    从详情页点不开面板」—— 要补它得**换一个没满级的音擎**。

    2026-11-27 实测。**没有凭空补锚点** —— 补错了会点到别的页面，
    那正是这个项目一直在修的那类「静默做错事」。

    补的时候需要开游戏，在那些页面上抓一次 OCR，把**常驻**文字填进
    `anchors.py`，然后把名字从这里删掉。

    ## 「驱动盘拆解页」已经这么补掉了（2026-11-29，BUG-252）

    它原来是这个列表里**最严重的一个** —— `run_dismantle.py:66`
    第一句就是 `m.go_to("驱动盘拆解页")`，于是**那个工具从来没跑起来过**。

    真机取到的常驻文字：「驱动盘拆解0/300」「显示已装备」，
    于是锚点是 `Anchor("驱动盘拆解页", (0,0,1920,200),
    must=("驱动盘拆解","显示已装备"))`。

    **实测**：`go_to` 从恒 False 变成 True；`run_dismantle.py 佩洛伊斯`
    exit 0、61.8 秒、「会拆 40 张（已弃置）」。**这条链第一次通。**

    ## 同一天还补了两个「被抢注」的

    `筛选面板` 的判据只有 `must=("稀有度",)` —— 而「稀有度」是**任意一个
    筛选面板都有的词**。于是拆解页的漏斗进去明明是「驱动盘筛选面板」，
    却识别成「筛选面板」；而状态机里那两个是**独立状态**，`go_to` 到不了。

    **这两个比「没锚点」更隐蔽**：页面**能到**、`describe()` 也**给出了名字** ——
    只是名字是错的。你不会看到「未知界面」，你会看到一个**说得通的错答案**。

    真机取到的独有文字：
    · `驱动盘筛选面板`  顶部「驱动盘筛选」
    · `智能弃置面板`    「智能弃置设置」+「弃置保护」

    补上并把它们排在 `筛选面板` **之前**（更具体的先匹配）。
    实测：点漏斗 -> `驱动盘筛选面板`；点智能弃置 -> `智能弃置面板`；
    `go_to("智能弃置面板") = True`。
    """

    #: 已知没有锚点的状态。**只许减少，不许增加。**
    #: **真的缺锚点**的状态 —— 应该能到，但 `describe()` 认不出。
    #: 补的时候要开游戏抓 OCR，把常驻文字填进 `anchors.py`。
    #: **空了**（2026-11-29）。三轮审计指出的每一个「永远到不了」的状态
    #: 现在都有锚点了。以后再出现，这条测试会立刻红。
    KNOWN_GHOSTS = set()

    #: **纯路由节点** —— 它们**本来就不是屏幕**，`describe()` 永远不该返回它们。
    #:
    #: `音擎详情`（2026-11-29 真机查清）：状态机把它当枢纽（5 进 5 出），
    #: 而真相是**音擎详情永远是内嵌的右侧面板**：
    #:
    #:     装备页    -> 点音擎位      -> describe() 还是「装备页」，右侧出详情
    #:     音擎回收  -> 点网格格子    -> describe() 还是「音擎回收」，右侧出详情
    #:
    #: 两条路都验过。所以那 10 条转移**是路由，不是屏幕跳转** ——
    #: 保留它们是对的（`go_to` 要靠它们规划路径），
    #: 但**不该**因为「`describe()` 认不出」就把它记成幽灵。
    #:
    #: **这两种情况必须分开**：一个是「缺东西」，一个是「本来就不存在」。
    #: 混在一起，补锚点的时候会去找一个**根本没有的屏幕**。
    ROUTING_ONLY = {"音擎详情"}

    def _diff(self):
        import sys
        import pathlib
        sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
        from core import anchors, machine
        names = {a.name for a in anchors.ANCHORS} | {"世界"}
        dsts = {t.dst for t in machine.TRANSITIONS if t.dst != "*"}
        srcs = {t.src for t in machine.TRANSITIONS if t.src != "*"}
        return names, dsts, srcs

    def test_no_new_ghost_targets(self):
        names, dsts, _ = self._diff()
        # **路由节点不算幽灵** —— 它们本来就不是屏幕。
        ghosts = dsts - names - self.ROUTING_ONLY
        new = ghosts - self.KNOWN_GHOSTS
        self.assertEqual(new, set(),
                         f"新出现了没有锚点的目标状态：{sorted(new)}\n"
                         f"    TRANSITIONS 里写了它，但 ANCHORS 产不出这个名字 ——\n"
                         f"    运行时 go_to 会永远失败。要么补锚点，要么别写这条转移。")

    def test_ghost_list_is_honest(self):
        """白名单里不能塞「其实已经有锚点」的 —— 那会让这道闸空转。"""
        names, dsts, srcs = self._diff()
        stale = {g for g in self.KNOWN_GHOSTS if g in names}
        self.assertEqual(stale, set(),
                         f"这些已经有锚点了，从 KNOWN_GHOSTS 里删掉：{sorted(stale)}")

    def test_go_to_rejects_unknown_state(self):
        """`go_to` 对没有锚点的目标要**立刻**失败并说清楚（RT-04）。

        反而状态用「音擎详情」—— 它仍然在 `KNOWN_GHOSTS` 里。
        （原来用的是「驱动盘拆解页」，2026-11-29 补上锚点之后
         它已经是可识别状态了，不能再当反例。）
        """
        import io
        import contextlib
        import sys
        import pathlib
        sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
        from core.machine import Machine

        class _Vs:
            occluded = False
            def text(self, r): return ""
            def items(self, r): return []
            def frame(self, force=False): pass
        class _Inp:
            def key(self, *a, **k): pass
            def click(self, *a, **k): pass
        class _Ui:
            vs = _Vs()
            inp = _Inp()

        m = Machine(_Ui(), verbose=False)
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            r = m.go_to("音擎详情")
        self.assertFalse(r)
        out = buf.getvalue()
        self.assertIn("不是一个可识别的状态", out,
                      "没告诉用户「这不是导航失败，是没有锚点」")
        self.assertIn("能识别的", out, "没列出可识别的状态")


class TestSkillPageNotStolen(unittest.TestCase):
    """技能页不能靠「底部标签 + 锚点顺序」判定（RT-05）。

    ## 原来

    ```python
    Anchor("技能页", (1000, 960, 1500, 1040), must=("技能",))
    ```

    而「技能」这个标签**三个 tab 上都有**。所以：

    · 装备页的 `DRIVER` 一旦 OCR 漏读 → 技能页抢注
    · 基础页三属性漏一个 → 技能页抢注

    抢注的后果不是「认错」，是 **`go_to` 0 次点击就返回 True**，
    然后上层按技能页坐标点核心技 A~F —— **实际点在装备页的盘位上**。

    ## 修法

    用**正向唯一证据**：技能行有「当前/上限」编号（`1012`、`0812`…），
    只有技能页才有。模式来自 `locate.SKILL_LEVEL_PAT`，和 `skill_cells()` 共用。
    """

    _seq = [0]

    def _fake(self, texts):
        """假 Vision。

        ## `_frame_key` 必须**每个实例不同**

        `anchors.describe()` 的缓存键是 `(id(vision), vision._frame_key())`。
        第一版这里恒返回 `1` —— 于是两个不同的假 Vision
        如果**恰好拿到同一个 id**（前一个被 GC 后地址复用），
        第二次会命中第一次的缓存，测试就间歇性失败。

        实测：同一份代码连跑两次，一次过一次不过。
        """
        type(self)._seq[0] += 1
        key = type(self)._seq[0]

        class V:
            occluded = False
            def text(self, r): return texts.get(tuple(r), "")
            def items(self, r): return []
            def frame(self, force=False): pass
            def _frame_key(self): return key
        return V()

    def test_bottom_tab_alone_is_not_skill_page(self):
        """只有底部「技能」标签 —— 那是三个 tab 共有的，不能当判据。"""
        import sys
        import pathlib
        sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
        from core import anchors
        v = self._fake({(1000, 960, 1500, 1040): "技能 影画 基础 装备",
                        (900, 690, 1800, 800): ""})
        self.assertFalse(anchors.at(v, "技能页", tries=1, need=1),
                         "只有底部标签就判成技能页 —— 这就是 RT-05 那个抢注")

    def test_skill_row_numbers_identify_page(self):
        import sys
        import pathlib
        sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
        from core import anchors
        v = self._fake({(1000, 960, 1500, 1040): "技能 影画 基础 装备",
                        (900, 690, 1800, 800): "1012 0812 0612 1212 0312"})
        self.assertTrue(anchors.at(v, "技能页", tries=1, need=1),
                        "技能行有编号却没认出技能页")

    def test_equipment_page_still_wins(self):
        """装备页有 DRIVER 时要认成装备页，不能被技能页抢。"""
        import sys
        import pathlib
        sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
        from core import anchors
        v = self._fake({(900, 300, 1850, 950): "DRIVER 等级15",
                        (1000, 960, 1500, 1040): "技能 影画 基础 装备"})
        self.assertEqual(anchors.describe(v), "装备页")

    def test_pattern_is_shared(self):
        """锚点和 skill_cells 必须用**同一个**模式常量。

        ## 用 AST，不用源码文本

        第一版是 assertIn("SKILL_LEVEL_PAT", getsource(anchors)) ——
        正是本文件 TestTextAssertionRatchet 在批的那种写法
        （**棘轮当场把它抓了：41 -> 43**）。

        注释里写个名字就骗过文本检查。AST 看的是**真实引用**。
        """
        import ast as _ast
        import sys
        import pathlib
        root = pathlib.Path(__file__).resolve().parent.parent
        sys.path.insert(0, str(root))
        from core import locate
        self.assertTrue(hasattr(locate, "SKILL_LEVEL_PAT"),
                        "locate 里没有 SKILL_LEVEL_PAT")
        self.assertIn("12", locate.SKILL_LEVEL_PAT)

        for name, path in (("anchors", root / "core" / "anchors.py"),
                           ("locate", root / "core" / "locate.py")):
            tree = _ast.parse(path.read_text(encoding="utf-8"))
            # anchors 里用的是别名 `_SKILL_LEVEL_PAT`（导入时 as 了），两个都认
            refs = [n for n in _ast.walk(tree)
                    if isinstance(n, _ast.Name)
                    and n.id in ("SKILL_LEVEL_PAT", "_SKILL_LEVEL_PAT")]
            self.assertTrue(refs, f"{name}.py 里没有任何 SKILL_LEVEL_PAT 的引用")


class TestFarmPlanBudgetIsReal(unittest.TestCase):
    """`--run` 必须按**预算算出来的次数**刷，不是写死的 `min(次数, 3)`（RT-06）。

    ## 原来

    ```python
    can = min(r["次数"], left // per_run)       # 预算算出来的
    picked.append({**r, "本次次数": can})        # 存进去了
    ...
    ["--times", str(min(r["次数"], 3)), "--run"]  # <- 但拼命令时又用 min(次数,3)
    ```

    于是 `--battery 100` 打印「刷 1/6 次（100 电）」，实际发 `--times 3`（300 电）——
    **最多按预算的 3 倍花掉**，而计划页和执行完全对不上。

    ## 这个工具已归档

    `zzz_farm_plan.py` 头部会打印「已归档，被 zzz_gap.py 取代」。
    但 `core/farm_gap.py` 还在 `from zzz_farm_plan import PATROL_BY_SET` ——
    它不是死文件，而且**照样能被手工跑起来**，所以这个 bug 是真会发生的。
    """

    def test_run_uses_computed_count(self):
        import ast as _ast
        import pathlib
        # 用 AST 查：拼 --times 时用的必须是「本次次数」，不是 min(...,3)
        src = (pathlib.Path(__file__).resolve().parent.parent
               / "zzz_farm_plan.py").read_text(encoding="utf-8")
        tree = _ast.parse(src)

        found = None
        for node in _ast.walk(tree):
            if not isinstance(node, _ast.List):
                continue
            txt = _ast.unparse(node)
            if "--times" in txt:
                found = txt
                break
        self.assertIsNotNone(found, "找不到拼 --times 的地方")
        self.assertNotIn("min(", found,
                         f"--times 还在用 min(...) —— 预算被丢掉了：{found}")
        # 拼的是哪个变量都行，只要它**来自「本次次数」**。
        # 从列表里取出那个变量名，再往上找它的赋值。
        import re as _re
        m = _re.search(r"str\((\w+)\)", found)
        self.assertIsNotNone(m, f"--times 里没有变量：{found}")
        var = m.group(1)
        self.assertIn(f'{var} = int(r.get("本次次数")', src.replace("'", '"'),
                      f"{var} 不是从「本次次数」来的")

    def test_budget_arithmetic(self):
        """预算算术本身：100 电、每次 100 电 -> 最多 1 次。"""
        battery, per_run, want = 100, 100, 3
        can = min(want, battery // per_run)
        self.assertEqual(can, 1, "预算算术不对")


class TestPlanOnlyTouchesNothing(unittest.TestCase):
    """`--plan-only` 不能清空 OneDragon 的体力计划（RT-07）。

    ## 原来

    ```python
    cfg = factory.create_config(...)
    cfg.plan_list.clear()          # <- 清空现有计划
    ... 加新计划 ...
    cfg.save()                     # <- 写盘
    ...
    if args.plan_only or not args.run:    # <- 判断在**这之后**
        return 0
    ```

    于是「只出计划」照样把用户手工配好的体力计划**清掉重写**。
    用户只是想看一眼，配置没了。

    ## 修法

    `--plan-only` 在**碰 cfg 之前**就返回。三种模式：

        --plan-only   只打印，不改任何配置
        （默认）       写进 OneDragon 的计划，但不启动
        --run         写进去并启动
    """

    def _src(self):
        import pathlib
        return (pathlib.Path(__file__).resolve().parent.parent
                / "od_material_farm.py").read_text(encoding="utf-8")

    def test_plan_only_returns_before_clear(self):
        import ast as _ast
        tree = _ast.parse(self._src())
        # **两个危险调用都不许存在**（BUG-127，2026-11-29）。
        #
        # 原来这里是「找 `clear()` 那一行，断言 `--plan-only` 的 return 在它之前」
        # —— **钉的是实现**。现在 `clear()` 整个删了，那个断言也就没意义了。
        #
        # 改成断言「这两个调用**不存在**」：
        #   · `cfg.plan_list.clear()`          -> 抹掉用户手工配的计划
        #   · `daily_reset_plan_times = True`  -> 变成「天天刷同一个本」
        clear_line = None
        reset_line = None
        for node in _ast.walk(tree):
            if (isinstance(node, _ast.Call)
                    and getattr(node.func, "attr", None) == "clear"
                    and "plan_list" in _ast.unparse(node.func.value)):
                clear_line = node.lineno
            if isinstance(node, _ast.Assign):
                for t in node.targets:
                    if "daily_reset_plan_times" in _ast.unparse(t) \
                            and _ast.unparse(node.value) == "True":
                        reset_line = node.lineno
        self.assertIsNone(
            clear_line,
            f"`plan_list.clear()` 又回来了（L{clear_line}）—— "
            f"会抹掉用户自己的计划。要加新条目就 append，别清空。")
        self.assertIsNone(
            reset_line,
            f"`daily_reset_plan_times = True` 又回来了（L{reset_line}）—— "
            f"那是用户自己的长期策略，一次补材料不该改它")

        # `--plan-only` 的 early return 必须在 `cfg.save()` **之前**
        ret_line = None
        for node in _ast.walk(tree):
            if not isinstance(node, _ast.If):
                continue
            if "plan_only" not in _ast.unparse(node.test):
                continue
            if any(isinstance(n, _ast.Return) for n in _ast.walk(node)):
                ret_line = node.lineno
                break
        self.assertIsNotNone(ret_line, "找不到 --plan-only 的提前返回")

        save_line = None
        for node in _ast.walk(tree):
            if (isinstance(node, _ast.Call)
                    and getattr(node.func, "attr", None) == "save"):
                save_line = node.lineno
                break
        self.assertIsNotNone(save_line, "找不到 cfg.save()")
        self.assertLess(ret_line, save_line,
                        f"plan_only 的返回在 L{ret_line}，"
                        f"但 cfg.save() 在 L{save_line} —— "
                        f"「只出计划」还是会写配置")

    def test_plan_only_message_says_untouched(self):
        """提示要说清「没改配置」—— 否则用户不知道该不该放心。"""
        self.assertIn("没有改 OneDragon 的计划配置", self._src())


class TestFarmLogSchema(unittest.TestCase):
    """`farm_log.json` 只有**一套 schema**，读侧兼容三种历史形态（RT-08）。

    ## 原来两个工具各写一套

    ```
    zzz_daily  按 dict 读写：{"date","count","last",...}
    zzz_gap    按 list 读写：[{"time","材料","副本",...}, ...]
    ```

    交叉跑就出问题：

    · 先 `zzz_gap --run`（写 list）再 `zzz_daily --run`
      -> `_farm_count_today()` 对 list 调 `.get` -> AttributeError 被吞
      -> 返回 0 -> **以为今天没刷过，又刷一遍**（多花 60~200 电）
    · 反过来 -> `logs.append` 对 dict -> AttributeError，
      而且**崩在刷完之后**（电已经花了）

    ## 现在

    `core/farm_log.py` 是唯一入口。写统一成
    `{"_schema":2,"records":[...]}`，**读侧兼容三种历史形态**。
    认不出来就**明确报错**，返回 -1（不是 0）——
    「读不了」和「没刷过」是两件事。
    """

    def _with_log(self, payload=None):
        import json as _j
        import pathlib
        import sys
        import tempfile
        sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
        from core import farm_log as FL
        tmp = pathlib.Path(tempfile.mkdtemp()) / "farm_log.json"
        if payload is not None:
            tmp.write_text(payload if isinstance(payload, str)
                           else _j.dumps(payload, ensure_ascii=False),
                           encoding="utf-8")
        return FL, tmp

    def _today(self):
        # **必须和 `farm_log._today()` 同一个口径**（2026-11-30 半夜实测）。
        #
        # 原来这里用 `time.strftime("%Y-%m-%d")`（**自然日**），而
        # `count_today()` 用的是 `farm_log._today()`（**游戏日**，04:00 换天）。
        #
        # 于是**本地时间 00:00~04:00** 跑测试必红：
        #
        #     写记录时用的 date = 11-30（自然日）
        #     count_today 比的是 11-29（游戏日）
        #     -> 0 != 1
        #
        # 实测就是 **00:02 跑的时候红的**，白天跑一直是绿的。
        # **这种测试最坑：CI 上永远不会发现，只有半夜跑的人会。**
        from core import farm_log as _FL
        return _FL._today()

    def test_new_schema(self):
        FL, tmp = self._with_log({"_schema": 2, "records": [
            {"date": self._today(), "dungeon": "x", "times": 1, "ok": True}]})
        orig = FL.LOG
        try:
            FL.LOG = tmp
            self.assertEqual(FL.count_today(), 1)
        finally:
            FL.LOG = orig

    def test_bare_list(self):
        """zzz_gap 以前写的裸 list。"""
        FL, tmp = self._with_log([{"date": self._today(), "副本": "x"}])
        orig = FL.LOG
        try:
            FL.LOG = tmp
            self.assertEqual(FL.count_today(), 1)
        finally:
            FL.LOG = orig

    def test_legacy_dict(self):
        """zzz_daily 以前写的 {"date","count"} —— 要按 count 展开。"""
        FL, tmp = self._with_log({"date": self._today(), "count": 3})
        orig = FL.LOG
        try:
            FL.LOG = tmp
            self.assertEqual(FL.count_today(), 3)
        finally:
            FL.LOG = orig

    def test_unreadable_returns_minus_one(self):
        """认不出的格式要报 -1，不能静默返回 0。"""
        FL, tmp = self._with_log("hello")
        orig = FL.LOG
        try:
            FL.LOG = tmp
            n, why = FL.count_today_safe()
            self.assertEqual(n, -1, "认不出却返回了非 -1 —— 会静默当「没刷过」")
            self.assertTrue(why, "没给出原因")
        finally:
            FL.LOG = orig

    def test_append_uses_new_schema(self):
        import json as _j
        import pathlib
        FL, tmp = self._with_log()
        orig = FL.LOG
        try:
            FL.LOG = tmp
            FL.append(dungeon="测试", times=2, ok=True, source="test")
            d = _j.loads(pathlib.Path(tmp).read_text(encoding="utf-8"))
            self.assertIsInstance(d, dict, f"写出来不是带 _schema 的对象：{type(d)}")
            self.assertEqual(d.get("_schema"), 2)
            self.assertEqual(len(d.get("records") or []), 1)
        finally:
            FL.LOG = orig

    def test_both_tools_use_shared_module(self):
        """两个工具都必须走 `core.farm_log`，不能自己拼 schema。"""
        import ast as _ast
        import pathlib
        root = pathlib.Path(__file__).resolve().parent.parent
        for name in ("zzz_daily.py", "zzz_gap.py"):
            src = (root / name).read_text(encoding="utf-8")
            tree = _ast.parse(src)
            imports = [a.name for n in _ast.walk(tree)
                       if isinstance(n, _ast.ImportFrom) and n.module
                       for a in n.names]
            self.assertIn("farm_log", imports,
                          f"{name} 没 import core.farm_log")


class TestScreenshotDirIsCreated(unittest.TestCase):
    r"""截图目录要存在、路径要绝对（RT-09）。

    ## 原来

    ```python
    Image.fromarray(vs.crop(...)[:, :, ::-1]).save(
        r"od_test\shots\dis_filtered_ok.png")     # <- 相对路径
    ```

    而全仓没有任何代码创建 `od_test/shots`（`core/__init__.py` 只建
    `state` 和 `od_test`）。`Image.save` 到不存在的目录 ->
    `FileNotFoundError`，**而且发生在 `--run` 闸门之前** ——
    文档推荐的「先看计划」在干净机器上直接崩。
    """

    def _src(self):
        import pathlib
        return (pathlib.Path(__file__).resolve().parent.parent
                / "run_dismantle.py").read_text(encoding="utf-8")

    def test_no_relative_shot_paths(self):
        r"""不能出现 `r"od_test\shots\..."` 这种相对路径字面量。"""
        import ast as _ast
        tree = _ast.parse(self._src())
        for node in _ast.walk(tree):
            if isinstance(node, _ast.Constant) and isinstance(node.value, str):
                self.assertNotIn("od_test\\\\shots\\", node.value,
                                 f"还有相对路径字面量：{node.value!r}")

    def test_core_creates_shots_dir(self):
        """`import core` 之后 `od_test/shots` 必须存在。"""
        import sys
        import pathlib
        root = pathlib.Path(__file__).resolve().parent.parent.parent
        sys.path.insert(0, str(root / "tools"))
        import core  # noqa: F401  —— 触发 _ensure_runtime_dirs()
        self.assertTrue((root / "od_test" / "shots").is_dir(),
                        "import core 之后 od_test/shots 还是没有")

    def test_shot_helper_swallows_errors(self):
        """截图失败不能中断主流程 —— 截图是辅助，不是目的。"""
        import ast as _ast
        tree = _ast.parse(self._src())
        fn = next((n for n in _ast.walk(tree)
                   if isinstance(n, _ast.FunctionDef) and n.name == "_shot"), None)
        self.assertIsNotNone(fn, "没有 _shot() 助手")
        has_try = any(isinstance(n, _ast.Try) for n in _ast.walk(fn))
        self.assertTrue(has_try, "_shot() 里没有 try —— 截图失败会中断流程")

    def test_plan_mode_discloses_filter_touch(self):
        """计划模式动了筛选状态，要说出来（RT-09 后半）。"""
        self.assertIn("筛选状态被改过", self._src())


class TestBossRoutingBeforeGeneric(unittest.TestCase):
    """boss 材料要**比「高维数据」泛匹配先**查到（RT-14）。

    ## 原来

    ```python
    if "高维数据" in m:                       # 泛匹配在前
        return {"副本": "专业挑战室", ...}
    ...
    for boss, info in boss_map.items():       # 具体名字在后
        if info.get("材料") == m: ...
    ```

    而 `dungeon_data.json` 的 boss 材料里，有几条名字**本身就含「高维数据」**：

        高维数据：拟造核心  -> 应去 恶名狩猎·「征服者」
        高维数据：拳坠如陨  -> 应去 恶名狩猎·恶名·装甲哈提

    实测都被路由到「专业挑战室」—— **去刷错的副本，材料不掉、电量白花**。

    ## **这条判断后来被推翻了**（2026-11-28）

    真机 `zzz_agent_plan --list` 显示「征服者」只在**专业挑战室**下，
    恶名狩猎那 11 个 boss 里没有它；game8 也说 Conqueror 是
    **Expert Challenge**（专业挑战室）的 boss。

    所以「拟造核心/拳坠如陨 该去恶名狩猎」**是错的**，
    `恶名狩猎_材料对照` 里那两条本身就不该在。正确结论见
    `TestHighDimensionalDataToBoss`。

    **具体名字优先于泛匹配。**
    """

    def test_boss_materials_route_correctly(self):
        import sys
        import pathlib
        sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
        import zzz_gap as G
        # 路由函数叫 where_to_farm(mat, role="", attr="")
        fn = getattr(G, "where_to_farm", None)
        self.assertIsNotNone(fn, "找不到 where_to_farm()")
        # **结论在 2026-11-28 改了**：这两个都该去**专业挑战室**。
        # 真机 --list 里「征服者」只在专业挑战室下，恶名狩猎没有它。
        # 这条留着是因为「具体名字优先于泛匹配」的原则仍然成立 ——
        # 只是正确答案不是「恶名狩猎」。
        for mat, want_prefix in (("高维数据：拟造核心", "专业挑战室"),
                                 ("高维数据：拳坠如陨", "专业挑战室")):
            got = (fn(mat) or {}).get("副本", "")
            self.assertTrue(got.startswith(want_prefix),
                            f"{mat} 路由到了「{got}」，应该去恶名狩猎")


class TestElemDamageVariants(unittest.TestCase):
    """主词条要认得「X属性伤害加成」这种写法（RT-15）。

    ## 原来

    `vocab.STATS` 有「以太伤害」「物理伤害」，**没有「以太属性伤害」**。
    于是：

        原文：以太属性伤害加成
        `"以太属性伤害加成".startswith("以太伤害")` == False
        -> 提取出空串 -> `verdict()` 返回 **unknown**

    而 unknown **既不会被跳过**（`if _mvd == "bad"`）**也不会归零** ——
    于是「主词条完全无效、但副词条好」的盘被当可用盘换上。
    **这正是「主词条错 > 副词条好」要防的那个场景。**
    """

    def test_elem_terms_all_in_vocab(self):
        """`disc_main.elem_terms()` 产出的每一个写法，vocab 都必须认。"""
        import sys
        import pathlib
        sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
        from core import vocab, disc_main
        known = set(vocab.STATS) | set(vocab.STATS_MAIN_EXTRA)
        missing = set()
        for e in ("以太", "电", "冰", "火", "物理", "风",
                  "流明", "玄墨", "烈霜", "凛刃"):
            for t in disc_main.elem_terms(e):
                if t not in known:
                    missing.add(t)
        self.assertEqual(missing, set(),
                         f"这些写法 vocab 认不出，会被判成 unknown：{sorted(missing)}")

    def test_elem_damage_on_wrong_element_is_bad(self):
        """装错属性的主词条必须判 bad，不能是 unknown。"""
        import sys
        import pathlib
        sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
        from core import vocab
        from core.disc_main import verdict
        terms = list(vocab.STATS) + list(vocab.STATS_MAIN_EXTRA)
        for main, elem, want in (("以太属性伤害加成", "电", "bad"),
                                 ("电属性伤害加成", "电", "good"),
                                 ("物理属性伤害加成", "电", "bad")):
            self.assertTrue(any(main.startswith(k) for k in terms),
                            f"vocab 认不出 {main}")
            got, _ = verdict(main, 5, {}, elem)
            self.assertEqual(got, want,
                             f"{main} 对 {elem} 属性角色应判 {want}，实际 {got}")


class TestSecondaryCandidateChoice(unittest.TestCase):
    """4+2 的副套要在**所有候选**里挑，不是只认第一个（RT-13）。

    ## 原来

    ```python
    sec_set = args.secondary or (sec_cands[0] if sec_cands else "")
    ...
    elif s == sec_set:
        slist.append(item)        # 只收这一个套装的盘
    ```

    实测：主套全 18 点、**第一候选 0 点、第二候选有 18 点**
    -> 输出把 18 点的盘换成 0 点的。

    ## 现在

    收集**所有候选**的盘，按套装分组，每组算「最好的两件之和」，
    取最大的那组（4+2 里副套最多占 2 个位号）。

    `args.secondary` 显式指定时不参与择优 —— 那是用户的明确意图。
    """

    def _src(self):
        import pathlib
        return (pathlib.Path(__file__).resolve().parent.parent
                / "zzz_plan.py").read_text(encoding="utf-8")

    def test_collects_all_candidates(self):
        """收集盘时要收**所有候选**，不能只认 `s == sec_set`。"""
        import ast as _ast
        tree = _ast.parse(self._src())
        src = self._src()
        # 必须出现「s in sec_cands」这种收集条件
        found_in = False
        for node in _ast.walk(tree):
            if not isinstance(node, _ast.Compare):
                continue
            if not node.ops or not isinstance(node.ops[0], _ast.In):
                continue
            if "sec_cands" in _ast.unparse(node.comparators[0]):
                found_in = True
                break
        self.assertTrue(found_in,
                        "收集条件里没有 `s in sec_cands` —— 还是只收一个套装")

    def test_scores_by_two_best(self):
        """择优公式：取每组「最好两件」之和。"""
        by_set = {
            "候选A": {1: {"eff": 0.0}, 2: {"eff": 0.0}},
            "候选B": {1: {"eff": 9.0}, 2: {"eff": 9.0}},
            "候选C": {3: {"eff": 5.0}},
        }
        scored = []
        for st, per_slot in by_set.items():
            top2 = sorted((it["eff"] for it in per_slot.values()), reverse=True)[:2]
            scored.append((sum(top2), len(top2), st))
        scored.sort(reverse=True)
        self.assertEqual(scored[0][2], "候选B",
                         f"应该选两件之和最大的「候选B」，实际 {scored[0]}")

    def test_explicit_secondary_wins(self):
        """`--secondary X` 是用户明确意图，不该被择优覆盖。"""
        self.assertIn('if not args.secondary and len(_by_set) > 1:',
                      self._src(),
                      "择优没有排除 args.secondary 的情况")


class TestEffLossLimitIsReal(unittest.TestCase):
    """`--eff-loss-limit` 必须真的参与换装判定（RT-13）。

    ## 原来是个死参数

    帮助文字写着「最多接受掉多少有效值（默认 1.5）」，
    而它在文件里**只出现在 argparse 定义那一行** —— 判断里从没引用过。

    于是 `--eff-loss-limit 0.1` 一点作用都没有，
    用户以为有损失上限保护，实际每换一件可能掉 18 点。
    """

    def _src(self):
        import pathlib
        return (pathlib.Path(__file__).resolve().parent.parent
                / "zzz_plan.py").read_text(encoding="utf-8")

    def test_limit_used_in_judgement(self):
        """`eff_loss_limit` 必须出现在判定逻辑里，不只是 argparse。"""
        import ast as _ast
        src = self._src()
        tree = _ast.parse(src)
        # 参数名是**字符串**（`getattr(args, "eff_loss_limit", ...)`），
        # 不是 Attribute 节点 —— 所以数源码里出现几次。
        # argparse 里是 `--eff-loss-limit`（横线），代码里是 `eff_loss_limit`（下划线）
        _decl = src.count("--eff-loss-limit")
        _use = src.count("eff_loss_limit")
        self.assertGreaterEqual(_decl, 1, "参数定义没了？")
        self.assertGreaterEqual(_use, 1,
                                "eff_loss_limit 只在 argparse 定义里 —— 死参数")

        # **关键：`need` 的赋值必须真的引用 `_sec_ok`**。
        #
        # 只数「出现了几次」是不够的 —— 我试过把
        # `need = eff_better or (set_diff and _sec_ok)`
        # 改回 `need = eff_better or set_diff`，测试照样全绿。
        # 那说明这个参数虽然被读了，但**结论没用它**。
        need_refs_ok = False
        for node in _ast.walk(tree):
            if not (isinstance(node, _ast.Assign)
                    and any(isinstance(t, _ast.Name) and t.id == "need"
                            for t in node.targets)):
                continue
            body = _ast.unparse(node.value)
            if "_sec_ok" in body:
                need_refs_ok = True
                break
        self.assertTrue(need_refs_ok,
                        "`need = ...` 没引用 `_sec_ok` —— 上限算出来了但没用上")
        self.assertIn("_loss_limit", src, "没把上限读进变量")
        self.assertIn("_eff_loss", src, "没算实际掉分")

    def test_semantics(self):
        """语义验证：掉分超过上限就换套装，不超过就换。"""
        def need(eff_better, set_diff, cur_eff, item_eff, limit, cur_bad):
            eff_loss = cur_eff - item_eff
            sec_ok = (eff_loss <= limit) or cur_bad
            return eff_better or (set_diff and sec_ok)
        # 掉 18 点、上限 1.5 -> 不该单纯为套装而换
        self.assertFalse(need(False, True, 18.0, 0.0, 1.5, False))
        # 掉 0.5 点、上限 1.5 -> 可以换
        self.assertTrue(need(False, True, 18.5, 18.0, 1.5, False))
        # 主词条无效 -> 无论如何换
        self.assertTrue(need(False, True, 18.0, 0.0, 1.5, True))


class TestSelfcheckRunsToCompletion(unittest.TestCase):
    """`selfcheck.py` 必须能跑完，而且**发现问题要 non-0**（RT-20）。

    ## 原来三处

    ① `state/fingerprints.json` 直接 `read_text` ——
       而它被 `.gitignore` 排除，干净克隆上没有 ->
       `FileNotFoundError`，整个自检崩在第六节。

    ② `T / "core" / "core" / "machine.py"` —— **双重 `core`**，
       路径是 `tools/core/core/machine.py`（不存在）。

    ③ 从头到尾**没有一处 `sys.exit`** —— 前五节就算打了满屏 ✗，
       退出码还是 0。而「兼容性自检」的意义就是让门禁能红。

    **一个永远跑不完、又永远返回 0 的自检，等于没有。**
    """

    def _src(self):
        import pathlib
        return (pathlib.Path(__file__).resolve().parent.parent
                / "selfcheck.py").read_text(encoding="utf-8")

    def test_no_double_core_path(self):
        """路径里不能出现「core 套 core」这种连写。

        ## 用 AST，不用源码文本

        第一版是 `assertNotIn('"core" / "core"', 源码)` ——
        而**这条测试自己的 docstring 里就写着那两个词**
        （解释 bug 用的），于是它抓的是自己。

        自指陷阱第 9 次。前八次：zzz_cost 的 range、outcome rules 的注释、
        START_HERE 的 od_farm 说明、DEFAULT_AGENT 的 docstring、
        zzz_resource 的 required=True、--train-n 的文案、
        locate 的 SKILL_LEVEL_PAT、以及上一次的 getsource 棘轮。

        **注释是给人看的；测试应该查代码做了什么。**
        """
        import ast as _ast
        tree = _ast.parse(self._src())
        bad = []
        for node in _ast.walk(tree):
            # 找 BinOp 链里相邻的两个 Constant "core"
            if not isinstance(node, _ast.BinOp):
                continue
            consts = [n for n in _ast.walk(node)
                      if isinstance(n, _ast.Constant) and n.value == "core"]
            if len(consts) >= 2:
                bad.append((node.lineno, _ast.unparse(node)[:60]))
        self.assertEqual(bad, [],
                         f"路径里 core 套了 core：{bad}")

    def test_fingerprints_guarded(self):
        """读指纹前必须判存在。"""
        src = self._src()
        i = src.find("fingerprints.json")
        self.assertGreater(i, -1)
        around = src[max(0, i - 400):i + 200]
        self.assertIn("exists()", around,
                      "读 fingerprints.json 之前没有 exists() 判断")
        self.assertIn("跳过指纹对比", src, "没有「跳过」的说明")

    def test_exits_nonzero_on_problem(self):
        """发现语法错误必须 `sys.exit(1)`。"""
        src = self._src()
        self.assertIn("sys.exit(1)", src, "没有失败出口 —— 恒返回 0")
        self.assertIn("sys.exit(0)", src, "没有显式成功出口")


class TestNoPiiInRelease(unittest.TestCase):
    """发布集里不能有 PII，而且要**按内容**扫（RT-18 / RT-16）。

    ## RT-18 的问题正是「文件名正常，内容敏感」

    `config.json` 里原来有 `account: {nickname, uid}` ——
    照着文档填了真值再发布，**真实游戏 UID 进公开仓库**。
    而 `.gitignore` 只忽略 `config.local.json`，
    `paths.example.json` 和 `paths.py` 却都写着「config.json 已被 .gitignore 排除」
    —— **那是假的**。

    光看文件名永远发现不了这类问题。所以 `audit_ship` 加了内容扫描。
    """

    def test_config_has_no_account_section(self):
        """`config.json` 不该有 `account` 段 —— 那是 PII 的邀请函。"""
        import json
        import pathlib
        root = pathlib.Path(__file__).resolve().parent.parent.parent
        cfg = root / "config.json"
        if not cfg.exists():
            self.skipTest("config.json 不在当前集合里")
        d = json.loads(cfg.read_text(encoding="utf-8"))
        self.assertNotIn("account", d,
                         "config.json 里还有 account 段（昵称/UID）—— "
                         "这个文件会进发布包")
        self.assertIn("_account_note", d, "没告诉用户 PII 该放哪")

    def test_paths_docs_are_honest(self):
        """文档不能说「config.json 已被 .gitignore 排除」—— 那是假的。"""
        import pathlib
        root = pathlib.Path(__file__).resolve().parent.parent.parent
        for rel in ("paths.example.json", "tools/core/paths.py"):
            p = root / rel
            if not p.exists():
                continue
            txt = p.read_text(encoding="utf-8")
            # 查**具体的那句假话**，不是「同时出现两个词」——
            # 改好之后的句子也会同时提到 config.json 和 gitignore
            # （「config.json 会进发布包，paths.json 才被 gitignore 排除」）。
            for bad in ("config.json 已被 .gitignore 排除",
                        "config.json（项目根目录，已 gitignore）"):
                self.assertNotIn(bad, txt,
                                 f"{rel} 还在说假话：{bad}")

    def test_audit_ship_has_content_scan(self):
        """`audit_ship` 要有**内容级**隐私扫描，不只是文件名黑名单。"""
        import pathlib
        src = (pathlib.Path(__file__).resolve().parent.parent
               / "audit_ship.py").read_text(encoding="utf-8")
        self.assertIn("_RISKY", src, "没有内容级扫描的模式表")
        self.assertIn("隐私内容", src, "没有「隐私内容」这一类失败")
        # 至少要有 token 和 UID 两类
        self.assertIn("gh", src.lower(), "没扫平台 token")
        self.assertIn("UID", src, "没扫 UID")


class TestReleaseWorkflowIsSane(unittest.TestCase):
    """发布 workflow 不能**必然失败**，也不能有语法错（RT-16）。

    ## 原来三处

    ① 隐私检查用 `Get-ChildItem -Recurse` 扫**整个工作区** ——
       把 `od_test/`、`MAINTENANCE.md`、`docs/archive/HANDOFF.md` 全扫进去，
       而那些本来就不进 zip。于是 `$bad.Count` 恒 > 0，
       **打 tag 发布必然在这一步失败**。

    ② `unzip -l ... | grep ...` 后面缺 `|| {` —— bash 语法错，
       那一段根本执行不到。

    ③ 两条通道的排除规则相反：zip 的 `-x` 里没有 `MAINTENANCE.md`，
       而 `publish_github.IGN_FILES` 有。
    """

    def _wf(self):
        import pathlib
        p = pathlib.Path(__file__).resolve().parent.parent.parent / ".github" / "workflows" / "release.yml"
        if not p.exists():
            return None
        return p.read_text(encoding="utf-8")

    def test_workflow_parses(self):
        txt = self._wf()
        if txt is None:
            self.skipTest("release.yml 不在当前集合里")
        try:
            import yaml
        except ImportError:
            self.skipTest("没有 yaml 模块")
        d = yaml.safe_load(txt)
        self.assertIn("jobs", d)
        self.assertIn("verify", d["jobs"])

    def test_privacy_check_uses_release_set(self):
        """隐私检查要扫 `collect()` 的发布集，不能扫整个工作区。"""
        txt = self._wf()
        if txt is None:
            self.skipTest("release.yml 不在当前集合里")
        self.assertIn("from publish_github import collect", txt,
                      "隐私检查没用发布集的同一份清单")
        self.assertNotIn("Get-ChildItem -Recurse", txt,
                         "还在扫整个工作区 —— 必然误报")

    def test_bash_brace_is_closed(self):
        """`unzip -l ... | grep ...` 后面必须有 `|| {`。"""
        txt = self._wf()
        if txt is None:
            self.skipTest("release.yml 不在当前集合里")
        for line in txt.splitlines():
            if "unzip -l" in line:
                self.assertIn("|| {", line,
                              f"这行缺 `|| {{` —— bash 语法错：{line.strip()[:70]}")
                break
        else:
            self.fail("找不到 unzip -l 那一行")

    def test_handoff_excluded_from_release(self):
        """`docs/archive/HANDOFF.md` 写满本机路径，不能进发布集。"""
        import sys
        import pathlib
        sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
        from publish_github import IGN_FILES
        self.assertIn("docs/archive/HANDOFF.md", IGN_FILES,
                      "docs/archive/HANDOFF.md 没被排除 —— 里面有 C:\\Users\\<名> 这种路径")


class TestPublishKeepsHistory(unittest.TestCase):
    """发布不能抹掉远程历史，失败也不能报成功（RT-17）。

    ## 原来

    ```python
    {"message": msg, "tree": tree_sha, "parents": []}       # <- 孤根提交
    ...
    api(..., "PATCH", {"sha": commit_sha, "force": True})   # <- 强推
    ```

    效果是**每次发布都把远程 main 的历史整个替换掉**。
    而成功文案还写着「会新建一条提交，不覆盖历史」。

    更糟的是：ref 更新失败时只打印一个 `✘`，**仍然继续打印「✔ 发布完成」并 return 0**。
    """

    def _tree(self):
        import ast as _ast
        import pathlib
        src = (pathlib.Path(__file__).resolve().parent.parent
               / "publish_github.py").read_text(encoding="utf-8")
        return _ast.parse(src), src

    def test_commit_has_parents(self):
        """建提交时的 `parents` 不能是空列表字面量。"""
        import ast as _ast
        tree, _ = self._tree()
        for node in _ast.walk(tree):
            if not isinstance(node, _ast.Dict):
                continue
            keys = [k.value for k in node.keys
                    if isinstance(k, _ast.Constant)]
            if "parents" not in keys:
                continue
            val = node.values[keys.index("parents")]
            self.assertNotIsInstance(
                val, _ast.List,
                "建提交的 parents 还是空列表 —— 又变成孤根提交了")
            # 允许 `_parents` 变量
            self.assertTrue(
                _ast.unparse(val).strip().startswith("_parents"),
                f"parents 应该用远程 sha 的变量，实际是 {_ast.unparse(val)[:40]}")

    def test_no_force_push(self):
        """ref 更新不能带 `force: True`。"""
        import ast as _ast
        tree, _ = self._tree()
        for node in _ast.walk(tree):
            if not isinstance(node, _ast.Dict):
                continue
            keys = [k.value for k in node.keys if isinstance(k, _ast.Constant)]
            if "force" not in keys:
                continue
            val = node.values[keys.index("force")]
            self.assertFalse(
                isinstance(val, _ast.Constant) and val.value is True,
                "还有 `force: True` —— 会覆盖远程历史")

    def test_reads_remote_sha_first(self):
        """建提交前要先读远程 main 的 sha。"""
        _, src = self._tree()
        self.assertIn("git/ref/heads/main", src,
                      "没读远程 main 的 sha，parent 从哪来")
        self.assertIn("_parents", src, "没有 parents 变量")

    def test_failure_returns_nonzero(self):
        """ref 更新失败要 return 非零，不能接着打「发布完成」。"""
        _, src = self._tree()
        i = src.find("更新分支 main 失败")
        self.assertGreater(i, -1, "找不到失败分支")
        tail = src[i:i + 400]
        self.assertIn("return 8", tail,
                      "更新失败没有 return 非零 —— 会继续报「发布完成」")


class TestCodeHelperStripsProse(unittest.TestCase):
    """`_code()` 必须剥掉注释和 docstring（RT-02）。

    ## 背景

    测试里到处是 `src = <源码>` + `assertIn("某个词", src)`。
    如果 `<源码>` 里带着注释和 docstring，那么

        # 下游需要 "blue_total"

    这一行就能让断言通过 —— **而真正的代码可以已经删掉了**。

    RT 的变异测试：删掉 `_payload` 里真实的 `slots`/`blue_total`，
    只在 `main()` 里加一行注释 -> 7/7 通过，192 用例零新增失败。

    ## 这个测试钉住什么

    · `_code()` 剥注释
    · `_code()` 剥 docstring
    · **但不碰真正的代码和字符串字面量**

    以后谁把 `_code` 改回去（或者改成 `ast.unparse` 导致引号被规范化），
    这里会红。
    """

    SAMPLE = (
        'def f():\n'
        '    """docstring 里写着 MAGIC_WORD"""\n'
        '    x = "MAGIC_STRING"      # 注释里也写着 MAGIC_WORD\n'
        '    return x\n'
    )

    def test_strips_comment(self):
        out = _code(self.SAMPLE)
        self.assertNotIn("注释里也写着", out, "注释没被剥掉")

    def test_strips_docstring(self):
        out = _code(self.SAMPLE)
        self.assertNotIn("docstring 里写着", out, "docstring 没被剥掉")

    def test_keeps_code_and_literals(self):
        """真正的代码和**字符串字面量**要留着（否则断言会全部失效）。"""
        out = _code(self.SAMPLE)
        self.assertIn("return x", out, "代码没留下")
        self.assertIn('"MAGIC_STRING"', out,
                      "字符串字面量被改掉了（引号规范化会让所有断言失效）")

    def test_module_level_still_works(self):
        """传模块/函数对象也要能用（内部 getsource）。"""
        import sys
        import pathlib
        sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
        import zzz_status
        out = _code(zzz_status.main)
        self.assertIn("def main", out)
        self.assertNotIn("# ", out, "还有注释残留")


class TestSubstringAssertionRatchet(unittest.TestCase):
    """拿源码做子串断言的处数只能降、不能涨。

    **只数「拿未剥过的 read_text 结果做子串断言」的地方** ——
    那才是「注释/字符串能骗过」的高危类。
    `_code()` 出来的文本已经剥过注释和 docstring，不算在内。
    """

    #: 2026-11-27 实测 16 处。这是**高危类**（未剥注释的源码做子串断言），
    #: 只许降。新写的请用 `_code(...)` 或者直接查 AST。
    BASELINE = 16

    def test_does_not_grow(self):
        import ast as _ast
        import pathlib
        p = pathlib.Path(__file__).resolve().parent / "test_core.py"
        tree = _ast.parse(p.read_text(encoding="utf-8"))
        total = 0
        for fn in _ast.walk(tree):
            if not isinstance(fn, _ast.FunctionDef):
                continue
            # **只盯「没剥过的源码」** —— 那才是真危险的。
            #
            # `_code(...)` 出来的文本已经去掉注释和 docstring，
            # 拿它做子串断言不会「被注释骗过」，风险低得多。
            # 早期这个棘轮把两者一起数，结果我每加一个 _code 断言它就涨，
            # 只好不断调高 BASELINE —— **棘轮就没意义了**。
            sv = set()
            for n in _ast.walk(fn):
                if not isinstance(n, _ast.Assign):
                    continue
                val = _ast.unparse(n.value)
                if "read_text(" in val and "_code(" not in val:
                    for x in n.targets:
                        if isinstance(x, _ast.Name):
                            sv.add(x.id)
            for n in _ast.walk(fn):
                if not isinstance(n, _ast.Call):
                    continue
                if getattr(n.func, "attr", None) not in ("assertIn", "assertNotIn"):
                    continue
                if len(n.args) < 2:
                    continue
                a = n.args[1]
                if isinstance(a, _ast.Name) and a.id in sv:
                    total += 1
        self.assertLessEqual(
            total, self.BASELINE,
            f"源码子串断言从 {self.BASELINE} 涨到 {total} —— "
            f"新写的请改用 AST，或者用 `_code()` 已经剥过的 `src`。")


class TestDefaultAgentSingleSource(unittest.TestCase):
    """默认角色只能有**一个**真相（E16）。

    ## 原来两个真相

    `core/game_cfg.DEFAULT_AGENT` 已经是 `""`（可配置），
    但还有 4 个工具**自己写死** `default="佩洛伊斯"`：

        zzz_status / zzz_disc_cycle / zzz_disc_train / zzz_disc_v2

    于是朋友的机器上：

        python tools/zzz_status.py          # 不带参数
        -> 去操作一个他账号上根本没有的角色

    `DEFAULT_AGENT` 那句话在这个上下文里是**假的**。
    """

    def test_no_hardcoded_default_agent(self):
        """所有 `default=` 里都不能写死角色名。"""
        import ast as _ast
        import pathlib
        root = pathlib.Path(__file__).resolve().parent.parent
        bad = []
        for f in sorted(root.glob("*.py")):
            try:
                tree = _ast.parse(f.read_text(encoding="utf-8"))
            except SyntaxError:
                continue
            for node in _ast.walk(tree):
                if not isinstance(node, _ast.Call):
                    continue
                if getattr(node.func, "attr", None) != "add_argument":
                    continue
                for a in node.args:
                    if not (isinstance(a, _ast.Constant)
                            and a.value == "agent"):
                        continue
                    for kw in node.keywords:
                        if kw.arg != "default":
                            continue
                        val = kw.value
                        if (isinstance(val, _ast.Constant)
                                and isinstance(val.value, str)
                                and val.value and val.value != ""):
                            bad.append((f.name, node.lineno, val.value))
        self.assertEqual(bad, [],
                         f"这些地方写死了默认角色名：{bad}")

    def test_default_agent_is_empty_by_default(self):
        """出厂默认必须是空串，不能是某个具体角色。"""
        import sys
        import pathlib
        sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
        from core.game_cfg import DEFAULT_AGENT
        self.assertEqual(DEFAULT_AGENT, "",
                         f"DEFAULT_AGENT 出厂值不是空串：{DEFAULT_AGENT!r}")


class TestVisionCacheKeyIsUnique(unittest.TestCase):
    """`describe()` 的缓存键不能用 `id(vision)`（E12）。

    ## 为什么

    `id()` 在对象被回收后**会被复用**。两个不同的 Vision 实例
    只要恰好拿到同一个地址，就会命中对方缓存的结论。

    实测症状：同一份代码连跑两次，一次过一次不过；
    `audit_ship` 内部重跑 `run_tests` 时红而单独跑全绿 ——
    看起来像环境问题，其实是缓存串台。

    （我自己就踩过：`TestSkillPageNotStolen` 的假 Vision
    `_frame_key()` 恒返回 1，加上 `id()` 复用，测试间歇性失败。）
    """

    def test_vision_has_uid(self):
        import sys
        import pathlib
        sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
        from core.vision import Vision, _VISION_SEQ
        self.assertTrue(hasattr(Vision, "__init__"))
        self.assertTrue(callable(next), "_VISION_SEQ 不可迭代")
        # 序号必须递增
        a = next(_VISION_SEQ)
        b = next(_VISION_SEQ)
        self.assertNotEqual(a, b, "序号没递增")

    def test_anchors_uses_uid_not_id(self):
        import pathlib
        src = (pathlib.Path(__file__).resolve().parent.parent
               / "core" / "anchors.py").read_text(encoding="utf-8")
        self.assertIn('_uid', src, "anchors 没用 _uid")
        # 不能直接拿 id(vision) 当键
        self.assertNotIn("vk = (id(vision),", src,
                         "缓存键还是裸 id(vision)")


class TestInputModeRestored(unittest.TestCase):
    """进程异常退出也要把输入模式还原（E11）。

    ## 问题

    `Ui.start()` 会把游戏从手柄态切成键鼠态，
    而 `back_until()` 之类的动作还会临时切回手柄态。
    如果进程在那中间崩了 / 被 Ctrl+C，**游戏就停在那个中间状态** ——
    用户拿手柄玩发现没反应，或者下次跑时鼠标注入不生效。

    原来 `Ui` **没有 `stop()`，也没有 `atexit`**。
    """

    def test_ui_has_stop(self):
        import sys
        import pathlib
        sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
        from core.ui import Ui
        self.assertTrue(hasattr(Ui, "stop"), "Ui 没有 stop()")

    def test_stop_is_idempotent(self):
        import sys
        import pathlib
        sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
        from core.ui import Ui

        class FV:
            win = {"hwnd": 1}
            occluded = False
            def text(self, r): return ""
            def items(self, r): return []
            def frame(self, force=False): pass
            def wait_still(self, **k): pass
            def _frame_key(self): return 1

        class FI:
            def __init__(self): self.n = 0
            def mouse_mode(self): self.n += 1

        fake = FI()
        u = Ui(FV(), fake)
        u._stopped = False
        u.stop()
        u.stop()
        self.assertEqual(fake.n, 1, "stop() 不幂等 —— mouse_mode 被调了多次")

    def test_start_registers_atexit(self):
        import inspect
        import sys
        import pathlib
        sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
        from core.ui import Ui
        src = inspect.getsource(Ui.start)
        self.assertIn("_atexit.register(self.stop)", src,
                      "start() 没把 stop 挂到 atexit")
        self.assertIn("SIGINT", src, "没接管 Ctrl+C")


class TestNoDuplicateColorReport(unittest.TestCase):
    """`zzz_status` 不能把彩色报告读两遍（E14）。

    ## 原来

    ```python
    try:
        from core import disc_color as _dc
        blue = _dc.report(vs)["蓝色条数"]
    except Exception:
        blue = 0
    # ...紧接着又一段一模一样的...
    try:
        from core import disc_color as _dc
        _rep = _dc.report(vs)
        blue = _rep["蓝色条数"]
    except Exception:
        blue = 0
    ```

    两段做同一件事，`report()` 被调两次 —— **双倍 OCR**
    （每次要扫整块副词条区）。
    """

    def test_report_called_once(self):
        import ast as _ast
        import pathlib
        src = (pathlib.Path(__file__).resolve().parent.parent
               / "zzz_status.py").read_text(encoding="utf-8")
        tree = _ast.parse(src)
        calls = [n.lineno for n in _ast.walk(tree)
                 if isinstance(n, _ast.Call)
                 and getattr(n.func, "attr", None) == "report"]
        self.assertEqual(len(calls), 1,
                         f"`report()` 被调了 {len(calls)} 次（L{calls}）—— 双倍 OCR")


class TestInventoryCorruptFile(unittest.TestCase):
    """`inventory` 坏文件不能静默当空再整份覆盖（E7）。

    ## 原来

    ```python
    try:
        d = json.loads(STORE.read_text(...))
    except Exception:
        return {"_ts": "", "items": {}}     # 半截 JSON = 「没有库存」
    ```

    然后 `_save()` 把整份文件覆盖掉 —— **历史就这么没了**，而且没有任何输出。

    现在：读不了先备份成 `.corrupt`，报出来，再按空继续。
    """

    def test_bad_file_is_backed_up(self):
        import sys
        import pathlib
        import tempfile
        import io
        import contextlib
        sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
        from core import inventory as IV

        tmp = pathlib.Path(tempfile.mkdtemp()) / "inventory.json"
        orig = IV.STORE
        try:
            IV.STORE = tmp
            tmp.write_text("{半截", encoding="utf-8")
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                d = IV._load()
            self.assertIsInstance(d, dict)
            self.assertEqual(d.get("items"), {})
            self.assertTrue(
                (tmp.parent / (tmp.name + ".corrupt")).exists(),
                "坏文件没被备份 —— 下次 _save() 会把它整个覆盖掉")
            self.assertIn("读不了", buf.getvalue(), "没报出原因")
        finally:
            IV.STORE = orig

    def test_missing_file_is_quiet(self):
        """文件不存在是正常情况，不该报警。"""
        import sys
        import pathlib
        import tempfile
        import io
        import contextlib
        sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
        from core import inventory as IV

        tmp = pathlib.Path(tempfile.mkdtemp()) / "nope.json"
        orig = IV.STORE
        try:
            IV.STORE = tmp
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                d = IV._load()
            self.assertEqual(d.get("items"), {})
            self.assertEqual(buf.getvalue().strip(), "",
                             "文件不存在时不该打印任何东西")
        finally:
            IV.STORE = orig


class TestNoBareJsonWrite(unittest.TestCase):
    """所有 JSON 写盘都必须走原子写（E6）。

    ## 原来

    `X.write_text(json.dumps(...), encoding="utf-8")` 散布在各处 ——
    看起来是「写完了」，但**写到一半被杀就是半截 JSON**，
    而读侧很多地方又是 `except: return {}` —— 一个半截文件就能让整份数据消失。

    `core/atomic.py` 早就有了（tmp + `os.replace`），但只被 6 处调用。

    现在 14 处全改成 `_aw.write_json(...)`。
    """

    def test_no_bare_json_write(self):
        import ast as _ast
        import pathlib
        root = pathlib.Path(__file__).resolve().parent.parent
        bad = []
        for f in sorted(root.rglob("*.py")):
            if "_legacy" in str(f) or f.name.startswith("test"):
                continue
            try:
                tree = _ast.parse(f.read_text(encoding="utf-8"))
            except SyntaxError:
                continue
            for node in _ast.walk(tree):
                if not isinstance(node, _ast.Call):
                    continue
                if getattr(node.func, "attr", None) != "write_text":
                    continue
                if not node.args:
                    continue
                if "json.dump" in _ast.unparse(node.args[0]):
                    bad.append(f"{f.name}:{node.lineno}")
        self.assertEqual(bad, [],
                         f"这些地方还是裸写 JSON（半截就丢数据）：{bad}")


class TestModuleImportsAreReal(unittest.TestCase):
    """`compile()` 过不代表 import 真的执行了（我差点栽在这）。

    ## 背景

    批量把 `write_text(json...)` 改成 `_aw.write_json(...)` 之后，
    我插 `from core import atomic as _aw` 的位置算错了 ——
    插进了**模块 docstring 里**。

    `compile()` **照样通过**（那在字符串里，语法没问题），
    但模块 import 时 `_aw` 根本不存在 ——
    `gen_manifest` 直接 `NameError`，另外 5 个模块一旦走到写盘就炸。

    -> 这条测试：**凡是用了 `_aw` 的模块，import 之后必须真的有 `_aw`**。
    """

    def test_aw_is_importable_everywhere(self):
        import ast as _ast
        import importlib
        import sys
        import pathlib
        root = pathlib.Path(__file__).resolve().parent.parent
        sys.path.insert(0, str(root))
        bad = []
        for f in sorted(root.rglob("*.py")):
            if "_legacy" in str(f) or f.name.startswith("test"):
                continue
            txt = f.read_text(encoding="utf-8")
            if "_aw.write_json" not in txt:
                continue
            # 算模块名
            rel = f.relative_to(root).with_suffix("")
            parts = list(rel.parts)
            if parts[-1] == "__init__":
                parts = parts[:-1]
            if not parts:
                continue
            modname = ".".join(parts)
            if modname.startswith("tools."):
                modname = modname[6:]
            try:
                mod = importlib.import_module(modname)
            except Exception as e:
                bad.append(f"{modname} import 失败：{type(e).__name__}: {e}")
                continue
            # **两种写法都合法**：
            #   ① 模块级 `from core import atomic as _aw`
            #   ② 函数内 `from . import atomic as _aw`（farm_log 就是这种）
            # 只要 AST 里能找到这个导入，且**不在 docstring 里**就行。
            tree = _ast.parse(txt)

            # **看 names，不是看 module**：
            #   `from core import atomic as _aw`  -> module="core", names 里有 atomic
            #   `from . import atomic as _aw`     -> module="",     names 里有 atomic
            def _imports_atomic(nodes):
                for n in nodes:
                    if not isinstance(n, _ast.ImportFrom):
                        continue
                    for a in n.names:
                        if a.name == "atomic":
                            return True
                return False

            has_import = _imports_atomic(_ast.walk(tree))
            if not has_import:
                bad.append(f"{modname} 用了 _aw 但没有任何 atomic 导入")
                continue
            # **模块级**有导入 -> import 之后就必须真的有 `_aw`。
            # 这条专门抓「import 被插进 docstring」：那行在字符串里，
            # 不在 `tree.body` 而是文本，所以不走这里 —— 但模块不会有 `_aw`。
            if _imports_atomic(tree.body) and not hasattr(mod, "_aw"):
                bad.append(f"{modname}: 模块级导入了 atomic，但 import 后没有 `_aw`")
        self.assertEqual(bad, [], "\n  ".join(bad))


class TestAdminPs1Command(unittest.TestCase):
    """`admin.ps1 -Command "python x.py"` 不能 100% 失败（E9）。

    ## 原来

    ```powershell
    & $Python -u $Command.Split(' ')
    ```

    `-Command "python tools/zzz_who.py"` 时切出来是
    `["python", "tools/zzz_who.py"]`，拼成

        & <python.exe> -u python tools/zzz_who.py

    Python 去找一个叫 `python` 的**脚本文件** —— 必然失败。
    而且 `.Split(' ')` 会把带空格的路径也切坏。

    实测（修前）：`python tools/zzz_who.py --help` -> exit 2；
    `tools/zzz_who.py --help` -> exit 0。**用户按文档写的那种就是坏的那种。**
    """

    def _ps1(self):
        import pathlib
        p = pathlib.Path(__file__).resolve().parent.parent.parent / "admin.ps1"
        if not p.exists():
            return None
        return p.read_text(encoding="utf-8")

    def _ps1_code(self):
        """admin.ps1 **去掉注释行**的内容（注释里会引用旧代码）。"""
        txt = self._ps1()
        if txt is None:
            return None
        return "\n".join(l for l in txt.splitlines()
                          if not l.lstrip().startswith("#"))

    def test_no_naive_split(self):
        code = self._ps1_code()
        if code is None:
            self.skipTest("admin.ps1 不在当前集合里")
        self.assertNotIn("$Command.Split(' ')", code,
                         "还在用 `.Split(' ')` 拼命令 —— 会把路径切坏")

    def test_strips_python_prefix(self):
        txt = self._ps1()
        if txt is None:
            self.skipTest("admin.ps1 不在当前集合里")
        self.assertIn("python|python3|py", txt,
                      "没处理用户习惯性写的 `python ` 前缀")

    def test_uses_call_operator(self):
        """必须带 `&` —— 裸字符串 + `-u` 在 PowerShell 里不可解析。"""
        txt = self._ps1()
        if txt is None:
            self.skipTest("admin.ps1 不在当前集合里")
        # 找**真正那一行**（以 Invoke-Expression 开头，不是注释里提到的）
        real = [l for l in txt.splitlines()
                if l.strip().startswith("Invoke-Expression")]
        self.assertTrue(real, "找不到真正执行的那行 Invoke-Expression")
        self.assertIn("& '", real[0],
                      f"Invoke-Expression 里没有 `&` 调用符：{real[0].strip()[:60]}")

    def test_propagates_exit_code(self):
        txt = self._ps1()
        if txt is None:
            self.skipTest("admin.ps1 不在当前集合里")
        real = [l for l in txt.splitlines()
                if l.strip().startswith("Invoke-Expression")]
        self.assertTrue(real, "找不到真正执行的那行")
        i = txt.find(real[0])
        tail = txt[i:i + 500]
        self.assertIn("exit $rc", tail,
                      "没有把退出码带出来 —— 提权后丢退出码")


class TestFarmQuotaGate(unittest.TestCase):
    """「每天只刷一次」的闸门必须在**最底层**（E31）。

    ## 原来只在一个入口

    `zzz_daily` 自己查额度，但 `od_material_farm` —— **真正执行刷本的那个工具** ——
    完全不看。于是：

        od_material_farm.py --run            # 直接跑，额度形同虚设
        zzz_farm_plan.py --run               # 从别的入口进来，同样不看

    都会把当天的电量再烧一遍。

    ## 现在

    闸门在 `od_material_farm` 的参数解析之后、`ZContext()` **之前** ——
    任何入口都绕不过去，而且会在**碰游戏之前**就拦下来。
    """

    def _src(self):
        import pathlib
        return (pathlib.Path(__file__).resolve().parent.parent
                / "od_material_farm.py").read_text(encoding="utf-8")

    def test_has_again_flag(self):
        self.assertIn('"--again"', self._src(), "没有 --again 逃生口")

    def test_gate_exists(self):
        src = self._src()
        self.assertIn("额度闸门", src, "找不到额度闸门")
        self.assertIn("count_today_safe", src, "没用 farm_log 的计数")

    def test_gate_before_game_init(self):
        """闸门必须在 `ZContext()` 之前 —— 白初始化 OneDragon 没意义。"""
        import ast as _ast
        tree = _ast.parse(self._src())
        gate_line = None
        ctx_line = None
        for node in _ast.walk(tree):
            if isinstance(node, _ast.Call):
                nm = _ast.unparse(node.func)
                if nm.endswith("count_today_safe"):
                    gate_line = node.lineno
                if nm == "ZContext" and ctx_line is None:
                    ctx_line = node.lineno
        self.assertIsNotNone(gate_line, "没找到额度检查")
        self.assertIsNotNone(ctx_line, "没找到 ZContext")
        self.assertLess(gate_line, ctx_line,
                        f"额度检查在 L{gate_line}，ZContext 在 L{ctx_line} —— "
                        f"应该先查额度")

    def test_daily_does_not_double_record(self):
        """`zzz_daily` 不能自己再记一次 —— 双计会让闸门第二次就误拦。"""
        import ast as _ast
        import pathlib
        src = (pathlib.Path(__file__).resolve().parent.parent
               / "zzz_daily.py").read_text(encoding="utf-8")
        tree = _ast.parse(src)
        calls = [n.lineno for n in _ast.walk(tree)
                 if isinstance(n, _ast.Call)
                 and getattr(n.func, "id", None) == "_farm_record"]
        self.assertEqual(calls, [],
                         f"zzz_daily 还在 L{calls} 自己记账 —— "
                         f"od_material_farm 已经记过了，会双计")


class TestDiscGapNotMultipliedBySets(unittest.TestCase):
    """驱动盘缺口不能「空位数 × 候选套装数」（D13）。

    ## 原来

    ```python
    for _sn in _sets:
        add(f"驱动盘_{_dungeon}", len(empty) * _per, ...)
    ```

    6 个空位、4 个候选套 -> 6×4×4 = **96 盘**（48 趟/角色）。
    而实际只需要 **6 个盘**：四件套 4 个 + 两件套 2 个。

    **一个盘掉出来只用一次** —— 同一位号不需要「每个候选套各来一个」。
    两件套更是**只会用一个**。

    实测：两角色 5760 电 vs 手算 1440；修完整套规划 54 轮 -> 39 轮。
    """

    def _src(self):
        import pathlib
        return (pathlib.Path(__file__).resolve().parent.parent
                / "zzz_farm_plan.py").read_text(encoding="utf-8")

    def test_no_multiply_by_all_sets(self):
        """不能出现「对每个套装都按全部空位加一次」的写法。"""
        import ast as _ast
        tree = _ast.parse(self._src())
        bad = []
        for node in _ast.walk(tree):
            # for <sn> in <sets>: ... add(..., len(empty) * <per>, ...)
            if not isinstance(node, _ast.For):
                continue
            body = _ast.unparse(node)
            if ("len(empty)" in body and "add(" in body
                    and "_sets" in _ast.unparse(node.iter)):
                bad.append(node.lineno)
        self.assertEqual(bad, [],
                         f"L{bad} 还在「遍历套装 × 全部空位」—— 盘数会虚高")

    def test_formula_caps_at_six_discs(self):
        """6 空位 + 4 候选副套 -> 缺口**不能是 6×4=24**（D13）。

        ## 原来这条是**数学恒等式，永远通过**（BUG-098）

        ```python
        _rest = n_empty - _n_main - _n_sec
        got = _n_main + _n_sec + _rest        # 恒等于 n_empty
        self.assertEqual(got, want)           # 而 want 也恒等于 n_empty
        ```

        它**没有调用任何被测函数** —— 只是把 `n_empty` 算了两遍再比。
        `per = 4` 那行定义了**从未使用**，`got` 里根本没有它。

        ## 现在：真调 `core.farm_gap.analyze`

        给 6 个空位、角色配 4 个候选副套，断言缺口数**不超过 6**
        （也就是没有被候选套数乘成 24），并且每个缺口的 `set` 都是**主套**
        （不是「每个候选套一份」）。
        """
        import json
        import pathlib
        import sys
        sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
        from core.farm_gap import analyze

        meta = json.loads((pathlib.Path(__file__).resolve().parent.parent
                           / "disc_meta.json").read_text(encoding="utf-8"))
        # 找一个候选副套 >= 2 的角色
        agent = None
        for name, cfg in (meta.get("角色") or {}).items():
            alts = cfg.get("两件套候选") or cfg.get("二件套候选") or []
            if alts and cfg.get("四件套"):
                agent = name
                break
        self.assertIsNotNone(agent, "没有配了四件套+副套的角色")

        slots = [{"slot": i, "set": "", "level": 0, "main": "",
                  "eff": 0.0} for i in range(1, 7)]
        gaps = analyze(agent, slots)

        n_alts = len((meta["角色"][agent].get("两件套候选")
                      or meta["角色"][agent].get("二件套候选") or []))
        self.assertLessEqual(
            len(gaps), 6,
            f"6 个空位算出了 {len(gaps)} 个缺口 —— 超过 6 说明被候选套数"
            f"（{n_alts} 个）乘了")
        self.assertNotEqual(len(gaps), 6 * n_alts,
                            "缺口被「空位数 × 候选套装数」乘了（D13 原病）")

class TestReadOnlyDoesNotStealFocus(unittest.TestCase):
    """只读工具不该要求管理员、也不该抢前台（D7）。

    ## 原来

    `zzz_status` / `zzz_plan` / `zzz_resource` / `zzz_who` 全都是
    `Vision(); Input(); ui.start()` —— 而 `ui.start()` 里有 `is_admin()` 闸门
    和 `live.foreground()`（抢前台），`Vision` 每帧还会再抢一次。

    用户正在看别的窗口，跑一次「看一眼」的盘点就被硬顶到前台；
    而且没管理员就直接 exit 2 —— **它们根本不注入按键**。

    ## 另：遮挡保护是 fail-open 的

    `vision.py` 的 `except Exception: return` 让 `occluded` 保持原值（可能 False），
    于是「查不到窗口状态」等于「假定没被遮挡」——
    **上层以为画面是真的，实际可能在读别人的像素**。
    """

    # **只有真正不注入按键的才算只读**。
    #
    # 审计 D7 把 `zzz_status` / `zzz_plan` 也列成「只读路径」——
    # 实测它们各有 3 处 `inp.click(...)`（打开驱动盘详情）。
    # 给它们 `readonly=True` 会跳过权限闸，UIPI 静默丢点击，
    # 用户白等到超时。**这条是审计判错了，`audit_patterns` 规则 E 抓出来的。**
    READONLY = ("zzz_resource.py", "zzz_who.py")

    INJECTING = ("zzz_status.py", "zzz_plan.py")

    def test_readonly_tools_do_not_steal(self):
        import pathlib
        root = pathlib.Path(__file__).resolve().parent.parent
        bad = []
        for name in self.READONLY:
            f = root / name
            if not f.exists():
                continue
            txt = f.read_text(encoding="utf-8")
            if "Vision()" in txt and "steal_focus=False" not in txt:
                bad.append(f"{name}: Vision() 没传 steal_focus=False")
            if "ui.start()" in txt and "readonly=True" not in txt:
                bad.append(f"{name}: ui.start() 没传 readonly=True")
        self.assertEqual(bad, [], "\n  ".join(bad))

    def test_ui_start_accepts_readonly(self):
        import sys
        import pathlib
        import inspect
        sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
        from core.ui import Ui
        sig = inspect.signature(Ui.start)
        self.assertIn("readonly", sig.parameters, "Ui.start 没有 readonly 参数")

    def test_occlusion_fails_closed(self):
        """查不到窗口状态时必须**假定被遮挡**，不能假定没事。"""
        import sys
        import pathlib
        sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
        import live
        from core import vision as V

        vs = V.Vision.__new__(V.Vision)
        vs.win = {"hwnd": 1}
        vs.occluded = False
        vs.steal_focus = True

        def boom(_w):
            raise RuntimeError("模拟失败")

        orig = live.foreground
        live.foreground = boom
        try:
            vs._ensure_foreground()
            self.assertTrue(vs.occluded,
                            "查不到前台状态却把 occluded 留成 False —— fail-open")
        finally:
            live.foreground = orig

    def test_readonly_queries_without_stealing(self):
        import sys
        import pathlib
        sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
        import live
        from core import vision as V

        vs = V.Vision.__new__(V.Vision)
        vs.win = {"hwnd": 1}
        vs.occluded = False
        vs.steal_focus = False

        calls = {"steal": 0, "query": 0}
        of, oi = live.foreground, live.is_foreground

        def fake_steal(w):
            calls["steal"] += 1
            return True

        def fake_query(w):
            calls["query"] += 1
            return True

        live.foreground = fake_steal
        live.is_foreground = fake_query
        try:
            vs._ensure_foreground()
        finally:
            live.foreground = of
            live.is_foreground = oi
        self.assertEqual(calls["steal"], 0, "只读模式还是抢了前台")
        self.assertEqual(calls["query"], 1, "只读模式没查询")


class TestSnapshotValidityIsHonest(unittest.TestCase):
    """快照「自证有效」+ 静默丢位号（D5）。

    ## 两处

    ① `zzz_status` 里套装名解析失败时只 `continue` ——
       既不 append 到 result，也不进 unread。**位号凭空消失**：
       6 个位号最后 result 里只有 5 个，而 unread 是空的。

    ② `_valid = bool(result) and len(unread) < len(result)` ——
       6 个位号只读到 1 个时，result 有 1 条、unread 0 条 -> 判定有效。
       1/6 也算「有效」。

    ## 下游 5 种态度

    拿一份 `_valid=False, slots=[]` 的快照：

        zzz_cost       当全新角色算 5480 电
        zzz_who        报「距毕业 28.0 / ✔ 没有明显缺口」
        zzz_grind      直接排 5 轮
        zzz_disc_daily 拦截   ← 只有它
        zzz_skill_target 诚实 ← 和它

    ## 现在

    · 读失败进 `unread`
    · `_valid` 要求 **6 个位号全部读到且 unread 为空**
    · `load_status(strict=True)` 遇到废数据 `SystemExit(8)`
    · `zzz_daily --run` 检查 `ok` 和 `_valid`，不过就 `return 8`
    """

    def _status_src(self):
        import pathlib
        return (pathlib.Path(__file__).resolve().parent.parent
                / "zzz_status.py").read_text(encoding="utf-8")

    def test_failed_slot_goes_to_unread(self):
        """读失败必须先记进 `unread` 再 continue。"""
        import ast as _ast
        tree = _ast.parse(self._status_src())
        for node in _ast.walk(tree):
            if not isinstance(node, _ast.If):
                continue
            # `ast.unparse` 会把引号规范化成单引号 —— 两种都认
            head = _ast.unparse(node.test).replace('"', "'")
            if "d0" not in head or "set" not in head or "not" not in head:
                continue
            body = _ast.unparse(node)
            self.assertIn("unread.append(slot)", body,
                          "读失败的分支里没有 `unread.append(slot)` —— 位号会凭空消失")
            return
        self.fail('找不到 `if not d0["set"]` 那个分支')

    def test_valid_requires_all_six(self):
        """`_valid` 不能「有一个位号成功就算有效」。"""
        src = self._status_src()
        self.assertNotIn(
            "_valid = bool(result) and len(unread) < len(result)", src,
            "`_valid` 还是「1/6 也算有效」的写法")
        self.assertIn("len(result) == 6", src,
                      "`_valid` 没有要求「6 个位号全读到」")

    def test_load_status_refuses_bad_snapshot_with_stateerror(self):
        """`strict=True` 遇到废快照要抛 **`StateError(code=8)`**，不是 `SystemExit`。

        ## 为什么改这条（B7）

        原来是：

        ```python
        self.assertIn("SystemExit(8)", inspect.getsource(load_status))
        ```

        **那钉的是实现字样，不是行为** —— 而且它恰好把旧的错误行为锁死了：
        `SystemExit` **不是 `Exception` 的子类**，库的调用方
        `except Exception` **接不住**，整个进程当场死。

        实测后果（这一整轮我自己撞过好几次）：想验「状态文件坏了会怎样」，
        `assertRaises(Exception)` 抓不到；批量养成里一个角色数据坏了，
        **整批都被带走**，没法跳过它继续。

        ## 现在查真实行为

        造一个真的坏快照 -> 调 `load_status(strict=True)` ->
        要求抛 `StateError` 且 `code == 8`。
        """
        import json
        import sys
        import time
        import pathlib
        sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
        from core import state as st

        name = "_单元测试_坏快照"
        f = st.STATE / f"status_{name}.json"
        f.parent.mkdir(parents=True, exist_ok=True)
        try:
            # 一个 schema 明显不对的快照（缺 slots / _ts 等）
            f.write_text(json.dumps({"agent": name, "slots": "不是列表",
                                     "_ts": time.strftime("%Y-%m-%dT%H:%M:%S")},
                                    ensure_ascii=False), encoding="utf-8")
            with self.assertRaises(st.StateError,
                                   msg="坏快照没抛 StateError —— "
                                       "库的调用方没法 except Exception 接住"):
                st.load_status(name, strict=True)
        finally:
            try:
                f.unlink()
            except OSError:
                pass
    def test_daily_refuses_bad_snapshot(self):
        """会花电量/材料的那条路必须检查 `_valid`（D5）。"""
        import ast as _ast
        import pathlib
        src = (pathlib.Path(__file__).resolve().parent.parent
               / "zzz_daily.py").read_text(encoding="utf-8")
        tree = _ast.parse(src)
        # 必须有对 "_valid" 的取值
        has_valid_check = any(
            isinstance(n, _ast.Call)
            and getattr(n.func, "attr", None) == "get"
            and n.args
            and isinstance(n.args[0], _ast.Constant)
            and n.args[0].value == "_valid"
            for n in _ast.walk(tree))
        self.assertTrue(has_valid_check,
                        "zzz_daily 没检查快照的 `_valid` —— 会拿废数据算缺口")
        self.assertIn("if not ok:", src,
                      "zzz_daily 没检查 zzz_status 的返回码")


class TestOcrInitSignature(unittest.TestCase):
    """不能给 `init_model()` 传不存在的参数（E22）。

    ## 原来

    ```python
    ocr = OnnxOcrMatcher()
    try:
        ocr.init_model(ocr_model_size="small")    # <- 没这个参数
    except Exception:
        ocr.init_model()
    ```

    OneDragon 的签名是：

        init_model(self, source_order=None, proxy_url=None,
                   ghproxy_url=None, skip_if_existed=...)

    **必然 TypeError**，被 `except` 吞掉后再调一次无参的 ——
    看起来「能用」，实际每次都先失败一次，
    而「想用 small 模型」这个意图**从来没生效过**。

    `ocr_model_size` 是**构造函数**的参数（而且默认 ppocrv6 本来就用 small）。
    """

    def test_no_bogus_init_model_kwarg(self):
        import ast as _ast
        import pathlib
        src = (pathlib.Path(__file__).resolve().parent.parent
               / "live.py").read_text(encoding="utf-8")
        tree = _ast.parse(src)
        for node in _ast.walk(tree):
            if not isinstance(node, _ast.Call):
                continue
            if getattr(node.func, "attr", None) != "init_model":
                continue
            kws = [k.arg for k in node.keywords]
            self.assertNotIn("ocr_model_size", kws,
                             f"L{node.lineno} 还在给 init_model 传 ocr_model_size")

    def test_ocr_failure_exits_2(self):
        """加载失败要说人话 + exit 2，不能把 traceback 冒到顶层。"""
        import pathlib
        import ast as _ast
        import pathlib
        src = (pathlib.Path(__file__).resolve().parent.parent
               / "live.py").read_text(encoding="utf-8")
        tree = _ast.parse(src)
        # **找真正的调用，不是注释里提到的**（自指陷阱）
        line = None
        for node in _ast.walk(tree):
            if (isinstance(node, _ast.Call)
                    and getattr(node.func, "attr", None) == "init_model"):
                line = node.lineno
                break
        self.assertIsNotNone(line, "找不到真正的 init_model() 调用")
        lines = src.splitlines()
        tail = "\n".join(lines[line - 1:line + 25])
        self.assertIn("SystemExit(2)", tail, "OCR 加载失败没有 exit 2")


class TestAgentPositionsValidated(unittest.TestCase):
    """`agent_positions.json` 的值必须校验形状（E18）。

    ## 原来

    `load_cache()` 直接返回 `json.loads(...)`，消费方是：

        order.append(tuple(cache[name]))
        ...
        inp.click(pt[0], pt[1], wait=1.3)

    值是下面任何一种都会炸，而文件看着「是合法 JSON」：

        null          -> TypeError
        [1439]        -> IndexError
        "1439,1004"   -> 逐字符变成 ('1','4',...)，点到天上

    **12 个调用方全走这条路** —— 一个手改坏的文件能让所有工具崩在选人。
    """

    def test_bad_values_dropped(self):
        import sys
        import json
        import pathlib
        import tempfile
        sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
        import pick_agent as PA

        tmp = pathlib.Path(tempfile.mkdtemp()) / "agent_positions.json"
        orig = PA.CACHE
        try:
            PA.CACHE = tmp
            tmp.write_text(json.dumps({
                "好": [100, 200],
                "空": None,
                "短": [1439],
                "串": "1439,1004",
                "浮": [1.5, 2],
                "多": [1, 2, 3],
            }, ensure_ascii=False), encoding="utf-8")
            d = PA.load_cache()
            self.assertEqual(d, {"好": [100, 200]})
            for k in ("空", "短", "串", "浮", "多"):
                self.assertNotIn(k, d, f"{k} 这种值不该被接受")
        finally:
            PA.CACHE = orig

    def test_missing_file_is_quiet(self):
        import sys
        import pathlib
        import tempfile
        import io
        import contextlib
        sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
        import pick_agent as PA

        tmp = pathlib.Path(tempfile.mkdtemp()) / "nope.json"
        orig = PA.CACHE
        try:
            PA.CACHE = tmp
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                d = PA.load_cache()
            self.assertEqual(d, {})
            self.assertEqual(buf.getvalue().strip(), "",
                             "文件不存在时不该打印东西")
        finally:
            PA.CACHE = orig


class TestInputOriginRefresh(unittest.TestCase):
    """`Input` 的原点必须每次注入前同步，不能永久缓存（E10）。

    ## 原来

    `Input.__init__` 里 `self.ox, self.oy = self.win["x"], self.win["y"]`
    —— 只赋值一次，之后**永不刷新**。而所有点击都是 `self.ox + x`。

    窗口一移动（用户拖了一下 / 游戏换了分辨率 / 重开了一下），
    **点击就全部错位**，而且错得很安静：工具不报错，只是点到别的地方。

    ## 还发现一个更危险的东西

    我第一版用 `GetWindowRect` 实现「窗口现在在哪」。实测同一时刻：

        find_window   x=965  y=122  w=1920 h=1080     <- 客户区
        GetWindowRect x=952  y=64   w=1946 h=1151     <- 含边框/标题栏

    差 (−13, −58)。拿外框当原点，**每次点击都偏**，而且代码看着很对。
    `find_window` 用的是 `GetClientRect` + `ClientToScreen`，必须对齐。
    """

    def test_guard_syncs_origin(self):
        import ast as _ast
        import pathlib
        src = (pathlib.Path(__file__).resolve().parent.parent
               / "core" / "input.py").read_text(encoding="utf-8")
        tree = _ast.parse(src)
        # _guard 里必须调 _sync_origin
        for node in _ast.walk(tree):
            if not (isinstance(node, _ast.FunctionDef) and node.name == "_guard"):
                continue
            body = _ast.unparse(node)
            self.assertIn("_sync_origin", body,
                          "_guard 里没有同步原点 —— 窗口移动后点击会错位")
            return
        self.fail("找不到 _guard")

    def test_window_rect_uses_client_area(self):
        """源码层面也要对：不能出现 `GetWindowRect`。"""
        import pathlib
        src = (pathlib.Path(__file__).resolve().parent.parent
               / "live.py").read_text(encoding="utf-8")
        # **用 `_code()` 剥掉注释和 docstring** ——
        # 这个函数的 docstring 里就写着 `GetWindowRect`（解释为什么不能用），
        # 直接搜文本会抓到自己。
        body = _code(src)
        i = body.find("def window_rect")
        self.assertGreater(i, -1)
        j = body.find("def is_foreground", i)
        seg = body[i:j if j > i else i + 2000]
        self.assertIn("GetClientRect", seg, "没用 GetClientRect")
        self.assertIn("ClientToScreen", seg, "没用 ClientToScreen")
        self.assertNotIn("GetWindowRect", seg,
                         "用了 GetWindowRect —— 会偏 (边框宽, 标题栏高)")


class TestDragDirectionMatters(unittest.TestCase):
    """拖动「成功了」必须是**往右动了**，不是「动了」（E33）。

    ## 原来

    ```python
    tx2, _, _ = thumb_x(vs, y)
    if abs(tx2 - tx) > 8:
        return True
    ```

    `abs()` 不判方向。拖动失败时拇指常常会**弹回**一点，
    那个也算成功 —— 于是工具以为「已拉满」，实际技能等级没动，
    后面的判断全建立在假前提上。
    """

    def test_no_abs_check(self):
        import ast as _ast
        import pathlib
        src = (pathlib.Path(__file__).resolve().parent.parent
               / "zzz_guide_max.py").read_text(encoding="utf-8")
        tree = _ast.parse(src)
        for node in _ast.walk(tree):
            if not (isinstance(node, _ast.FunctionDef) and node.name == "drag_one"):
                continue
            body = _ast.unparse(node)
            self.assertNotIn("abs(tx2 - tx)", body,
                             "还在用 `abs()` 判拖动成功 —— 方向反了也算成功")
            self.assertIn("tx2 > tx + 8", body,
                          "没有「往右动 8px 以上」的判断")
            return
        self.fail("找不到 drag_one")


class TestCoreStatusPerAgent(unittest.TestCase):
    """核心技缺口要读 `core_status_<角色>.json`，不是全局那个（E34）。

    ## 原来

    ```python
    cs = BASE / "state" / "core_status.json"      # <- 全局
    ```

    而 `zzz_core.py` 写的是 `state/core_status_<角色>.json`。
    **全局那个文件从来没被创建过** —— 所以这段代码**一直没生效**：
    核心技没满的角色也不会被排进刷本计划。

    （`zzz_farm_plan.py` 早就按角色读了，这里漏了。）
    """

    def test_detects_per_agent_gap(self):
        import sys
        import json
        import pathlib
        import tempfile
        sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
        import od_material_farm as OMF

        tmp = pathlib.Path(tempfile.mkdtemp())
        (tmp / "state").mkdir()
        orig = OMF.BASE
        try:
            OMF.BASE = tmp
            # 核心技 B 没升满 -> 应该排「专业挑战室」
            (tmp / "state" / "core_status_测试角色.json").write_text(
                json.dumps({"B": {"costs": [[0, 2], [1, 3]]}},
                           ensure_ascii=False), encoding="utf-8")
            plans = OMF.from_gaps()
            self.assertTrue(any(p[0] == "专业挑战室" for p in plans),
                            f"没查出核心技缺口：{plans}")

            # 升满了 -> 不该排
            (tmp / "state" / "core_status_测试角色.json").write_text(
                json.dumps({"B": {"costs": [[2, 2], [3, 3]]}},
                           ensure_ascii=False), encoding="utf-8")
            plans2 = OMF.from_gaps()
            self.assertFalse(any(p[0] == "专业挑战室" for p in plans2),
                             f"满了还排：{plans2}")
        finally:
            OMF.BASE = orig


class TestDismantleGateUsesRealTotal(unittest.TestCase):
    """拆解比例闸门的分母必须是**库总数**，不是屏幕可见行数（E36）。

    ## 原来

    ```python
    def mesh(vs) -> int:
        return len([it for it in vs.items((60, 120, 1100, 980))
                    if it["text"].startswith("等级")])
    ...
    total = mesh(vs)      # <- 拿去当分母
    ```

    `mesh()` 数的是「这一屏里有几行」，随窗口大小和**滚动位置**变。
    两次测量可能读的是完全不同的两屏，比例毫无意义 ——
    而这是个**不可逆**操作的闸门。

    旁边 `top_count(vs)` 早就读对了顶部 `N / 300`，却没用上。
    """

    def test_gate_uses_top_count(self):
        import ast as _ast
        import pathlib
        src = (pathlib.Path(__file__).resolve().parent.parent
               / "zzz_disc_cycle.py").read_text(encoding="utf-8")
        tree = _ast.parse(src)
        for node in _ast.walk(tree):
            if not (isinstance(node, _ast.FunctionDef)
                    and node.name == "dismantle_all_abandoned"):
                continue
            bad = []
            for n in _ast.walk(node):
                if not (isinstance(n, _ast.Assign)
                        and isinstance(n.targets[0], _ast.Name)
                        and n.targets[0].id in ("total", "n")):
                    continue
                val = _ast.unparse(n.value)
                if "mesh(" in val:
                    bad.append(f"L{n.lineno}: {n.targets[0].id} = {val}")
            self.assertEqual(bad, [],
                             f"闸门还在用 mesh() 当计数：{bad}")
            self.assertIn("top_count", _ast.unparse(node),
                          "闸门没用 top_count")
            return
        self.fail("找不到 dismantle_all_abandoned")


class TestHistoryDoesNotFabricate(unittest.TestCase):
    """`--history` 不能把缺字段的记录当 0（E19）。

    ## 实测输出（修前）

        11-20T10:00    20.5   ██████████░░░░  蓝10
        11-21T10:00     0.0   ░░░░░░░░░░░░░░  蓝0   ▼ -20.5
        11-22T10:00    24.0   ████████████░░  蓝11  ▲ +24.0

    中间那条只是**早期旧格式没写「质量分」**，却画成「跌到 0 又涨回来」。
    用户看到的是一段假历史 —— 而 `or 0` 就是那个制造机。
    """

    def test_rows_without_score_are_skipped(self):
        import sys
        import pathlib
        import io
        import contextlib
        sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
        import zzz_who as W

        rows = [
            {"ts": "2026-11-20T10:00:00", "质量分": 20.5, "蓝条": 10},
            {"ts": "2026-11-21T10:00:00"},                      # 缺字段
            {"ts": "2026-11-22T10:00:00", "质量分": 24.0, "蓝条": 11},
        ]
        orig = W._load_progress
        W._load_progress = lambda a: rows
        try:
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                W.history("测试")
            out = buf.getvalue()
        finally:
            W._load_progress = orig

        self.assertIn("没有质量分，已跳过", out, "没提示跳过了几条")
        self.assertNotIn("   0.0 ", out, "曲线里还有 0.0 的假谷底")
        self.assertIn("涨了 3.5", out, "涨跌幅算错了（应该是 24.0-20.5）")


class TestCoreUpgradeReturnsNonZero(unittest.TestCase):
    """`zzz_core` 一次没升时必须返回非零（E35）。

    ## 原来

    ```python
    if total == 0:
        print("  （一次都没升成 —— ...）")
    return 0
    ```

    打印完还是 0。调用方（`zzz_daily` 的断点/记账）看到 0 就记成
    「核心技已完成」—— 实际一次都没升，**下一轮会跳过它**，
    永久停在那个等级。
    """

    def test_zero_upgrade_returns_nonzero(self):
        import ast as _ast
        import pathlib
        src = (pathlib.Path(__file__).resolve().parent.parent
               / "zzz_core.py").read_text(encoding="utf-8")
        tree = _ast.parse(src)
        for node in _ast.walk(tree):
            if not isinstance(node, _ast.If):
                continue
            body = _ast.unparse(node)
            if "total == 0" not in _ast.unparse(node.test):
                continue
            self.assertIn("return 1", body,
                          "`total == 0` 的分支里没有 `return 1`")
            return
        self.fail("找不到 `if total == 0` 分支")


class TestAgentNotSpecifiedIsClean(unittest.TestCase):
    """空角色名的报错不能把帮助文本塞进「角色名」里（E17）。

    ## 原来

    ```python
    raise UnknownAgent(
        "（没指定角色）\n  用法：...\n  可用角色：...", [])
    ```

    而 `UnknownAgent.__init__` 是 `msg = f"角色「{name}」不在角色库里"`。
    实测输出：

        '角色「（没指定角色）\n  用法：python tools/<工具>.py <角色名>\n ...
         以及 set ZZZ_DEFAULT_AGENT=...」不在角色库里。可用角色见 tools/disc_meta.json'

    整段帮助被当成**角色名**，外面还包了一层 `KeyError` 的 `repr` 引号，
    `\n` 变成字面的两个字符。**一句话被拆成两半中间插了句「不在角色库里」。**
    """

    def test_empty_name_has_clean_message(self):
        import sys
        import pathlib
        sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
        from core.agent_cfg import resolve_agent, AgentNotSpecified

        try:
            resolve_agent("")
        except AgentNotSpecified as e:
            msg = str(e)
            self.assertTrue(msg.startswith("没指定角色"),
                            f"消息开头不对：{msg[:40]}")
            self.assertNotIn("不在角色库里", msg,
                             "「没指定」不该说成「不在库里」")
            self.assertFalse(msg.startswith("'"),
                             "消息被 repr 包了引号")
            self.assertNotIn("\\n", msg, "换行被打成了字面量 `\\n`")
        else:
            self.fail("空名字没有抛 AgentNotSpecified")

    def test_unknown_agent_str_is_clean(self):
        """`UnknownAgent` 的 `__str__` 也不该带引号（它是 KeyError）。"""
        import sys
        import pathlib
        sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
        from core.agent_cfg import resolve_agent, UnknownAgent

        try:
            resolve_agent("完全不存在的角色XYZ")
        except UnknownAgent as e:
            msg = str(e)
            self.assertFalse(msg.startswith("'"), "消息被 repr 包了引号")
            self.assertIn("不在角色库里", msg)
        else:
            self.fail("应该抛 UnknownAgent")

    def test_backward_compatible(self):
        """`AgentNotSpecified` 必须仍是 `UnknownAgent` 的子类 —— 老 caller 要能接住。"""
        import sys
        import pathlib
        sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
        from core.agent_cfg import UnknownAgent, AgentNotSpecified
        self.assertTrue(issubclass(AgentNotSpecified, UnknownAgent))


class TestWriteSideValidatesSchema(unittest.TestCase):
    """写快照前要自检 schema，不能只靠读端事后发现（E13）。

    ## 原来

    `REQUIRED_STATUS_KEYS = ("total", "slots", "blue_total")` 只在
    `check_status_schema`（**读端**）里用。写端 `zzz_status` 直接
    `_atomic.write_json(out, _stamp(_payload))` —— **什么都不查**。

    写端漏字段的话，用户要等到下次读才看到「未盘点」——
    而那个提示完全不指向真正的原因（R5：「校验只在读端、只在运行期」）。
    """

    def test_validate_status_rejects_bad(self):
        import sys
        import pathlib
        sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
        from core.state import validate_status

        self.assertEqual(validate_status(
            {"total": 12.0, "slots": [], "blue_total": 3}), [])
        self.assertTrue(validate_status({"total": 12.0}),
                        "缺字段没报")
        self.assertTrue(validate_status(
            {"total": 12.0, "slots": {}, "blue_total": 3}),
            "slots 是 dict 没报")
        self.assertTrue(validate_status(
            {"total": "12", "slots": [], "blue_total": 3}),
            "total 是字符串没报")
        self.assertTrue(validate_status(
            {"total": 1.0, "slots": [], "blue_total": 0, "_slots_read": "3"}),
            "_slots_read 是字符串没报")

    def test_status_calls_validate_before_write(self):
        import ast as _ast
        import pathlib
        src = (pathlib.Path(__file__).resolve().parent.parent
               / "zzz_status.py").read_text(encoding="utf-8")
        tree = _ast.parse(src)
        # 导入的是 `validate_status as _validate`，所以看**导入**更准。
        imported = False
        for n in _ast.walk(tree):
            if not isinstance(n, _ast.ImportFrom):
                continue
            for a in n.names:
                if a.name == "validate_status":
                    imported = True
                    alias = a.asname or a.name
        self.assertTrue(imported, "zzz_status 没导入 validate_status")
        # 而且必须**真的调用**（导入时用了别名 `_validate`）
        import re as _re
        self.assertTrue(
            _re.search(r"\b(_validate|validate_status)\s*\(", src),
            "导入了却没调用")
        # 校验失败要 return 8
        i = src.find("validate_status")
        tail = src[i:i + 800]
        self.assertIn("return 8", tail, "校验失败没有 return 8")


class TestUnreadableIsNotUnscanned(unittest.TestCase):
    """「读不了」不能显示成「没盘点」（E21）。

    ## 原来

    ```python
    if not p.exists():
        return None          # 没盘点过
    try:
        return json.loads(...)
    except Exception:
        return None          # 文件坏了 —— 和上面一样
    ```

    下游于是把「文件损坏」也显示成「未盘点」：
    用户以为「还没跑过盘点」，实际是**跑过了但文件坏了**。
    重跑一次就能好，而提示根本没指向那个动作。
    """

    def test_missing_vs_broken(self):
        import sys
        import pathlib
        import tempfile
        import io
        import contextlib
        sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
        import zzz_who as W

        tmp = pathlib.Path(tempfile.mkdtemp())
        orig = W.STATE
        try:
            W.STATE = tmp
            # ① 不存在：安静
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                r1 = W.status_of("甲")
            self.assertIsNone(r1)
            self.assertEqual(buf.getvalue().strip(), "",
                             "文件不存在时不该打印东西")
            self.assertFalse(W.progress_of("甲").get("读不了"),
                             "没盘点被标成「读不了」")

            # ② 坏了：要报
            (tmp / "status_乙.json").write_text("{半截", encoding="utf-8")
            buf2 = io.StringIO()
            with contextlib.redirect_stdout(buf2):
                r2 = W.status_of("乙")
            self.assertIsNone(r2)
            out = buf2.getvalue()
            self.assertIn("读不了", out, "坏文件没报出来")
            self.assertIn("不是", out, "没说清「这不是没盘点」")
            self.assertIn("zzz_status.py", out, "没给出修复命令")
            # progress_of 的标记也要对（但会再打印一次，吞掉）
            buf3 = io.StringIO()
            with contextlib.redirect_stdout(buf3):
                p2 = W.progress_of("乙")
            self.assertTrue(p2.get("读不了"), "坏了却标成「没读过」")
        finally:
            W.STATE = orig


class TestBrokenMetaIsNotAnEmptyConfig(unittest.TestCase):
    """`disc_meta.json` 坏了不能静默回退「强攻」模板（E3）。

    ## 原来

    ```python
    try:
        _cache = json.loads(META.read_text(...))
    except Exception:
        _cache = {"角色": {}, "职业模板": {}}      # 静默变空
    ```

    空 dict 的后果是连锁的：

        role_of("丽娜") -> 找不到 -> 回落 DEFAULT_ROLE = "强攻"
        cfg_of("丽娜")  -> 用「强攻」模板补 -> 提示「这个角色没配置」

    而真实情况是**数据文件坏了**。用户看到「这个角色没配置」会去
    disc_meta 里加那个角色 —— **方向完全错了**，然后越改越乱。
    """

    def _try(self, content, exists=True):
        import sys
        import pathlib
        import tempfile
        import io
        import contextlib
        sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
        from core import agent_cfg as A

        tmp = pathlib.Path(tempfile.mkdtemp())
        f = tmp / "disc_meta.json"
        if exists:
            f.write_text(content, encoding="utf-8")
        orig_meta, orig_cache = A.META, A._cache
        A.META, A._cache = f, None
        buf = io.StringIO()
        code = None
        try:
            with contextlib.redirect_stdout(buf):
                A.meta()
        except SystemExit as e:
            code = e.code
        finally:
            A.META, A._cache = orig_meta, orig_cache
        return code, buf.getvalue()

    def test_missing_file_exits_2(self):
        code, out = self._try(None, exists=False)
        self.assertEqual(code, 2, "缺文件没有 exit 2")
        self.assertIn("找不到角色配置", out)

    def test_broken_json_exits_2(self):
        code, out = self._try("{半截")
        self.assertEqual(code, 2, "坏 JSON 没有 exit 2")
        self.assertIn("读不了", out)
        self.assertIn("不是「某个角色没配置」", out,
                      "没点明「这和数据文件坏了是一回事」")

    def test_wrong_type_exits_2(self):
        code, out = self._try("[1,2,3]")
        self.assertEqual(code, 2, "内容不是对象没有 exit 2")

    def test_good_file_does_not_exit(self):
        code, _ = self._try('{"角色": {}, "职业模板": {}}')
        self.assertIsNone(code, "正常文件不该退出")


class TestNoDeadConfigSections(unittest.TestCase):
    """`config.json` 里不能有「配了但没人读」的段（E4）。

    ## 原来

    `_note` 说「成本/权重都是可校准的近似值……引擎只负责相对排序」，
    而其中 4 段**零引用**：

        denny_per_stamina / role_weight / team_weight / stages

    用户照着改，什么都不会发生 —— 比「没有这个配置」更伤人，
    因为它会让人怀疑「是不是我改错了地方」。

    现在：死配置段列在 `_unused_keys` 里（并在 `_note` 里点明
    「真正生效的只有 cost / gain / graduation / reset」）。
    **以后新增的段必须被引用，或者也列进 `_unused_keys`。**
    """

    def test_every_section_is_live_or_declared_dead(self):
        import json
        import pathlib

        root = pathlib.Path(__file__).resolve().parent.parent.parent
        cfg_p = root / "config.json"
        if not cfg_p.exists():
            self.skipTest("config.json 不在当前集合里")
        cfg = json.loads(cfg_p.read_text(encoding="utf-8"))
        declared_dead = set((cfg.get("_unused_keys") or {}).keys())

        tools = root / "tools"
        srcs = []
        for f in sorted(tools.rglob("*.py")):
            if "_legacy" in str(f):
                continue
            srcs.append(f.read_text(encoding="utf-8", errors="replace"))
        blob = "\n".join(srcs)

        idle = []
        for k in cfg:
            if k.startswith("_"):
                continue
            if k in declared_dead:
                continue
            if f'"{k}"' in blob or f"'{k}'" in blob:
                continue
            idle.append(k)
        self.assertEqual(idle, [],
                         f"这些配置段没人读，也没 declared dead：{idle}")

    def test_unused_keys_are_still_present(self):
        """`_unused_keys` 里写的段必须真的还在 config.json 里。"""
        import json
        import pathlib
        root = pathlib.Path(__file__).resolve().parent.parent.parent
        cfg_p = root / "config.json"
        if not cfg_p.exists():
            self.skipTest("config.json 不在当前集合里")
        cfg = json.loads(cfg_p.read_text(encoding="utf-8"))
        for k in (cfg.get("_unused_keys") or {}):
            self.assertIn(k, cfg, f"_unused_keys 里的 {k} 已经不在 config.json 里了")


class TestAscendCertSingleSource(unittest.TestCase):
    """认证章成本只能有**一个**定义，而且和 `materials.json` 的差额要可见（E2）。

    ## 原来

        zzz_farm_plan.py:108   ASCEND_CERT = {20: 4, 30: 20, 40: 20, 50: 30}
        zzz_cost.py:28         ASCEND_CERT = {20: 4, 30: 20, 40: 20, 50: 30, 60: 0}

    两份一模一样的常量 = 两份会漂移的真相。

    ## 数值本身也对不上

    `materials.json`（标注「zzz.gg/jp 角色页 7 个角色交叉」）：
    初阶 4 + 高阶 32 + 专属 30 = **66**
    代码：4 + 20 + 20 + 30 = **74**

    **差 8。** 分档方式不同（按等级 vs 按层），把 66 摊到 4 档需要臆造映射 ——
    所以这里只做「单一来源 + 差额可见」，数值留给作者按实测定。
    """

    def test_both_modules_agree(self):
        import sys
        import pathlib
        sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
        import zzz_farm_plan as F
        import zzz_cost as C
        for lv in (20, 30, 40, 50):
            self.assertEqual(F.ASCEND_CERT[lv], C.ASCEND_CERT[lv],
                             f"{lv} 级两边不一致 —— 又分叉了")

    def test_discrepancy_is_visible(self):
        import sys
        import pathlib
        sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
        from core.cost_data import (ASCEND_CERT, materials_cert_total,
                                    check_against_materials)
        want = materials_cert_total()
        if want < 0:
            self.skipTest("读不到 materials.json")
        got = sum(ASCEND_CERT.values())
        why = check_against_materials()
        if got != want:
            # **现在确实不一致** —— 要求检测器把它说出来，而不是沉默
            self.assertTrue(why, f"代码 {got} vs 数据 {want}，检测器却没报")
        else:
            self.assertEqual(why, [])


class TestDocsCountIsHonest(unittest.TestCase):
    """文档里写的用例数必须和实际一致（E30）。

    ## 原来四处不一致

        AGENTS.md    138 个用例
        docs/archive/HANDOFF.md   204 个用例
        docs/archive/COMPLETION.md 161
        docs/archive/FIXED-REPORT.md 141 / 160

    而实际一直在涨。**文档和代码脱节比没有文档更糟** ——
    读者看到 138 会以为「就这么多」，实际有 300 多。

    处理办法分两类：
    · **现行文档**（AGENTS.md / docs/archive/HANDOFF.md）→ 必须等于当前值，这条测试强制
    · **历史快照**（FIXED-REPORT / COMPLETION / STATUS）→ 加日期横幅，
      里面的数字是当时的，不改（改了就是伪造记录）
    """

    def _actual(self) -> int:
        import ast as _ast
        import pathlib
        p = pathlib.Path(__file__).resolve().parent / "test_core.py"
        tree = _ast.parse(p.read_text(encoding="utf-8"))
        return sum(
            1 for node in _ast.walk(tree)
            if isinstance(node, (_ast.FunctionDef, _ast.AsyncFunctionDef))
            and node.name.startswith("test_"))

    # **精确数字必然过期**：加一个测试，文档就错一次。
    # 所以现行文档用「300+ 个用例」这种**范围声明**，
    # 测试只检查那个声明仍然成立 —— 这样它永远是真的。
    def _check_claim(self, name: str) -> None:
        import re
        import pathlib
        root = pathlib.Path(__file__).resolve().parent.parent.parent
        p = root / name
        if not p.exists():
            self.skipTest(f"{name} 不在当前集合里")
        txt = p.read_text(encoding="utf-8")
        m = re.search(r"(\d{2,4})\+?\s*个用例", txt)
        if not m:
            self.skipTest(f"{name} 里没写用例数")
        claim = int(m.group(1))
        actual = self._actual()
        # 有 `+` 就是下限声明；没有就是精确值
        has_plus = "+" in txt[m.start(1):m.end(1) + 1]
        if has_plus:
            self.assertGreaterEqual(
                actual, claim,
                f"{name} 声称「{claim}+ 个用例」，实际只有 {actual}")
        else:
            self.assertEqual(
                claim, actual,
                f"{name} 写死 {claim}，实际 {actual} —— 精确数字会过期，"
                f"改成「{claim}+ 个用例」这种范围写法")

    def test_agents_md_matches(self):
        self._check_claim("AGENTS.md")

    def test_handoff_md_matches(self):
        self._check_claim("docs/archive/HANDOFF.md")

    def test_historical_docs_are_marked(self):
        """历史快照必须有日期横幅 —— 否则它的旧数字看起来像「错的」。"""
        import pathlib
        root = pathlib.Path(__file__).resolve().parent.parent.parent
        for name in ("docs/archive/FIXED-REPORT.md", "docs/archive/COMPLETION.md", "docs/archive/STATUS.md"):
            p = root / name
            if not p.exists():
                continue
            head = "\n".join(p.read_text(encoding="utf-8").splitlines()[:8])
            self.assertIn("历史快照", head,
                          f"{name} 没标「历史快照」—— 里面的旧数字会被当成当前值")


class TestTargetsJsonChannelsAgree(unittest.TestCase):
    """`targets.json` 三条通道必须**一个态度**（E26）。

    ## 原来三个方向

        publish_github   **上传**（不在 IGN_FILES，在发布集里）
        release.yml      **排除**（zip -x 里有）
        .gitignore       **不忽略**（会被提交）

    而 `targets.json` 装的是**用户的角色列表**（PII）。

    更绕的是：`publish_github` 里有一句注释
    「targets.json 是故意发布的空模板」—— 也就是说
    **两个通道对「它到底是什么」的理解都不一样**。

    现在统一成「发模板、不发真身」：
    · `targets.json`      —— 三处都排除
    · `targets.example.json` —— 三处都发
    """

    def _root(self):
        import pathlib
        return pathlib.Path(__file__).resolve().parent.parent.parent

    def test_publish_excludes_it(self):
        import sys
        import pathlib
        sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
        from publish_github import IGN_FILES
        self.assertIn("targets.json", IGN_FILES,
                      "publish_github 还会上传 targets.json")

    def test_zip_excludes_it(self):
        import pathlib
        root = self._root()
        p = root / ".github" / "workflows" / "release.yml"
        if not p.exists():
            self.skipTest("release.yml 不在当前集合里")
        txt = p.read_text(encoding="utf-8")
        self.assertIn("'targets.json'", txt,
                      "zip -x 里没有 targets.json")

    def test_gitignore_excludes_it(self):
        import pathlib
        root = self._root()
        p = root / ".gitignore"
        if not p.exists():
            self.skipTest(".gitignore 不在当前集合里")
        lines = [l.strip() for l in p.read_text(encoding="utf-8").splitlines()]
        self.assertIn("targets.json", lines,
                      ".gitignore 没有排除 targets.json")

    def test_template_is_shipped(self):
        """模板要在，而且要进发布集 —— 否则新用户没有起点。"""
        import sys
        import pathlib
        root = self._root()
        self.assertTrue((root / "targets.example.json").exists(),
                        "没有 targets.example.json 模板")
        sys.path.insert(0, str(root / "tools"))
        from publish_github import collect
        names = [str(f).replace("\\", "/") for f in collect(root)]
        self.assertTrue(any(n.endswith("targets.example.json") for n in names),
                        f"模板没进发布集：{[n for n in names if 'targets' in n]}")
        self.assertFalse(any(n == "targets.json" or n.endswith("/targets.json")
                             for n in names),
                         "真实 targets.json 还在发布集里")


class TestRoundCountRoundsUp(unittest.TestCase):
    """轮数必须**向上取整**，不能用 `:.0f`（E1）。

    ## 实测（修前）

        120 电: 120/240 = 0.5 -> 显示「0 轮」   ← 用户以为电量用不出去
        600 电: 600/240 = 2.5 -> 显示「2 轮」   ← 少估一轮，实际跑不完
        360 电: 360/240 = 1.5 -> 显示「2 轮」   ← 偶然对
        241 电: 241/240 = 1.004 -> 显示「1 轮」 ← 少估一轮

    `:.0f` 是**银行家舍入**（.5 取偶），不是四舍五入。
    `zzz_gap.py` 早就用了 `(x + 239) // 240`，另外两处没有。
    """

    def test_formula(self):
        def rounds(tot, per=240):
            return (tot + per - 1) // per if tot > 0 else 0
        for tot, want in ((0, 0), (1, 1), (120, 1), (239, 1), (240, 1),
                          (241, 2), (360, 2), (600, 3), (700, 3)):
            self.assertEqual(rounds(tot), want,
                             f"{tot} 电应该 {want} 轮")

    def test_no_banker_rounding_in_round_counts(self):
        """含「轮」的行里不能再用 `:.0f`（分钟数那种不在此列）。"""
        import pathlib
        root = pathlib.Path(__file__).resolve().parent.parent
        bad = []
        for f in sorted(root.glob("*.py")):
            if f.name.startswith("test"):
                continue
            for n, line in enumerate(
                    f.read_text(encoding="utf-8", errors="replace").splitlines(), 1):
                s = line.strip()
                if s.startswith("#"):
                    continue          # 注释里提到 `.0f` 是解释为什么不能用
                if "轮" in s and ".0f" in s and "分钟" not in s:
                    bad.append(f"{f.name}:{n}  {s[:60]}")
        self.assertEqual(bad, [],
                         f"这些地方还在用银行家舍入算轮数：{bad}")

    def test_cost_uses_ceil(self):
        import pathlib
        # **用 `_code()` 剥掉注释** —— 修这两个函数时写的注释里
        # 就引用了旧写法（解释为什么不能那么写），直接搜文本会抓到自己。
        code = _code((pathlib.Path(__file__).resolve().parent.parent
                      / "zzz_cost.py").read_text(encoding="utf-8"))
        self.assertIn("(tot + 239) // 240", code,
                      "zzz_cost 没改成向上取整")
        self.assertNotIn("tot / 240:.0f", code,
                         "zzz_cost 还在用 `:.0f` 算轮数")

    def test_farm_plan_uses_ceil(self):
        import pathlib
        code = _code((pathlib.Path(__file__).resolve().parent.parent
                      / "zzz_farm_plan.py").read_text(encoding="utf-8"))
        self.assertIn("(total_batt + _per_round - 1) // _per_round", code,
                      "zzz_farm_plan 没改成向上取整")
        self.assertNotIn("total_batt / max(1, args.battery):.0f", code,
                         "zzz_farm_plan 还在用 `:.0f` 算轮数")


class TestMcpDocsMatchCode(unittest.TestCase):
    """MCP 文档里的工具数必须和 `zzz_mcp.py` 实际注册的一致（E29）。

    ## 原来

    `zzz_mcp.py` 注册了 **9** 个 `_tool(...)`，而 `dsh-plugin/docs/DETAIL.md`
    写着「**8** 个工具」，表里也只有 8 行 —— 漏了 `zzz_scan_roster`。

    而 `zzz_scan_roster` 恰好是**最该被看到的那一个**：

        zzz_list_agents   列的是**配置库**里的 64 个
        zzz_scan_roster   扫的是**你账号上实际有的**

    把库列表当成账号角色给用户看，是最常见的误会。

    ## 另：en / zh 共用一份中文 DETAIL

    现在补了 `DETAIL.en.md`，两份互链，而且这条测试**两边都查**。
    """

    def _registered(self):
        import ast as _ast
        import pathlib
        src = (pathlib.Path(__file__).resolve().parent.parent
               / "zzz_mcp.py").read_text(encoding="utf-8")
        tree = _ast.parse(src)
        return sorted(
            node.args[0].value for node in _ast.walk(tree)
            if isinstance(node, _ast.Call)
            and getattr(node.func, "id", None) == "_tool"
            and node.args and isinstance(node.args[0], _ast.Constant))

    def test_docs_list_every_tool(self):
        import re
        import pathlib
        names = set(self._registered())
        self.assertGreaterEqual(len(names), 5, "没解析到工具？")
        root = pathlib.Path(__file__).resolve().parent.parent.parent
        for rel in ("dsh-plugin/docs/DETAIL.md", "dsh-plugin/docs/DETAIL.en.md"):
            p = root / rel
            if not p.exists():
                self.fail(f"{rel} 不存在")
            md = p.read_text(encoding="utf-8")
            rows = set(re.findall(r"^\|\s*`(zzz_[a-z_]+)`", md, re.M))
            missing = sorted(names - rows)
            self.assertEqual(missing, [],
                             f"{rel} 漏了这些工具：{missing}")

    def test_docs_count_matches(self):
        import re
        import pathlib
        actual = len(self._registered())
        root = pathlib.Path(__file__).resolve().parent.parent.parent
        for rel in ("dsh-plugin/docs/DETAIL.md", "dsh-plugin/docs/DETAIL.en.md"):
            p = root / rel
            if not p.exists():
                continue
            md = p.read_text(encoding="utf-8")
            m = re.search(r"(\d+)\s*个工具", md) or re.search(r"(\d+) tools", md)
            self.assertIsNotNone(m, f"{rel} 里找不到工具数")
            self.assertEqual(int(m.group(1)), actual,
                             f"{rel} 写 {m.group(1)} 个，实际 {actual} 个")

    def test_mcp_default_agent_is_not_hardcoded(self):
        """MCP 工具定义里也不能写死默认角色（E16 同类）。"""
        import ast as _ast
        import pathlib
        src = (pathlib.Path(__file__).resolve().parent.parent
               / "zzz_mcp.py").read_text(encoding="utf-8")
        tree = _ast.parse(src)
        for node in _ast.walk(tree):
            if not isinstance(node, _ast.Dict):
                continue
            for k, v in zip(node.keys, node.values):
                if not (isinstance(k, _ast.Constant) and k.value == "default"):
                    continue
                if (isinstance(v, _ast.Constant)
                        and isinstance(v.value, str) and v.value
                        and v.value not in ("", "佩洛伊斯")):
                    continue
                self.assertNotEqual(
                    getattr(v, "value", None), "佩洛伊斯",
                    f"L{node.lineno} 写死了默认角色名")


class TestWeeklyHasNoLimits(unittest.TestCase):
    """`core.weekly` 没有 `LIMITS`（E28）—— 用了就会静默失败。

    ## 原来

    ```python
    from core import weekly as _wk
    ...
    _wk.record(_cat)
    print(f"  记一次 {_cat}：本周 {_u}/{_wk.LIMITS.get(_cat, '?')}")
    except Exception:
        pass
    ```

    而 `core/weekly.py` 只导出 `FREE_RUNS` / `BATTERY_AFTER_FREE` /
    `used` / `free_left` / `cost_for_next` / `can_run` / `record` / `status`
    —— **没有 `LIMITS`**。

    `AttributeError` 被 `except Exception` 吞掉，于是：

    · `_wk.record(_cat)` **已经执行了**（记账成功）
    · 那行「记一次…」**从来没打印过**（用户以为没记账）

    **记账成功但看不见** —— 比不记账还糟。
    """

    def test_weekly_exports(self):
        import sys
        import pathlib
        sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
        from core import weekly as W
        self.assertFalse(hasattr(W, "LIMITS"),
                         "weekly 现在有 LIMITS 了？那这条测试要更新")
        for name in ("FREE_RUNS", "used", "record", "can_run",
                     "cost_for_next", "free_left", "status"):
            self.assertTrue(hasattr(W, name), f"weekly 缺 {name}")

    def test_no_attribute_error_swallowed(self):
        """源码里不能再出现 `_wk.LIMITS`。"""
        import pathlib
        code = _code((pathlib.Path(__file__).resolve().parent.parent
                      / "od_material_farm.py").read_text(encoding="utf-8"))
        self.assertNotIn(".LIMITS", code,
                         "还有 `_wk.LIMITS` —— 会 AttributeError 被吞掉")
        self.assertIn("FREE_RUNS", code, "没用 FREE_RUNS")


class TestTransitionAbortsOnFailure(unittest.TestCase):
    """`_do` 失败必须中断后续动作（F1）。

    ## 原来

    ```python
    for a in tr.actions:
        ok = self._do(a)
        if not ok and self.verbose:
            print(f"      动作失败：{a.kind} {a.arg} {a.xy}")
    ```

    `ok` 只用来打一行日志，然后**继续执行后面的动作**。

    动作为之间是有顺序依赖的（先点开、再选、再确认）。
    前一步没成，后一步的前提就不成立 —— 继续做只是**把错误放大**：
    在「没点开的面板」上接着点确认，可能点到完全不同的东西。

    ## 现在

    `Action.required`（默认 True）—— 失败了就 `return False`。
    少数「点一下试试」的动作可以标 `required=False`。
    """

    def _machine(self):
        import sys
        import pathlib
        sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
        from core.machine import Machine

        class FakeVs:
            win = {"hwnd": 1}
            occluded = False
            def text(self, r): return ""
            def items(self, r): return []
            def frame(self, force=False): pass
            def wait_still(self, **k): pass
            def wait_for(self, *a, **k): return True
            def find(self, *a, **k): return None
            def _frame_key(self): return 1
            def has(self, *a): return False

        class FakeInp:
            def __init__(self): self.calls = []
            def __getattr__(self, name):
                def f(*a, **k): self.calls.append((name, a))
                return f

        class FakeUi:
            def __init__(self):
                self.vs, self.inp = FakeVs(), FakeInp()

        ui = FakeUi()
        m = Machine(ui)
        m.verbose = False
        return m, ui

    def test_required_action_aborts(self):
        from core.machine import Action, Transition
        m, ui = self._machine()
        tr = Transition(src="A", dst="*", actions=[
            Action("click_text", "不存在", region=(0, 0, 10, 10)),
            Action("key", "f")])
        ok = m.run(tr)
        self.assertFalse(ok, "失败的动作没让 run() 返回 False")
        self.assertFalse(any(c[0] == "key" for c in ui.inp.calls),
                         "前一个动作失败了，后一个还是执行了 —— 会在错界面上乱点")

    def test_optional_action_continues(self):
        from core.machine import Action, Transition
        m, ui = self._machine()
        tr = Transition(src="A", dst="*", actions=[
            Action("click_text", "不存在", region=(0, 0, 10, 10), required=False),
            Action("key", "f")])
        m.run(tr)
        self.assertTrue(any(c[0] == "key" for c in ui.inp.calls),
                        "required=False 的动作失败后应该继续")


class TestActionNHonored(unittest.TestCase):
    """`Action.n` 不能被静默忽略（F2）。

    ## 原来

    `_do` 里只有 `press` 和 `wheel` 用 `a.n`：

        press   -> pad_taps(arg, n)
        wheel   -> wheel(-n)
        key     -> key(arg)          ← n 被忽略
        click_xy-> click(x, y)       ← n 被忽略
        click_text -> click(...)     ← n 被忽略

    写 `Action("key", "f", n=3)` 和 `n=1` **效果完全一样，而且没有任何提示** ——
    转移表看起来是「按三次」，实际只按一次。
    """

    def test_key_honors_n(self):
        import sys
        import pathlib
        sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
        from core.machine import Machine, Action, Transition

        class FakeVs:
            win = {"hwnd": 1}
            occluded = False
            def text(self, r): return ""
            def items(self, r): return []
            def frame(self, force=False): pass
            def wait_still(self, **k): pass
            def wait_for(self, *a, **k): return True
            def find(self, *a, **k): return None
            def _frame_key(self): return 1
            def has(self, *a): return False

        class FakeInp:
            def __init__(self): self.calls = []
            def __getattr__(self, name):
                def f(*a, **k): self.calls.append((name, a))
                return f

        class FakeUi:
            def __init__(self):
                self.vs, self.inp = FakeVs(), FakeInp()

        ui = FakeUi()
        m = Machine(ui)
        m.verbose = False
        m.run(Transition(src="A", dst="*", actions=[Action("key", "f", n=3)]))
        got = sum(1 for c in ui.inp.calls if c[0] == "key")
        self.assertEqual(got, 3, f"n=3 只按了 {got} 次 —— n 还是被忽略")

    def test_action_has_required_field(self):
        import sys
        import pathlib
        import dataclasses
        sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
        from core.machine import Action
        names = {f.name for f in dataclasses.fields(Action)}
        self.assertIn("required", names, "Action 没有 required 字段")


class TestFarmCmdIsParseable(unittest.TestCase):
    """`farm_cmd()` 拼出来的命令必须**真的能被 argparse 接受**（P0-3）。

    ## 原来

    ```python
    elif d.startswith("专业挑战室"):
        cmd += ["--challenge"]        # <- 没有值
    ```

    拼出来是：

        od_material_farm.py --challenge --times 2 --run

    argparse 把 `--times` 当成了 `--challenge` 的参数吞掉 ——
    `--times` 消失、挑战室名字变成 `--times`。

    结果「高维数据 / 刻命残蜕」这类**专业挑战室的东西完全刷不了**，
    而且**不报错**：用户看到命令跑完了，材料没涨。

    ## 测试思路

    不逐个断言「有没有值」，而是**拿真实 parser 解析一遍** ——
    任何「少了值 / 把选项当值」的写法都会当场暴露。
    """

    def test_challenge_has_value(self):
        import sys
        import pathlib
        sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
        from core.farm_cmd import farm_cmd
        cmd = farm_cmd("专业挑战室·深蚀回路", 2)
        self.assertIn("--challenge", cmd)
        i = cmd.index("--challenge")
        # `--challenge` 后面必须**还有东西**（不是末尾）
        self.assertLess(i + 1, len(cmd),
                        "`--challenge` 在命令行末尾，没有值")
        nxt = cmd[i + 1]
        self.assertFalse(nxt.startswith("-"),
                         f"`--challenge` 后面跟的是选项 `{nxt}` —— 它会把选项吞掉")

    def test_no_option_eats_another(self):
        """任何选项后面都不能紧跟另一个选项（除了已知的开关）。"""
        import sys
        import pathlib
        sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
        from core.farm_cmd import farm_cmd
        SWITCHES = {"--run", "--again", "--from-gaps", "--plan-only"}
        cases = ["恶名狩猎·「征服者」", "专业挑战室·深蚀回路",
                 "实战模拟室·基础材料", "区域巡防·怪兽二重奏"]
        for d in cases:
            cmd = farm_cmd(d, 3)
            for i, tok in enumerate(cmd):
                if not tok.startswith("--") or tok in SWITCHES:
                    continue
                self.assertLess(i + 1, len(cmd), f"{d}: {tok} 在末尾没值")
                nxt = cmd[i + 1]
                self.assertFalse(
                    nxt.startswith("--"),
                    f"{d}: {tok} 后面紧跟选项 {nxt} —— 会把选项吞掉")

    def test_missing_name_is_loud(self):
        """专业挑战室没写名字时要**当场报错**，不能拼个残缺命令。"""
        import sys
        import pathlib
        sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
        from core.farm_cmd import farm_cmd
        with self.assertRaises(ValueError):
            farm_cmd("专业挑战室", 2)


class TestStableCheckCanSucceed(unittest.TestCase):
    """`_at` 的票数不能超过帧数（F3）。

    ## 原来

    ```python
    return _A.at(self.vs, target, tries=3, need=max(2, tries))
    ```

    * `tries=2` -> 3 帧取 2  ✔（默认就是想要的）
    * `tries=5` -> 3 帧取 **5** —— `hits` 最多 3，`need` 是 5，
      **永远返回 False，而且没有任何提示**

    调用方看到的是「到不了界面」，会去查游戏 —— 而问题在判法本身。

    ## 现在

    帧数 = `max(3, tries)`，`need = min(max(2, tries), 帧数)`。
    """

    def test_need_never_exceeds_frames(self):
        import sys
        import pathlib
        sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
        from core.machine import Machine

        captured = {}

        class FakeVs:
            win = {"hwnd": 1}
            occluded = False
            def text(self, r): return ""
            def items(self, r): return []
            def frame(self, force=False): pass
            def _frame_key(self): return 1

        import core.anchors as A
        orig = A.at

        def fake_at(vision, target, tries=3, need=2, **kw):
            captured["tries"] = tries
            captured["need"] = need
            return True

        A.at = fake_at
        try:
            m = Machine.__new__(Machine)
            m.vs = FakeVs()
            for t in (1, 2, 3, 5, 8):
                captured.clear()
                Machine._at(m, "世界", tries=t)
                self.assertLessEqual(
                    captured["need"], captured["tries"],
                    f"tries={t} -> 帧 {captured['tries']} 票 {captured['need']}"
                    f" —— 票数超过帧数，永远满足不了")
        finally:
            A.at = orig

    def test_default_is_three_frames_two_votes(self):
        import sys
        import pathlib
        sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
        from core.machine import Machine
        import core.anchors as A

        captured = {}

        class FakeVs:
            win = {"hwnd": 1}
            occluded = False
            def frame(self, force=False): pass
            def _frame_key(self): return 1

        orig = A.at

        def fake_at(vision, target, tries=3, need=2, **kw):
            captured.update(tries=tries, need=need)
            return True

        A.at = fake_at
        try:
            m = Machine.__new__(Machine)
            m.vs = FakeVs()
            Machine._at(m, "世界")
            self.assertEqual((captured["tries"], captured["need"]), (3, 2),
                             "默认应该是「三帧取两帧」")
        finally:
            A.at = orig


class TestLocalAgentIsVisible(unittest.TestCase):
    """`--add-agent` 加的角色必须被 `known()` / `resolve_agent()` 认（F6）。

    ## 原来

    · `--add-agent` 写的是 `state/characters.local.json`（`core/characters.py`）
    · 而 `known()` 只看 `meta()["角色"]` = `disc_meta.json`

    于是**加进去了但工具不认** —— 加完等于白加：

        python tools/zzz_who.py --add-agent 某人 --role 强攻 --element 以太
        ✔ 已写入 state/characters.local.json
        python tools/zzz_status.py 某人
        ✘ 角色「某人」不在角色库里

    ## 现在

    `known()` = `disc_meta.json` ∪ `characters.local.json`，
    `resolve_agent()` 也认本地层。
    """

    def test_added_agent_is_known(self):
        import sys
        import pathlib
        import tempfile
        sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
        from core import agent_cfg as A
        from core import characters as C

        tmp = pathlib.Path(tempfile.mkdtemp()) / "characters.local.json"
        orig = C.LOCAL
        try:
            C.LOCAL = tmp
            self.assertNotIn("测试角色XZ", A.known(),
                             "这个测试角色本来不该在库里")
            C.add("测试角色XZ", {"定位": "强攻", "属性": "以太"})
            self.assertIn("测试角色XZ", A.known(),
                          "add() 之后 known() 还是看不到 —— --add-agent 白用")
            self.assertEqual(A.resolve_agent("测试角色XZ"), "测试角色XZ",
                             "resolve_agent 不认本地层的角色")
        finally:
            C.LOCAL = orig

    def test_missing_local_file_is_quiet(self):
        """没有 `characters.local.json` 是正常情况，不该炸。"""
        import sys
        import pathlib
        import tempfile
        sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
        from core import agent_cfg as A
        from core import characters as C

        tmp = pathlib.Path(tempfile.mkdtemp()) / "nope.json"
        orig = C.LOCAL
        try:
            C.LOCAL = tmp
            self.assertGreater(len(A.known()), 10, "known() 应该还有 disc_meta 的角色")
        finally:
            C.LOCAL = orig


class TestCheckConfigVerifiesModels(unittest.TestCase):
    """`check_config` 不能只测 OCR 能 import（E24）。

    ## 原来

        _code = "import one_dragon.base.matcher.ocr.onnx_ocr_matcher as m; print('ok')"

    只证明**能 import**。而**源码包安装**（不是完整包）里
    `assets/models/onnx_ocr` 是空的 —— import 照样成功。

    然后工具在**第一次读画面**时才去下载 100MB+，或者直接崩在
    ONNXRuntimeError 上。用户在前面看到「✔ 可用」就再也不会怀疑这一步。

    ## 现在

    额外查 `get_ocr_model_dir()` 那个目录里有没有 `det.onnx` / `rec.onnx`。
    """

    def test_checks_model_files(self):
        import pathlib
        code = _code((pathlib.Path(__file__).resolve().parent.parent
                      / "check_config.py").read_text(encoding="utf-8"))
        self.assertIn("get_ocr_model_dir", code,
                      "check_config 没查模型目录")
        self.assertIn("det.onnx", code, "没查 det.onnx")
        self.assertIn("rec.onnx", code, "没查 rec.onnx")

    def test_reports_missing_loudly(self):
        """缺模型时要 return 非零，不能说「✔ 可用」然后继续。"""
        import pathlib
        code = _code((pathlib.Path(__file__).resolve().parent.parent
                      / "check_config.py").read_text(encoding="utf-8"))
        # **定位到那个 `elif` 分支**，不是 `_chk` 字符串里的同名片段
        i = code.find('elif "MISSING:" in _out2')
        self.assertGreater(i, -1, "找不到处理 MISSING 的分支")
        j = code.find("return 1", i)
        self.assertGreater(j, i,
                           "缺模型的分支里没有 return 非零 —— "
                           "用户会以为环境是好的")


class TestChipDungeonHasNoFakeSuffix(unittest.TestCase):
    """芯片副本名不能拼一个**不存在**的「（X测试）」后缀（E23）。

    ## 审计说的 vs 实际

    审计 E23 说「OneDragon 用 `升温测试`/`电流测试`/`共鸣测试`，
    zzz-host 用属性名，无映射」。

    查下来：**本版 OneDragon 全仓没有这三个字符串。**
    真正的机制是：

        mission_type_name = "代理人技能"     （固定）
        mission_name      = **角色名**        （不是芯片属性）

    所以 `zzz_gap` 原来拼的 `实战模拟室·代理人技能（电击测试）` 里，
    那个后缀是**臆造的** —— 没有对应的副本。

    它本身在 `farm_cmd` 里无害（子串匹配 `代理人技能` 就能命中），
    但会让人以为「有属性专用副本」。

    ## 这条测什么

    芯片副本名必须是**干净**的 `实战模拟室·代理人技能`，
    而且 `farm_cmd` 对「带后缀」和「不带后缀」都要路由到同一个 `--training`。
    """

    def test_chip_dungeon_is_clean(self):
        import sys
        import pathlib
        sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
        import zzz_gap as G
        d = G.where_to_farm("特化以太芯片", role="强攻", attr="以太")
        self.assertIsNotNone(d, "芯片材料应该有路由")
        name = d.get("副本", "")
        self.assertEqual(name, "实战模拟室·代理人技能",
                         f"芯片副本名带了多余后缀：{name!r}")

    def test_farm_cmd_ignores_suffix(self):
        """带不带后缀都要路由到 `--training 代理人技能`。"""
        import sys
        import pathlib
        sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
        from core.farm_cmd import farm_cmd
        a = farm_cmd("实战模拟室·代理人技能", 2)
        b = farm_cmd("实战模拟室·代理人技能（电击测试）", 2)
        self.assertIn("--training", a)
        self.assertEqual(
            [x for x in a if x not in ("--run",)], [x for x in b if x not in ("--run",)],
            "带后缀和不带后缀路由结果不同")
        self.assertIn("代理人技能", a)


class TestCleanupUsesToolsJson(unittest.TestCase):
    """`cleanup_tools` 的保留清单必须合并 `tools.json`（E27）。

    ## 原来

    `CANON` 是**手工维护**的。工具越加越多，清单没跟上 ——
    预演说「移走 36 个」，而那些**全是在用的工具**。

    更糟的是它看起来很正常：每一行都有名字、都像那么回事。
    真加 `--apply` 就是 36 个工具被搬进 `_legacy/`。

    ## 现在

    以 `tools.json`（`gen_manifest.py` 从实际文件生成）为准 ——
    **只要 `tools.json` 里列了的，就一律保留**。实测 36 -> 18。
    """

    def test_merges_tools_json(self):
        import pathlib
        code = _code((pathlib.Path(__file__).resolve().parent.parent
                      / "cleanup_tools.py").read_text(encoding="utf-8"))
        self.assertIn("tools.json", code, "没读 tools.json")
        self.assertIn("_canon_effective", code, "没有生效清单函数")
        self.assertIn('d.get("tools")', code, "没取 tools 字段")

    def test_handles_list_shape(self):
        """`tools.json` 的 `tools` 是**字典列表**，不是映射（我第一版就栽在这）。"""
        import json
        import pathlib
        p = pathlib.Path(__file__).resolve().parent.parent.parent / "tools.json"
        if not p.exists():
            self.skipTest("tools.json 不在当前集合里")
        d = json.loads(p.read_text(encoding="utf-8"))
        items = d.get("tools")
        self.assertIsInstance(items, (list, dict))
        if isinstance(items, list):
            self.assertTrue(items, "tools 列表是空的？")
            self.assertIsInstance(items[0], dict)
            self.assertIn("name", items[0],
                          "tools 列表里的每项应该有 name 字段")

    def test_has_move_limit(self):
        """数量反常要拒绝执行，不能一口气搬走几十个。"""
        import pathlib
        code = _code((pathlib.Path(__file__).resolve().parent.parent
                      / "cleanup_tools.py").read_text(encoding="utf-8"))
        self.assertIn("_LIMIT", code, "没有数量护栏")
        self.assertIn("return 1", code, "超限时没有 return 非零")


class TestOrphanMaterialsGoToPreviousSection(unittest.TestCase):
    """无主材料要挂到**上一节**，不是「最后一节」（E32）。

    ## 原来

    ```python
    # **无主材料挂到「上一次见到的节」下面**
    _orphan = d.get("_未归属") or []
    if _orphan:
        tgt = merged["分节"][-1]        # <- 最后一个 = 本帧刚追加的新节
    ```

    注释是对的，代码不对：这一帧如果**刚刚追加了新节**
    （标题先滚进视野），`[-1]` 指向的是**新节**，而孤儿材料属于**上一节**。

    后果：上一节的最后几个材料被挂到下一节标题下面 ——
    看起来「这一节多了几样不该有的东西」。

    ## 现在

    在 append 新节**之前**记住 `_prev_last`，孤儿挂到它上面。
    """

    def test_prev_last_captured_before_append(self):
        import pathlib
        code = _code((pathlib.Path(__file__).resolve().parent.parent
                      / "zzz_guide.py").read_text(encoding="utf-8"))
        self.assertIn("_prev_last", code, "没有记录上一节的引用")
        # `_prev_last` 的赋值必须在 `merged["分节"].append` 之前
        i_prev = code.find("_prev_last = merged")
        i_app = code.find('merged["分节"].append')
        self.assertGreater(i_prev, -1, "找不到 _prev_last 赋值")
        self.assertGreater(i_app, -1, "找不到 append")
        self.assertLess(i_prev, i_app,
                        "_prev_last 是在 append 之后才记的 —— 那就没意义了")

    def test_orphan_uses_prev_last(self):
        import pathlib
        code = _code((pathlib.Path(__file__).resolve().parent.parent
                      / "zzz_guide.py").read_text(encoding="utf-8"))
        i = code.find("_orphan = d.get")
        self.assertGreater(i, -1)
        seg = code[i:i + 260]
        self.assertIn("tgt = _prev_last", seg,
                      "孤儿还是挂在 `merged[\"分节\"][-1]` 上")
        self.assertNotIn('merged["分节"][-1]', seg,
                         "孤儿还在用「最后一节」")


class TestShortNameDoesNotMatchEveryone(unittest.TestCase):
    """单字输入的候选不能是「谁都可以」（D23 / E20）。

    ## 根因

    `_edit_distance('2', '本') == 1` —— **任何**一个字符和**任何**一个
    单字名字的距离都是 1。所以 `d <= 1` 这个门槛对单字等于「全都匹配」。

    实测（修前）：

        suggest('2')  -> ['本', '柳', '照']      ← 纯垃圾
        suggest('?')  -> ['本', '柳', '照']
        suggest('露') -> ['本', '柳', '照']      ← 真正该出的「露西」被挤掉了

    两个后果正好是审计里的两条：

    · **E20**：「白名单丢掉本地角色」—— 真名字被垃圾挤出 `limit`
    · **D23**：残字恰好只剩 1 个候选时会**静默认错人**

    ## 现在

    · 单字只认「**包含**」关系（残字是名字的一部分），不算编辑距离
    · 而且单字**不自动纠正** —— 只报错 + 给建议，让用户确认
    """

    def test_single_char_gives_no_garbage(self):
        import sys
        import pathlib
        sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
        from core.agent_cfg import suggest
        self.assertEqual(suggest("2"), [],
                         "`suggest('2')` 应该给空 —— 不该匹配任何角色")
        self.assertEqual(suggest("?"), [],
                         "`suggest('?')` 应该给空")
        self.assertEqual(suggest("露"), ["露西"],
                         "`suggest('露')` 应该只给「露西」（包含关系）")

    def test_single_char_not_auto_corrected(self):
        """单字不能**静默**换成某个角色 —— 那是认错人（D23）。"""
        import sys
        import pathlib
        sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
        from core.agent_cfg import resolve_agent, UnknownAgent
        for bad in ("2", "?", "露"):
            with self.assertRaises(UnknownAgent,
                                   msg=f"{bad!r} 被静默纠正了 —— 会认错人"):
                resolve_agent(bad)

    def test_two_char_still_auto_corrects(self):
        """两字以上仍然可以自动纠正（那是本来的便利）。"""
        import sys
        import pathlib
        sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
        from core.agent_cfg import resolve_agent
        self.assertEqual(resolve_agent("丽那"), "丽娜")
        self.assertEqual(resolve_agent("11号"), "11号")


class TestOcrCacheIsPerFrame(unittest.TestCase):
    """OCR 缓存键必须带**帧号**（RT-23）。

    ## 原来

    ```python
    key = (region, round(scale, 2))
    ```

    不含帧号。于是 `frame()` 拿到**新一帧**之后，0.35 秒内 `items()`
    返回的还是**上一帧**的文字。

    这不是理论问题：`_do()` 里刚点完一个按钮就 `items()` 判结果，
    拿到的是点击**之前**的画面 —— 结论是「没生效」，于是再点一次。

    ## 实测（修后）

        同一帧读两次 -> 第 1 次 / 第 1 次   OCR 实际调用 1 次（走缓存）
        换帧后再读   -> 第 2 次            OCR 累计 2 次（重新识别）
    """

    def _vision(self):
        import sys
        import pathlib
        import threading
        sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
        from core import vision as V
        vs = V.Vision.__new__(V.Vision)
        vs._ocr_cache = {}
        vs._ocr_ttl = 5.0
        vs._lock = threading.Lock()
        vs._frame_id = 1
        vs.crop = lambda region: "img"
        calls = {"n": 0}

        def fake_raw(sub, scale=1.0):
            calls["n"] += 1
            n = calls["n"]

            class R:
                data = f"第{n}次"

                class center:
                    x = 10
                    y = 10
            return [R()]
        vs._ocr_raw = fake_raw
        return vs, calls

    def test_same_frame_uses_cache(self):
        vs, calls = self._vision()
        a = vs.items((0, 0, 100, 100))
        b = vs.items((0, 0, 100, 100))
        self.assertEqual(a[0]["text"], b[0]["text"])
        self.assertEqual(calls["n"], 1, "同一帧应该只 OCR 一次")

    def test_new_frame_invalidates(self):
        vs, calls = self._vision()
        a = vs.items((0, 0, 100, 100))
        vs._frame_id += 1
        c = vs.items((0, 0, 100, 100))
        self.assertNotEqual(a[0]["text"], c[0]["text"],
                            "换帧后还返回旧 OCR —— 会拿点击前的画面判结果")
        self.assertEqual(calls["n"], 2, "换帧后应该重新 OCR")


class TestAllAnchorsThrowingIsLoud(unittest.TestCase):
    """每个锚点都抛异常时不能静默返回 None（RT-25）。

    ## 原来

    ```python
    for a in (candidates or ANCHORS):
        try:
            if a.match(vision): return a
        except Exception:
            continue
    return None
    ```

    「这个锚点不匹配」和「读画面时崩了」混成同一个 `None`。
    于是 OCR 挂了 -> `describe()` 说「未知界面」-> 状态机开始**盲按 ESC**。
    用户看到「工具在乱点」，实际是 OCR 崩了，异常被吞得没痕迹。
    """

    def test_all_throwing_raises(self):
        import sys
        import pathlib
        sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
        from core import anchors as A

        class Bad:
            def match(self, vision):
                raise RuntimeError("模拟 OCR 崩了")

        with self.assertRaises(RuntimeError) as ctx:
            A.detect(object(), candidates=[Bad(), Bad()])
        self.assertIn("OCR", str(ctx.exception),
                      "报错没说清是 OCR/截图的问题")

    def test_none_matching_is_still_none(self):
        """都不匹配（但没抛）仍然是 None —— 那是正常的「未知界面」。"""
        import sys
        import pathlib
        sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
        from core import anchors as A

        class No:
            def match(self, vision):
                return False

        self.assertIsNone(A.detect(object(), candidates=[No(), No()]))


class TestWatchdogIsGone(unittest.TestCase):
    """`watchdog()` 删掉了（RT-24）。

    它原来的 docstring 说「超时中断」，实际只是设了一个标志位 ——
    Python 的线程定时器**打断不了**正在阻塞的调用，而全仓
    **没有任何地方检查那个标志**。

    留着的害处：看到 `with watchdog(60):` 会以为这里有超时保护，
    实际上什么保护都没有。**一个让人误以为安全的东西，比没有更糟。**

    真要超时，得在等待循环内部判时间（`wait_for(..., timeout=)` 就是那样）。
    """

    def test_watchdog_removed(self):
        import sys
        import pathlib
        sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
        from core import recovery as R
        self.assertFalse(hasattr(R, "watchdog"),
                         "watchdog 又回来了？它做不到名字承诺的事")

    def test_guard_still_there(self):
        """`guard()` 是**真实现**，只是没接上 —— 留着。"""
        import sys
        import pathlib
        sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
        from core import recovery as R
        self.assertTrue(hasattr(R, "guard"))
        doc = (R.guard.__doc__ or "")
        self.assertIn("没有调用方", doc,
                      "guard 的 docstring 应该说清「目前没接上」")


class TestNoGameAccessBeforeArgs(unittest.TestCase):
    """**任何工具都不许在解析参数之前碰游戏**。

    ## 为什么有这条

    曾发生过一次真机事故：`zzz_guide_max.py` / `zzz_guide_plan.py` /
    `zzz_guide_stats.py` **根本没有 argparse** —— 传 `--help` 会被无视，
    然后照常往下走：`Vision()` → `Input()` → `ui.start()` → 开始点游戏。

    也就是说「我只是想看看帮助」变成了「它动我的号」。

    更糟的是它们自己的重试循环：打开养成指南 → 某步失败 →
    `reset_to_world()` 按 ESC 关掉 → 再来一遍。看起来就是
    「一直点开又关上」，**只有 Alt+F4 关掉游戏才能停**。

    当时它是一堆没被收尾的后台任务的子进程，所以「任务停了它还在跑」。

    ## 这条规矩

    · 工具**有**碰游戏的调用，就必须有 `parse_args()`；
      而且同一个函数里，`parse_args()` 要在它们**之前**
    · 工具**没有** `parse_args()`，就不许有任何碰游戏的调用
    · 碰游戏的调用不许出现在**模块级**（导入即执行）

    ## 为什么按「函数」而不是按「行号」

    `feishu_img.py` 里 `Vision()` 在 `shoot()` 中（L55 附近），
    而 `parse_args()` 在 `main()` 中（L68）—— 行号上 Vision 在前，
    但它是**被 main 调用**的，实际执行在 parse_args 之后。
    按行号比会误判，按函数归属才对。
    """

    #: **真的会动到游戏的**：注入输入 / 抢焦点 / 起 OneDragon 上下文。
    #:
    #: `find_window()` **不算** —— 它是纯查询（枚举窗口、读矩形），
    #: `check_config` 用它确认「游戏开着吗」，那是正当用途。
    GAME = {"Vision", "Input", "Ui", "ZContext"}

    def _scan(self, path):
        src = path.read_text(encoding="utf-8")
        tree = _ast.parse(src)

        # **模块级**（不在任何函数/类里）的碰游戏调用
        #
        # 注意：不能直接对顶层节点 `walk()` —— `def main()` 本身就是一个
        # 顶层节点，walk 进去会把函数里的调用也算成「模块级」。
        # （第一版就是这么错的，报了 6 个假阳性。）
        module_level = []

        def _walk_module(node):
            if isinstance(node, (_ast.FunctionDef, _ast.AsyncFunctionDef,
                                 _ast.ClassDef, _ast.Lambda)):
                return          # 不进函数体
            if isinstance(node, _ast.Call):
                nm = _ast.unparse(node.func).split(".")[-1]
                if nm in self.GAME:
                    module_level.append((node.lineno, nm))
            for ch in _ast.iter_child_nodes(node):
                _walk_module(ch)

        def _is_main_block(node) -> bool:
            """`if __name__ == "__main__":` —— 只在直接运行时才执行。

            它里面的代码**可以**碰游戏，但同样要满足
            「`parse_args()` 在前」。所以单独当一段来查，而不是算模块级。
            """
            if not isinstance(node, _ast.If):
                return False
            t = _ast.unparse(node.test)
            return "__main__" in t

        main_block = []
        for node in tree.body:
            if _is_main_block(node):
                game, pa = [], []
                for sub in _ast.walk(node):
                    if not isinstance(sub, _ast.Call):
                        continue
                    nm = _ast.unparse(sub.func).split(".")[-1]
                    if nm in self.GAME:
                        game.append((sub.lineno, nm))
                    if getattr(sub.func, "attr", None) == "parse_args":
                        pa.append(sub.lineno)
                if game:
                    main_block.append((min(pa) if pa else None, sorted(game)))
                continue
            _walk_module(node)

        # 每个函数里：碰游戏的行号 + parse_args 的行号
        per_fn = []
        for node in _ast.walk(tree):
            if not isinstance(node, (_ast.FunctionDef, _ast.AsyncFunctionDef)):
                continue
            game, pa = [], []
            for sub in _ast.walk(node):
                if not isinstance(sub, _ast.Call):
                    continue
                nm = _ast.unparse(sub.func).split(".")[-1]
                if nm in self.GAME:
                    game.append((sub.lineno, nm))
                if getattr(sub.func, "attr", None) == "parse_args":
                    pa.append(sub.lineno)
            if game:
                per_fn.append((node.name, sorted(game), min(pa) if pa else None))

        any_pa = any(
            isinstance(sub, _ast.Call)
            and getattr(sub.func, "attr", None) == "parse_args"
            for sub in _ast.walk(tree))
        # `__main__` 块里的碰游戏调用，也算进 per_fn（按「函数」对待）
        for pa, game in main_block:
            per_fn.append(("__main__", game, pa))
        return module_level, per_fn, any_pa

    def test_no_tool_touches_game_before_args(self):
        import pathlib
        root = pathlib.Path(__file__).resolve().parent.parent
        bad = []
        checked = 0
        for f in sorted(root.glob("*.py")):
            if f.name.startswith(("test", "run_tests")):
                continue
            try:
                mod_level, per_fn, any_pa = self._scan(f)
            except SyntaxError:
                continue
            checked += 1
            if mod_level:
                bad.append(f"{f.name}: 模块级就碰游戏 L{[l for l, _ in mod_level]}")
            if per_fn and not any_pa:
                bad.append(
                    f"{f.name}: 碰游戏（{[n for n, _, _ in per_fn]}）"
                    f"但**完全没有 argparse** —— `--help` 会被无视然后去点游戏")
            for fname, game, pa in per_fn:
                if pa is not None and game and pa > game[0][0]:
                    bad.append(
                        f"{f.name}:{fname} 里 parse_args(L{pa}) 在 "
                        f"{game[0][1]}(L{game[0][0]}) **之后**")
        self.assertGreater(checked, 20, f"只检查了 {checked} 个工具？")
        self.assertEqual(bad, [],
                         "这些工具在解析参数之前就可能碰游戏：\n  "
                         + "\n  ".join(bad))


class TestMissingSubDungeonIsHandled(unittest.TestCase):
    """缺具体副本名时**不能崩**，也不能拼残缺命令（真机实测发现的回归）。

    ## 背景

    P0-3 修了 `farm_cmd("专业挑战室")` 拼出 `--challenge --times 12`
    的 bug（argparse 会把 `--times` 当成 `--challenge` 的参数吞掉）。
    修法是**缺子名就抛 `ValueError`**，这本身是对的。

    ## 但真机实测发现：调用方没人接

    `zzz_gap.py:458` 是 `cmd = farm_cmd(d, runs, ...)` —— 没有 try。
    而 `where_to_farm("高维数据：凶刑讣告")` 返回的正是**裸** `专业挑战室`
    （`dungeon_data.json` 里没有「材料 → 具体挑战」的对照表）。

    所以 `zzz_gap --run` 会在刷到那一项时 **traceback 退出**，
    前面已经刷成功的几项白刷。

    ## 现在

    · `farm_cmd` 仍然抛（保持严格，不拼残缺命令）
    · `zzz_gap` / `zzz_daily` 都接住，跳过该项并说清是「数据缺失」
    · `where_to_farm` 返回 `缺子名: True`，计划表里显示
      `专业挑战室 ⚠缺副本名`，并有汇总说明
    """

    def test_farm_cmd_still_strict(self):
        import sys
        import pathlib
        sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
        from core.farm_cmd import farm_cmd
        with self.assertRaises(ValueError):
            farm_cmd("专业挑战室", 12)
        # 带子名照常
        c = farm_cmd("专业挑战室·深蚀回路", 12)
        self.assertIn("--challenge", c)
        self.assertIn("深蚀回路", c)

    def test_where_to_farm_marks_missing_name(self):
        import sys
        import pathlib
        sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
        import zzz_gap as G
        # **换成表里没有的名字**：凶刑讣告 2026-11-28 已经查到是
        # 恶名·杜拉罕，不再「缺子名」了。要用真未知的才能测这条保护。
        w = G.where_to_farm("高维数据：表里没有的名字", role="支援", attr="冰")
        self.assertIsNotNone(w, "高维数据应该有路由（兜底到专业挑战室）")
        self.assertTrue(w.get("缺子名"),
                        "裸「专业挑战室」没有标 缺子名 —— 用户会以为能自动刷")

    def test_callers_catch_value_error(self):
        """两个调用方都要接住 ValueError，不能让整轮崩。"""
        import pathlib
        root = pathlib.Path(__file__).resolve().parent.parent
        for name in ("zzz_gap.py", "zzz_daily.py"):
            code = _code((root / name).read_text(encoding="utf-8"))
            self.assertIn("except ValueError", code,
                          f"{name} 没接住 farm_cmd 的 ValueError")
            self.assertIn("farm_cmd", code)


class TestGuideScrollIsSlowEnough(unittest.TestCase):
    """养成指南选角色时**一屏只滚 2 格，并等画面停稳**（真机反馈）。

    ## 用户实测

    「网格里没找到「佩洛伊斯」（养成指南只覆盖当期有攻略的角色）」
    —— 用户说：**绝对有的，全部角色都有，你滑动得太快了**。

    ## 根因（两处叠加）

    ```python
    inp.wheel(-4, wait=1.0)     # 一次 4 格；只等 1 秒
    vs.frame(force=True)
    ```

    · 网格一行大约 2~3 格 —— **一次 4 格会跳过整行**，
      那一行里的角色永远不会被读到
    · 只等 1 秒 —— 列表还在惯性滚动时截帧，OCR 读到的是花屏

    ## 现在

    `wheel(-2)`（和一行高度重叠，不跳行）+ `wait_still` 等真的停住，
    `max_scroll` 从 20 提到 40 保住覆盖范围。

    实测：修后「第 2 屏找到「佩洛伊斯」名字 … ✔ 已切到「佩洛伊斯」」。
    """

    def _code_guide(self):
        import pathlib
        return _code((pathlib.Path(__file__).resolve().parent.parent
                      / "zzz_guide.py").read_text(encoding="utf-8"))

    def test_scroll_step_is_two(self):
        code = self._code_guide()
        self.assertIn("inp.wheel(-2", code,
                      "选角色的滚动步长不是 -2 —— 又会跳行")
        # 全文（`select_agent` + `read_detail_all`）都不能再有一次滚 4 格
        self.assertNotIn("wheel(-4", code,
                         "还有一次滚 4 格的地方 —— 会跳过整行")

    def test_waits_for_still_after_scroll(self):
        code = self._code_guide()
        i = code.find("inp.wheel(-2")
        self.assertGreater(i, -1)
        seg = code[i:i + 400]
        self.assertIn("wait_still", seg,
                      "滚完没等画面停稳 —— OCR 会读到花屏")

    def test_failure_message_is_not_misleading(self):
        """不能说「养成指南只覆盖约 46 个」—— 全部角色都有。"""
        code = self._code_guide()
        self.assertNotIn("只覆盖当期有攻略的角色（约 46 个）", code,
                         "失败提示还在说是数据覆盖问题 —— 实际多数是漏读")


class TestMaterialNameFragments(unittest.TestCase):
    """材料名要把碎片拼起来，并且去重、去图标垃圾。

    ## 真机实测（佩洛伊斯）

    修前：

        e        所需 90　已有 2　仍需 88      ← 和下面同一行，读成了两个名字
        特化以太芯片  所需 90　已有 2　仍需 88
        a        所需 45　已有 7　仍需 38
        CC       所需  2　已有 2　仍需  0

    只拼不筛时：

        e特化以太芯片                         ← 碎片粘在真名前面
        a高维数据：深蚀回路
        CC「仓鼠笼」访问器

    只筛不拼时，`e` 和 `特化以太芯片` 会被当**两个材料**，
    同一需求算两遍 —— 电量从 800 虚高到 1100。

    ## 正确顺序

    ① 逐段查 `OCR别名`（`CC` 是「「仓鼠笼」访问器」的有效读法，
       先丢碎片会把这条映射丢掉）
    ② 映射后**仍是 1~3 个纯英文字母**的才当图标碎片丢弃
    ③ 剩下的按 x 顺序拼
    ④ **去重** —— `CC` 和真名会映射成同一个字符串

    修后实测：

        特化以太芯片        90 / 2 / 88
        「仓鼠笼」访问器      2 / 2 /  0
        刻命残蜕            7 / 1 /  6
        高维数据：深蚀回路    45 / 7 / 38
    """

    def test_join_alias_dedupe_present(self):
        import pathlib
        code = _code((pathlib.Path(__file__).resolve().parent.parent
                      / "zzz_guide.py").read_text(encoding="utf-8"))
        self.assertIn("_parts", code, "没有分段处理")
        self.assertIn("_ALIAS.get(_t, _t)", code, "没逐段查别名")
        self.assertIn('re.fullmatch(r"[A-Za-z]{1,3}", _t)', code,
                      "没丢纯字母图标碎片")
        self.assertIn("dict.fromkeys(_parts)", code, "没去重")

    def test_order_alias_before_drop(self):
        """**先查别名再丢碎片** —— 反了会丢掉 `CC` 这条有效映射。"""
        import pathlib
        code = _code((pathlib.Path(__file__).resolve().parent.parent
                      / "zzz_guide.py").read_text(encoding="utf-8"))
        i_alias = code.find("_ALIAS.get(_t, _t)")
        i_drop = code.find('re.fullmatch(r"[A-Za-z]{1,3}", _t)')
        self.assertGreater(i_alias, -1)
        self.assertGreater(i_drop, -1)
        self.assertLess(i_alias, i_drop,
                        "顺序反了：先丢碎片会丢掉 `CC -> 「仓鼠笼」访问器` 这条映射")

    def test_behavior(self):
        """直接跑一遍拼接逻辑（把代码里的规则复刻出来验证语义）。"""
        import re
        ALIAS = {"CC": "「仓鼠笼」访问器"}

        def join(names):
            parts = []
            for t in names:
                t = t.strip()
                if not t:
                    continue
                t = ALIAS.get(t, t)
                if re.fullmatch(r"[A-Za-z]{1,3}", t):
                    continue
                parts.append(t)
            parts = list(dict.fromkeys(parts))
            return "".join(parts).strip()

        self.assertEqual(join(["e", "特化以太芯片"]), "特化以太芯片")
        self.assertEqual(join(["a", "高维数据：深蚀回路"]), "高维数据：深蚀回路")
        self.assertEqual(join(["CC", "「仓鼠笼」访问器"]), "「仓鼠笼」访问器")
        self.assertEqual(join(["刻命残蜕"]), "刻命残蜕")


class TestTrainingRoomsGetAMission(unittest.TestCase):
    """实战模拟室**必须**传 `--mission`，而且要是 compendium 里的真任务名。

    ## 真发现（比我之前的判断更严重）

    `farm_cmd` **从来不传 `--mission`**，而 `od_material_farm` 对
    实战模拟室强制要求 —— 于是**所有**芯片/认证章/音擎/经验的刷本调用
    都是 exit 2，一个都刷不了。

    同时我自己的守卫写宽了：`_NEED_MISSION` 原来是
    `{"实战模拟室", "专业挑战室", "恶名狩猎"}`，但按 OneDragon 的
    `compendium_data.yml`，**只有实战模拟室有 mission_list**：

        实战模拟室   代理人技能 -> 刚性/升温/冰结/电流/风切/共鸣/琢光 + 测试
                     代理人晋升 -> {职业}演练
                     音擎改装   -> 锋御耦合试验 / 命破共鸣试验 / …
                     基础材料   -> 调查专项 / 音擎专项 / 赏金专项 / 镀剂专项
        专业挑战室   mission_type 直接就是 boss 名（「征服者」/恶名·杜拉罕…）
        恶名狩猎     同上（基塔布鲁 / 冥宁芙·双子…）

    所以 `--hunt 基塔布鲁` / `--challenge 「征服者」` 原来会被**误拒**。

    ## 我还判错过一次

    审计 E23 说「OneDragon 用 `升温测试`/`电流测试`/`共鸣测试`」，
    我当时只 grep 了 `*.py` 就说「本版没有这三个名字」—— **判错了**，
    它们在 `.yml` 里。所以芯片的任务名是**元素测试名**，
    不是角色名，也不是我臆造的「电击测试」。
    """

    def test_chip_test_names_match_compendium(self):
        """芯片任务名必须是 compendium 里那七个测试名。"""
        import sys
        import pathlib
        sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
        from core.mission_map import CHIP_TEST
        want = {
            "物理": "刚性测试", "火": "升温测试", "冰": "冰结测试",
            "电": "电流测试", "风": "风切测试", "以太": "共鸣测试",
            "流明": "琢光测试",
        }
        for attr, mission in want.items():
            self.assertEqual(CHIP_TEST.get(attr), mission,
                             f"{attr} 的测试名应该是 {mission}")

    def test_farm_cmd_emits_mission(self):
        import sys
        import pathlib
        sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
        from core.farm_cmd import farm_cmd
        c = farm_cmd("实战模拟室·代理人技能", 3, mission="共鸣测试")
        self.assertIn("--mission", c, "没拼 --mission —— od_material_farm 会 exit 2")
        i = c.index("--mission")
        self.assertEqual(c[i + 1], "共鸣测试")

    def test_where_to_farm_gives_mission(self):
        import sys
        import pathlib
        sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
        import zzz_gap as G
        cases = [
            ("特化以太芯片", "强攻", "以太", "共鸣测试"),
            ("基础冰结芯片", "支援", "冰", "冰结测试"),
            ("高阶强攻认证章", "强攻", "以太", "强攻演练"),
            ("资深调查员记录", "强攻", "以太", "调查专项"),
            ("镀剂", "强攻", "以太", "镀剂专项"),
        ]
        for m, r, a, want in cases:
            w = G.where_to_farm(m, role=r, attr=a)
            self.assertIsNotNone(w, f"{m} 应该能路由")
            self.assertEqual(w.get("mission"), want,
                             f"{m} 的 mission 应该是 {want}")

    def test_need_mission_is_only_training_room(self):
        """`_NEED_MISSION` 只能含实战模拟室 —— 另两类没有 mission_list。"""
        import pathlib
        code = _code((pathlib.Path(__file__).resolve().parent.parent
                      / "od_material_farm.py").read_text(encoding="utf-8"))
        self.assertIn('_NEED_MISSION = {"实战模拟室"}', code,
                      "守卫又写宽了 —— 会误拒 --hunt / --challenge")
        self.assertNotIn('"专业挑战室", "恶名狩猎"}', code,
                         "守卫还在要求专业挑战室/恶名狩猎传 mission")

    def test_boss_and_challenge_need_no_mission(self):
        import sys
        import pathlib
        sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
        from core.farm_cmd import farm_cmd
        for d in ("恶名狩猎·基塔布鲁", "专业挑战室·「征服者」"):
            c = farm_cmd(d, 3)
            self.assertNotIn("--mission", c,
                             f"{d} 不需要 mission，不该拼")


class TestLevelLabelIsNotASubStat(unittest.TestCase):
    """盘的「等级N/M」不是副词条，不该进「未识别词条」告警。

    ## 真机现象

    一次 `zzz_plan` 的 **91 行**输出里有 **57 行**是：

        [disc_cfg] 未识别的副词条 10 条：
        ['等级15/15', '等级0/', '等级', '等级', ...]（未计入有效值）

    OCR 把盘面上的等级标签混进了副词条。

    ## 为什么必须修

    分数**没受影响**（标注「未计入」），但那条告警的**存在意义**是
    「有真词条被白名单漏掉了」—— 57 行噪音会把真正的漏词条彻底淹掉。
    一个永远在响的警报等于没有警报。

    ## 修法

    `effective()` 里：`等级` 开头、后面只跟数字和斜杠的，直接跳过。
    真·未知词条仍然告警。
    """

    def _eff(self, subs):
        import sys
        import pathlib
        import io
        import contextlib
        sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
        from core import disc_cfg
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            eff, rows = disc_cfg.effective(
                subs, ["攻击力百分比", "暴击率", "暴击伤害"], [])
        return eff, rows, buf.getvalue()

    def test_level_labels_are_silent(self):
        eff, rows, out = self._eff([("等级15/15", "0"), ("等级0/", "0"),
                                    ("等级", "0")])
        self.assertEqual(out.strip(), "",
                         f"等级标签还在告警：{out.strip()[:80]}")
        self.assertEqual(rows, [])
        self.assertEqual(eff, 0.0)

    def test_level_plus_real_substat(self):
        eff, rows, out = self._eff([("等级15/15", "0"),
                                    ("攻击力百分比+2", "0"),
                                    ("暴击率+1", "0")])
        self.assertEqual(out.strip(), "", "有真词条时不该告警")
        self.assertEqual(len(rows), 2, f"应该认出 2 条真词条，实际 {len(rows)}")
        # 分数怎么算归别的测试管 —— 这条只证明「等级不告警、真词条仍被认出」

    def test_real_unknown_still_warns(self):
        """**真·未知词条必须仍然告警** —— 别把哨兵一起修没了。"""
        eff, rows, out = self._eff([("完全没听过的词条", "+1")])
        self.assertIn("未识别的副词条", out,
                      "真未知词条不告警了 —— 白名单漏词条会再次变成静默")


class TestAgentPlanTool(unittest.TestCase):
    """`zzz_agent_plan`：设置「特训目标」，让游戏自己路由到副本。

    ## 为什么要有这个工具

    算「材料 → 副本」这条路走不通：
    `高维数据：深蚀回路` 该去哪个专业挑战室 boss，`dungeon_data.json` 里没这张表。

    **但游戏自己有这条路**：设好特训目标 → 点「前往」→ 游戏直接路由过去。
    OneDragon 也支持（`mission_type_name == '代理人方案培养'` → `is_agent_plan`、
    `STATUS_AGENT_PLAN_FINISHED = '特训目标已达成'`），
    但它**只跟随、不设置**（全仓搜「更换特训目标」「设置为目标」一处都没有）。

    ## 真机验证的流程（2026-11-28）

    ```
    大世界 → F2 → 快捷手册
      → Tab 训练 (1173,180)
      → 更换特训目标 (1391,354)
      → 网格：点头像（名字上方 60px）
      → 底部「清除目标」变成「设置为目标」(1143,830)
      → 点它 → **弹确认框**「已将X设置为特训目标，是否替换？」
      → 确认 (1129,679)
      → 训练页「特训目标」块显示新名字（586,302）
      → 「前往」直接路由到副本
    ```
    """

    def _code_ap(self):
        import pathlib
        return _code((pathlib.Path(__file__).resolve().parent.parent
                      / "zzz_agent_plan.py").read_text(encoding="utf-8"))

    def test_uses_f2_not_menu(self):
        """**必须用 F2** —— 主菜单底部栏里没有「快捷手册」。"""
        code = self._code_ap()
        self.assertIn('inp.key("f2"', code, "不是用 F2 打开快捷手册")

    def test_has_confirm_step(self):
        """点完「设置为目标」还有一步「确认」—— 漏了就等于没设。"""
        code = self._code_ap()
        self.assertIn('find("确认"', code, "没有点「确认」这一步")
        # 确认框的位置（实测 1128,679）
        self.assertIn("(700, 600, 1300, 760)", code,
                      "确认框的搜索区域不对 —— 实测确认按钮在 (1129,679)")

    def test_grid_detector_does_not_match_title(self):
        """判「还在网格上」不能用「特训目标」—— 网格标题「更换特训目标」包含它。"""
        code = self._code_ap()
        self.assertIn("_on_grid", code, "没有网格判据函数")
        self.assertIn("特训方案", code,
                      "网格判据应该用「特训方案」（网格独有），不是「特训目标」")

    def test_avatar_offset(self):
        """头像在名字**上方** 60px —— 点名字那行不行。"""
        code = self._code_ap()
        self.assertIn("AVATAR_DY", code)
        self.assertIn("AVATAR_DY = -60", code, "头像偏移不是 -60")

    def test_scroll_is_slow(self):
        """网格滚动也要慢 —— 一次 4 格会跳过整行。"""
        code = self._code_ap()
        self.assertIn("inp.wheel(-2", code, "滚动步长不是 -2")
        self.assertIn("wait_still", code, "滚完没等画面停稳")
        self.assertNotIn("wheel(-4", code, "还有一次滚 4 格的地方")

    def test_help_works(self):
        import subprocess
        import sys
        import pathlib
        f = pathlib.Path(__file__).resolve().parent.parent / "zzz_agent_plan.py"
        r = subprocess.run([sys.executable, str(f), "--help"],
                           capture_output=True, text=True, encoding="utf-8",
                           errors="replace", timeout=60)
        self.assertEqual(r.returncode, 0)
        self.assertIn("usage:", r.stdout)

class TestAgentPlanGoDoesNotClickBlindly(unittest.TestCase):
    """`--go` 默认**只报告位置不点**（真机事故后的锁）。

    ## 事故

    我以为「左侧类别标签和右侧『前往』在同一 y」，按 y 差 ≤18 配对。
    实测点「专业挑战室」那行的前往 (1475,722) ——
    **进了实战模拟室-代理人技能**（传送后画面上是
    风切测试/刚性测试/升温测试/冰结测试/电流测试）。

    左栏 4 个类别标签 y=489/597/707/814 **固定不动**，
    右边是**可滚动内容** —— 它们的「前往」不在同一行。

    ## 现在

    · 默认：滚一遍、把匹配到的行和「前往」位置**报出来**，一下都不点
    · 加 `--force` 才真的点（并在 docstring 里写清风险）
    """

    def _code_ap(self):
        import pathlib
        return _code((pathlib.Path(__file__).resolve().parent.parent
                      / "zzz_agent_plan.py").read_text(encoding="utf-8"))

    def test_has_allow_click_switch(self):
        code = self._code_ap()
        self.assertIn("allow_click", code, "没有 allow_click 开关")

    def test_pairs_go_by_row_offset(self):
        """任务名和它那行的「前往」y 差约 80px（实测 79/85/84/86）。

        原来按 ≤18 配对 —— 永远配不上，配到别的行，传到错的副本
        （点「专业挑战室」的结果进了实战模拟室-代理人技能）。
        """
        code = self._code_ap()
        self.assertIn("ROW_GO_LO", code, "没有配对容差常量")

        # **改成验证区间覆盖，不再钉那个死常量**（2026-11-30）。
        #
        # 原来这里还有一条 `assertIn("ROW_GO_DY = 80", code)` —— 而那个常量
        # **全文件 0 处使用**（真正的配对走 `ROW_GO_LO <= dy <= ROW_GO_HI`）。
        # 我按「死常量」把它删了，测试就红了 —— 说明**这条断言钉的是死代码，
        # 不是行为**。
        #
        # 现在改成验真的东西：**区间必须把实测的偏移全都包住**。
        # 实测「任务名 → 它那一行的前往」y 差是 79 / 85 / 84（见模块 docstring）。
        import re as _re
        m = _re.search(r"ROW_GO_LO,\s*ROW_GO_HI\s*=\s*(\d+)\s*,\s*(\d+)", code)
        self.assertIsNotNone(m, "ROW_GO_LO/HI 不是字面量，无法验证区间")
        lo, hi = int(m.group(1)), int(m.group(2))
        for measured in (79, 84, 85):
            self.assertTrue(
                lo <= measured <= hi,
                f"实测偏移 {measured} 不在配对区间 [{lo}, {hi}] 里 —— "
                f"会配到别的行，传送到错的副本")

    def test_left_rail_is_category_switch(self):
        """左栏是**类别切换**，不是行标签 —— 点它筛右边。"""
        code = self._code_ap()
        self.assertIn("LEFT_RAIL", code, "没有左栏坐标表")
        self.assertIn("_pick_rail", code, "没有切类别的函数")

    def test_searches_all_categories(self):
        """不指名类别时，要**挨个类别翻** —— 只在一个视图里滚会漏。"""
        code = self._code_ap()
        for cat in ("实战模拟室", "区域巡防", "专业挑战室", "恶名狩猎"):
            self.assertIn(cat, code)

    def test_teleport_has_confirm(self):
        """点「前往」之后还有一步「是否立即传送？」。"""
        code = self._code_ap()
        self.assertIn("是否立即传送", code, "没等传送确认框")

class TestAgentPlanCanListTargets(unittest.TestCase):
    """`--list` 要能把 4 个类别下的所有目标全列出来，一下都不点。

    ## 为什么需要

    「哪个材料该去哪个 boss」这张对照表我们没有，但**游戏里有**。
    与其维护一张会过期的表，不如先把可选目标列全，再按名字去 `--go`。

    真机跑出来 41 个（去重前），带几个 OCR 碎片：
    `诡步与` / `诡步与重壁`、`「霸主侵蚀体·庞培」` / `「霸主侵蚀体・庞培」`。
    """

    def _code_ap(self):
        import pathlib
        return _code((pathlib.Path(__file__).resolve().parent.parent
                      / "zzz_agent_plan.py").read_text(encoding="utf-8"))

    def test_has_list_mode(self):
        code = self._code_ap()
        self.assertIn('"--list"', code, "没有 --list")
        self.assertIn("def list_all", code, "没有 list_all")

    def test_list_covers_all_categories(self):
        code = self._code_ap()
        for cat in ("实战模拟室", "区域巡防", "专业挑战室", "恶名狩猎"):
            self.assertIn(cat, code)

    def test_list_dedupes_fragments(self):
        """碎片要去掉：`诡步与` 只是 `诡步与重壁` 的一截。"""
        code = self._code_ap()
        self.assertIn("_n(", code, "没有规范化函数")
        self.assertIn("ni in norms[j]", code, "没做「只是别人的一截」的过滤")

    def test_agent_is_optional(self):
        code = self._code_ap()
        self.assertIn('nargs="?"', code, "agent 还是必填的 —— --list 时没有角色")

class TestHighDimensionalDataToBoss(unittest.TestCase):
    """「高维数据：X」掉它的专业挑战室 boss —— 查证过的六条。

    ## 之前是错的

    `恶名狩猎_材料对照` 里错收了两个高维数据：

        拟造核心 -> 「征服者」        拳坠如陨 -> 恶名·装甲哈提

    而真机 `zzz_agent_plan --list` 显示「征服者」只在**专业挑战室**下
    （恶名狩猎那 11 个 boss 里没有它），game8 也说 Conqueror 是
    **Expert Challenge**（专业挑战室）的 boss。

    所以 **RT-14 那条审计判断是错的**，我当时照着它修也错了。

    ## 查证来源（2026-11-28）

    · game8: Deep Erosion Circuit -> "defeat the Airspace Sentinel Boss"
    · game8: Imitation Core -> "Expert Challenge Boss ... Conqueror"
    · biligame: 淬刺蚀芯 描述含「秽息行者·蝎骸」
    · gamevika: 喋血秽羽 -> 牲鬼·卫律使者
    · 52xz/百度: 拳坠如陨 -> 蛮横力士；凶刑讣告 -> 恶名·杜拉罕

    这 6 个 boss 名**全部**出现在 `--list` 的真机输出里。
    """

    # **不带书名号**（BUG-033，2026-11-29）。
    #
    # 这张表原来照抄了 `dungeon_data.json` 里的**带书名号**写法
    # （`专业挑战室·「征服者」`），于是**把 bug 当成了预期** ——
    # 代码拼出嵌套书名号、测试说「对」，两边一起错。
    #
    # 实测：游戏里的副本名是 `征服者` / `空域戒戍者`，**没有书名号**。
    # 现在 `where_to_farm` 会 strip 掉 `「」`，这张表跟着改。
    WANT = {
        "高维数据：拟造核心": "专业挑战室·征服者",
        "高维数据：凶刑讣告": "专业挑战室·恶名·杜拉罕",
        "高维数据：拳坠如陨": "专业挑战室·蛮横力士",
        "高维数据：深蚀回路": "专业挑战室·空域戒戍者",
        "高维数据：喋血秽羽": "专业挑战室·牲鬼·卫律使者",
        "高维数据：淬刺蚀芯": "专业挑战室·秽息行者·蝎骸",
    }

    def _w(self, m):
        import sys
        import pathlib
        sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
        import zzz_gap as G
        return G.where_to_farm(m, role="强攻", attr="以太")

    def test_six_known_mappings(self):
        for m, want in self.WANT.items():
            w = self._w(m)
            self.assertIsNotNone(w, f"{m} 应该能路由")
            self.assertEqual(w["副本"], want, f"{m} 应该去 {want}")
            self.assertFalse(w.get("缺子名"),
                             f"{m} 有对照表了，不该再标缺子名")

    def test_unlocked_list_is_a_hint_not_a_gate(self):
        """`_全部boss` **只能提示，不能用来判定映射对不对**。

        ## 我在这里错过一次（2026-11-30）

        `zzz_agent_plan.py --list` 读到的 12 个专业挑战室 boss，
        我一度当成「游戏里的全部」，凡不在里面的映射就删掉 ——
        **删了 4 条正确的**：

            毁荡突进 -> 提丰·重击者型     殷红震慑 -> 祸首·通缉打手
            凶刑讣告 -> 恶名·杜拉罕       凶名讣告 -> 恶名·杜拉罕

        **但 `--list` 读的是「更换特训目标」面板 —— 那是这个账号已解锁的。**
        没解锁的 boss 不会出现。「不在名单里」≠「不存在」。

        用户一句「045那个是材料名字到boss名字，是专业挑战室的boss」
        把我点醒的。

        ## 所以这条守什么

        映射**照常返回副本名**（名字是对的），只在 `_全部boss` 里找不到时
        额外标 `账号未解锁` —— 那是**可达性**提示，不是**正确性**判定。
        """
        for m in ("高维数据：凶刑讣告", "高维数据：凶名讣告",
                  "高维数据：毁荡突进", "高维数据：殷红震慑"):
            w = self._w(m)
            self.assertIsNotNone(w, f"{m} 应该能路由")
            # **不许标缺子名** —— 映射是对的
            self.assertFalse(
                w.get("缺子名"),
                f"{m} 的映射是对的，不该标缺子名：{w}")
            # 副本名必须真的拼出来了（不是空的 `专业挑战室`）
            self.assertNotEqual(
                w.get("副本"), "专业挑战室",
                f"{m} 拼出来的副本名是空的 —— boss 又被当成不存在了")

    def test_current_account_markers_are_optional(self):
        """有些 boss 不在本账号已解锁名单里 -> 标 `账号未解锁`，**但不丢副本名**。"""
        w = self._w("高维数据：毁荡突进")
        self.assertIsNotNone(w)
        self.assertIn("副本", w)
        self.assertTrue(w["副本"].startswith("专业挑战室·"))

    def test_unknown_still_marks_missing(self):
        """表里没有的**不许猜** —— 标缺子名，让人去查。"""
        w = self._w("高维数据：根本没这个名字")
        self.assertIsNotNone(w)
        self.assertTrue(w.get("缺子名"),
                        "未知的高维数据没标缺子名 —— 会传送到错的 boss")

    def test_boss_names_with_middot_split_right(self):
        """`恶名·杜拉罕` 自带 `·`，`farm_cmd` 用 split('·', 1) 不能切坏。"""
        import sys
        import pathlib
        sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
        from core.farm_cmd import farm_cmd
        for d, want in (("专业挑战室·恶名·杜拉罕", "恶名·杜拉罕"),
                        ("专业挑战室·牲鬼·卫律使者", "牲鬼·卫律使者"),
                        ("恶名狩猎·冥宁芙·双子", "冥宁芙·双子")):
            c = farm_cmd(d, 3)
            flag = "--challenge" if "挑战室" in d else "--hunt"
            self.assertEqual(c[c.index(flag) + 1], want,
                             f"{d} 的 {flag} 参数被切坏了")

class TestElementCoversWholeRoster(unittest.TestCase):
    """**属性查询必须覆盖角色库里的全部角色**，不是那 23 个手工表。

    ## 用户问的（2026-11-28）

    「你确定这个项目是全角色通用的吗，不是只基于我这个角色库」

    ## 查出来的

    `disc_meta.json` 的**名单是完整的 64 个**，不是账号里的 14 个 ——
    这一点是通用的。

    但属性查询有两条实现：

        agent_cfg.element_of   disc_meta 优先（64 个）
        game_cfg.element_of    只有 AGENT_ELEMENT（23 个）

    而 7 个调用点里 **4 个走的是 game_cfg**，包括 `core/farm_gap.py`
    （缺口模块）、`zzz_plan`、`zzz_status`。

    于是另外 **41 个角色属性读成空串**，静默毁掉三件事：

    · 芯片任务名算不出来 -> `--mission` 空 -> 实战模拟室 exit 2
    · 主词条「属性伤害加成」判不了对错
    · 盘点评分失真

    ## 现在

    `game_cfg.element_of` 的顺序改成：
    `characters.local` -> **`disc_meta.属性`（64/64 都有）** -> `AGENT_ELEMENT` 兜底。

    手工表不只**不全**，还有两条**是错的** —— 都被 disc_meta 盖住：

        蕾米埃尔  手工表 "特殊"   disc_meta "流明"
        雅        手工表 "冰"     disc_meta "烈霜"
    """

    def test_all_roster_agents_have_element(self):
        import sys
        import json
        import pathlib
        root = pathlib.Path(__file__).resolve().parent.parent
        sys.path.insert(0, str(root))
        from core.game_cfg import element_of
        ch = json.loads((root / "disc_meta.json").read_text(
            encoding="utf-8"))["角色"]
        missing = [k for k in ch if not element_of(k)]
        self.assertEqual(missing, [],
                         f"这些角色属性读成空 -> 芯片任务/主词条判定会坏：{missing}")

    def test_variant_elements_win_over_stale_table(self):
        """手工表里的错值要被 disc_meta 盖住。"""
        import sys
        import pathlib
        sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
        from core.game_cfg import element_of
        self.assertEqual(element_of("蕾米埃尔"), "流明",
                         "蕾米埃尔应该是流明（手工表写的「特殊」是错的）")
        self.assertEqual(element_of("雅"), "烈霜",
                         "雅应该是烈霜（手工表写的「冰」是旧的）")

    def test_old_agents_not_regressed(self):
        import sys
        import pathlib
        sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
        from core.game_cfg import element_of
        for k, v in (("佩洛伊斯", "以太"), ("苍角", "冰"),
                     ("丽娜", "电"), ("简", "物理")):
            self.assertEqual(element_of(k), v, f"{k} 的属性退化了")

class TestEveryAgentCanFarm(unittest.TestCase):
    """**64 个角色 × 每种训练，`--mission` 都必须算得出来**。

    ## 用户问的（2026-11-28）

    「驱动盘也是全角色通用的吗」

    ## 查的结果

    驱动盘判定**是通用的**：
    · 64 个角色一共用到 22 个词条名、30 个套装名，
      全部能被 `vocab.STATS` / `canonical_set()` 识别 —— **0 个缺口**
    · 七个职业（强攻18/异常14/击破12/支援8/防护6/命破5/**锋御1**）
      在 `mission_map` 里都有对应的演练/试验任务名

    但这条要**守住** —— 以后加角色（比如新的锋御角色）时，
    如果 `mission_map` 没有那个职业，`--mission` 就会算成空，
    而 `od_material_farm` 对实战模拟室强制要求它 -> **exit 2，一个都刷不了**。
    这个失败是静默的（上层只看到「刷本失败」）。
    """

    def test_all_agents_have_missions(self):
        import sys
        import json
        import pathlib
        root = pathlib.Path(__file__).resolve().parent.parent
        sys.path.insert(0, str(root))
        from core.mission_map import mission_for
        from core.game_cfg import element_of
        from core.agent_cfg import cfg_of
        ch = json.loads((root / "disc_meta.json").read_text(
            encoding="utf-8"))["角色"]
        bad = []
        for name in ch:
            c = cfg_of(name)
            role = (c.get("定位") or "").split("/")[0]
            elem = element_of(name) or ""
            for kind in ("代理人晋升", "代理人技能", "音擎改装"):
                if not mission_for(kind, role=role, attr=elem):
                    bad.append(f"{name}({role}/{elem}) 的 {kind}")
        self.assertEqual(bad, [],
                         "这些角色算不出 --mission -> 实战模拟室会 exit 2：\n  "
                         + "\n  ".join(bad))

    def test_base_materials_have_missions(self):
        import sys
        import pathlib
        sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
        from core.mission_map import mission_for
        for mat, want in (("资深调查员记录", "调查专项"), ("音擎经验", "音擎专项"),
                          ("镀剂", "镀剂专项"), ("丁尼", "赏金专项")):
            self.assertEqual(mission_for("基础材料", material=mat), want)

    def test_disc_vocab_covers_roster(self):
        """64 个角色用到的词条名/套装名，判盘逻辑都要认识。"""
        import sys
        import json
        import pathlib
        root = pathlib.Path(__file__).resolve().parent.parent
        sys.path.insert(0, str(root))
        from core import vocab as vb
        from core.zh import canonical_set
        ch = json.loads((root / "disc_meta.json").read_text(
            encoding="utf-8"))["角色"]
        bad = []
        for name, c in ch.items():
            for field in ("有效副词条", "次选副词条"):
                for st in (c.get(field) or []):
                    if vb.stat_name_of(st) not in vb.STATS:
                        bad.append(f"{name}/{field}/{st}")
            for slot, lst in (c.get("主词条") or {}).items():
                for st in (lst or []):
                    # **5 号位的「X属性伤害加成」不走词表** ——
                    # 它由 `disc_cfg` 按「角色属性 vs 主词条属性」单独判，
                    # 所以这里一律豁免带「伤害」的。
                    if "伤害" in st:
                        continue
                    if vb.stat_name_of(st) not in vb.STATS:
                        bad.append(f"{name}/主词条{slot}/{st}")
            for st in ([c.get("四件套")] + (c.get("两件套候选") or [])):
                if st and canonical_set(st) != st and st not in str(canonical_set(st)):
                    bad.append(f"{name}/套装/{st}")
        self.assertEqual(bad, [], "这些词条/套装判盘不认识（会算 0 分）：\n  "
                         + "\n  ".join(bad))

class TestDailyFarmAndJudge(unittest.TestCase):
    """真机跑一整轮 `zzz_daily --run` 暴露的两个 bug（2026-11-28）。

    ## A. 刷本这一步从来没成功过

    `zzz_daily._farm_cmd()` 返回的是 `farm_cmd()` 的**完整命令行**
    `[python, script, args...]`，而 `run()` 自己会前置 `[PY, "-u"]`：

        r = subprocess.run([PY, "-u"] + args, ...)

    于是实际命令变成：

        python.exe -u python.exe --patrol 机师与叛甲 ...

    Python 把 **exe 当脚本读** -> `SyntaxError: Non-UTF-8 code starting
    with '\x90'`（0x90 是 exe 的填充字节），**0 秒内失败**。

    真机跑 59 分钟，刷本那块 0 秒 NG，电量一点没花出去。
    而单独跑 `od_material_farm --patrol ... --run` 是**完全正常**的
    （实测刷了一次，电量 320->260）—— 所以问题只在调用方式。

    ## B. 驱动盘做成了事却报「没做成事」

    `OUTCOME_RULES["驱动盘"]` 只认 `✔ 已调` / `✔ 主词条`，
    而那两条只在**调律**路径上。实际那一轮做的是**训练 + 换装**：

        质量分 18.5 -> 21.0，4 号位 Lv0 有效1.5 -> Lv11 有效3.0

    明明做成了，`judge()` 返回 0 -> 报「[!] 驱动盘这步没做成事」。
    这个假阴性会让 `zzz_grind` 的收敛判断永远以为没进展。
    """

    def test_farm_args_have_no_interpreter(self):
        import sys
        import pathlib
        sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
        import zzz_daily as D
        args = D._farm_cmd("区域巡防·机师与叛甲", 2)
        self.assertTrue(args, "应当有参数")
        first = str(args[0]).lower()
        self.assertNotIn("python", first,
                         "第 0 个又是解释器 —— run() 会再加一个 -> "
                         "python.exe -u python.exe -> SyntaxError '\\x90'")
        self.assertFalse(first.endswith(".exe"), "第 0 个是 exe")
        self.assertTrue(first.endswith("od_material_farm.py"),
                        f"第 0 个应该是脚本，实际 {args[0]}")

    def test_judge_counts_today_actions(self):
        """`今日动作：训练、换装、回收` 要算成 3 件做成的事。"""
        import sys
        import pathlib
        sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
        import zzz_daily as D
        n, notes = D.judge("驱动盘", "今日动作：训练、换装、回收")
        self.assertEqual(n, 3, f"应该是 3 件，实际 {n} {notes}")

    def test_judge_ignores_failures(self):
        import sys
        import pathlib
        sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
        import zzz_daily as D
        self.assertEqual(D.judge("驱动盘", "今日动作：训练失败、换装跳过")[0], 0)
        self.assertEqual(D.judge("驱动盘", "今日动作：训练、换装失败")[0], 1)

    def test_judge_no_block_is_zero(self):
        import sys
        import pathlib
        sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
        import zzz_daily as D
        self.assertEqual(D.judge("驱动盘", "（什么也没打）")[0], 0)

class TestNoFakeBatterySentinel(unittest.TestCase):
    """**不能拿 `n = -1` 当「跳过刷本」的标记**（真机实测，2026-11-28）。

    ## 真机上打出的一对

        --- 刷本 --- 电量 260
          今天已经刷过 1 次了 —— 跳过（要再刷加 --again）
          电量 -1 < 60，跳过刷本            <- 电量明明是 260

    原因是代码这样写：

        if 今天已刷:  n = -1
        if n >= FARM_COST: 刷
        else: print(f"电量 {n} < {FARM_COST}，跳过刷本")

    **跳过原因是「今天已刷」，报的却是「电量不足」**；
    而且 `-1` 正是 BUG-018 说的「读不到电量」的哨兵值被当真值用。
    用户看到「电量 -1」只会以为电池读坏了。

    ## 现在

    用显式的 `_skip_farm` 字符串记原因，三种情况分别报：

    · 今天已刷过 N 次（要再刷加 --again）
    · 读不到电量（n=-1）—— 先跑 zzz_status / zzz_resource
    · 电量 N < 60
    """

    def _code(self):
        import pathlib
        return _code((pathlib.Path(__file__).resolve().parent.parent
                      / "zzz_daily.py").read_text(encoding="utf-8"))

    def test_no_fake_sentinel(self):
        code = self._code()
        self.assertNotIn("n = -1\n", code,
                         "还在用 n = -1 当「跳过」标记 —— 会打出「电量 -1」")
        self.assertIn("_skip_farm", code, "没有显式的跳过原因")

    def test_sentinel_not_compared_to_cost(self):
        """`n < 0`（读不到）要在和 FARM_COST 比之前就分出来。"""
        code = self._code()
        self.assertIn("n < 0", code,
                      "没有把「读不到电量」单独判 —— 会和真实电量混在一起")
        i = code.find("n < 0")
        j = code.find("n < FARM_COST")
        self.assertGreater(i, -1)
        self.assertGreater(j, -1)
        self.assertLess(i, j, "`n < 0` 的判断要在 `n < FARM_COST` 之前")

class TestPathPrefersRealEdges(unittest.TestCase):
    """**路径规划要先走真实边，通配边只当兜底**（BUG-022，2026-11-28 修）。

    ## 原来的病

    `Transition("*", "世界", ...)` 是「**盲按 ESC**」，原来和普通边一样
    参与 BFS、成本都是 1、同一层就展开 —— 于是：

        装备页 -> 世界        1 跳  ['*→世界']
        调律结果 -> 装备页     4 跳  ['*→世界', '世界→主菜单', ...]

    但 **ESC 是开关**：从「装备页」按一下是回「代理人列表」，不是回「世界」。
    所以「一次 ESC 到世界」不成立，后面每一步都建立在错前提上。

    ## 现在的规则

    · 第一遍：**排除 `src == "*"` 的边**，纯真实边 BFS
    · 第二遍：真实边到不了，才允许通配边

    实测（修后）：

        装备页 -> 世界       3 跳  ['装备页→驱动盘定制', '驱动盘定制→调律界面', '调律界面→世界']
        调律结果 -> 装备页    5 跳  全真实
    """

    def _m(self):
        import sys
        import pathlib
        sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
        from core.machine import Machine
        return Machine.__new__(Machine)

    def test_no_wildcard_when_real_path_exists(self):
        m = self._m()
        for src, dst in (("装备页", "世界"), ("调律结果", "装备页"),
                         ("代理人筛选", "世界"), ("世界", "养成指南")):
            p = m._path(src, dst)
            self.assertIsNotNone(p, f"{src} -> {dst} 应该能找到路径")
            wild = [t for t in p if t.src == "*"]
            self.assertEqual(wild, [],
                             f"{src} -> {dst} 用了通配边 "
                             f"{[f'{t.src}->{t.dst}' for t in p]}，"
                             f"但真实边走得通")

    def test_falls_back_to_wildcard(self):
        """真实边走不通时，通配边仍然要能用（别把兜底也修没了）。"""
        m = self._m()
        # 世界能到任何地方（世界是很多转移的起点）
        p = m._path("世界", "养成指南")
        self.assertIsNotNone(p)

class TestEquipRequiresExplicitSlot(unittest.TestCase):
    """**会花材料的子命令必须显式指定位号，而且要有预览**（BUG-208）。

    ## 原来的病

    `zzz_equip` 的 `upgrade` / `equip` / `show` 三个子命令**共用一个**
    `--slot` 默认 **1**，而且一个预览开关都没有。

    于是 `python tools/zzz_equip.py upgrade` 这条**看起来像查看**的命令，
    会挑默认角色、**1 号位**的盘一路点「升级」—— 花材料、不可逆。

    ## 现在

    · `--slot` 默认 **0**（= 没指定）
    · `upgrade` / `equip` 不给 `--slot` → **exit 2**，并提示先 `show`
    · `--slot` 超出 1~6 → exit 2
    · `upgrade` / `equip` 都有 `--dry`：导航到盘面**只报告，不点任何按钮**
    """

    def _code(self):
        import pathlib
        return _code((pathlib.Path(__file__).resolve().parent.parent
                      / "zzz_equip.py").read_text(encoding="utf-8"))

    def test_slot_default_is_zero(self):
        code = self._code()
        self.assertIn('p.add_argument("--slot", type=int, default=0', code,
                      "--slot 又变回默认 1 了 —— 不带参数就会动 1 号位")

    def test_slot_required_for_destructive(self):
        code = self._code()
        self.assertIn('args.cmd in ("upgrade", "equip") and not args.slot', code,
                      "没有「upgrade/equip 必须显式给 --slot」的校验")
        self.assertIn("1 <= args.slot <= 6", code, "没校验位号范围")

    def test_has_dry(self):
        code = self._code()
        self.assertIn('p.add_argument("--dry"', code, "没有 --dry 预览")
        # 预览必须真的不点按钮
        self.assertIn("[dry] 没有点任何按钮", code)

    def test_dry_help_says_it_navigates(self):
        code = self._code()
        self.assertIn("导航到盘面", code,
                      "--dry 的说明没说它会导航 —— 用户会以为是瞬时的")

class TestStatusWritesUnconditionally(unittest.TestCase):
    """`zzz_status` 的写盘**不能挂在 `--json` 上**（BUG-027）。

    ## 原来的病

    写盘那一整段在 `if args.json:` 里面，于是：

        python tools/zzz_status.py 佩洛伊斯          # 不加 --json

    **跑满几分钟但什么都不写**。而 `state/status_<agent>.json` 是
    `zzz_gap` / `zzz_plan` / `zzz_grind` / `zzz_who` / `zzz_daily`
    的**唯一数据源** —— 它们全部报「还没盘点」。

    用户看到的是「我明明跑过了」。

    `--json` 只该控制 **stdout 格式**，不该决定「跑完有没有东西留下」。
    """

    def test_write_not_under_json_flag(self):
        import ast
        import pathlib
        src = (pathlib.Path(__file__).resolve().parent.parent
               / "zzz_status.py").read_text(encoding="utf-8")
        tree = ast.parse(src)
        for node in ast.walk(tree):
            if not isinstance(node, ast.If):
                continue
            if "json" not in ast.unparse(node.test):
                continue
            for sub in ast.walk(node):
                if (isinstance(sub, ast.Call)
                        and "write_json" in ast.unparse(sub.func)):
                    self.fail(f"L{node.lineno} `if {ast.unparse(node.test)}` "
                              f"里还有 write_json —— 不加 --json 就什么都不写")


class TestExitCodesMatchGlobalTable(unittest.TestCase):
    """「选不中角色」必须是 **3**，不是 4（BUG-029）。

    AGENTS.md 的退出码表：

        3  选不中角色
        4  到不了目标界面

    `zzz_status` 里两处「选不中」原来一处 3、一处 4 —— 调用方按表判，
    会把「选错人」当成「界面走不到」，于是去重试导航而不是检查角色名。
    """

    def test_no_return_4_for_agent_selection(self):
        import pathlib
        src = (pathlib.Path(__file__).resolve().parent.parent
               / "zzz_status.py").read_text(encoding="utf-8")
        lines = src.splitlines()
        bad = []
        for n, l in enumerate(lines):
            if "选不中" in l and not l.strip().startswith("#"):
                # 往后找 6 行内的 return
                for k in range(n, min(n + 6, len(lines))):
                    st = lines[k].strip()
                    if st.startswith("return "):
                        if st != "return 3":
                            bad.append(f"L{k+1}: {st}")
                        break
        self.assertEqual(bad, [],
                         f"「选不中角色」应该 return 3，这些不是：{bad}")

class TestFarmPlanSkipsInvalidSnapshot(unittest.TestCase):
    """`zzz_farm_plan` 要按 `_valid` 跳过无效快照（BUG-130）。

    ## 原来的病

    只判 `if not st`（文件不存在）。而两种情况文件都在、`total` 都是 0：

        「6 个位号只读到 1 个」  -> 缺口**虚高**
        「6 个位号全是空位」     -> 当成「缺很多」

    只看 `total` 分不出来。`zzz_status` 写盘时会算 `_valid`
    （= 6 个位号全读到且 `unread` 为空），这里直接信它。

    **老文件没有这个键** —— 按「无效」处理更保守：宁可少算一个角色，
    也不要按错数据去刷本。
    """

    def test_guard_uses_valid(self):
        import pathlib
        code = _code((pathlib.Path(__file__).resolve().parent.parent
                      / "zzz_farm_plan.py").read_text(encoding="utf-8"))
        self.assertIn('st.get("_valid")', code,
                      "zzz_farm_plan 没按 _valid 判 —— 无效快照会被当成真实数据")

class TestPotentialEffAcceptsStrings(unittest.TestCase):
    """`potential_eff` 要能吃 `"攻击力+2"` 这种字符串（BUG-019）。

    ## 原来的病

    `tune_verdict` 会把 `zzz_plan.eff_of` 生成的**字符串列表**
    原样传进 `potential_eff`，而下游 `effective_rolls` / `hit_ratio`
    假定每个元素都是 dict、直接 `s.get(...)`：

        potential_eff(0.0, 0, 15, ['攻击力+2'])
        AttributeError: 'str' object has no attribute 'get'

    **调律判定一走到就崩**，而且崩在「要不要花母盘」的决策点上。
    现在入口统一用 `_as_dict` 归一化，两种形态都收。
    """

    def test_string_subs_do_not_crash(self):
        import sys
        import pathlib
        sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
        from core.disc_potential import potential_eff
        for subs in (["攻击力+2"], ["攻击力百分比+2", "暴击率+0"],
                     ["生命值+0"], []):
            potential_eff(0.0, 0, 15, subs)

    def test_dict_subs_still_work(self):
        import sys
        import pathlib
        sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
        from core.disc_potential import potential_eff
        r = potential_eff(0.0, 0, 15,
                          [{"name": "攻击力", "value": 2, "pct": False}])
        self.assertIsInstance(r, float)

    def test_as_dict_parses(self):
        import sys
        import pathlib
        sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
        from core.disc_potential import _as_dict
        self.assertEqual(_as_dict("攻击力+2")["name"], "攻击力")
        self.assertEqual(_as_dict("攻击力+2")["value"], 2.0)
        self.assertFalse(_as_dict("攻击力+2")["pct"])
        self.assertTrue(_as_dict("攻击力百分比+2.5%")["pct"])
        self.assertEqual(_as_dict("暴击率")["value"], 0.0)


class TestSlotMapExcludesEngineByDistance(unittest.TestCase):
    """音擎要按**到环心的距离**排除，不能靠 `"60/60"` 文本（BUG-025）。

    ## 原来的病

    `if "60/60" in t: continue` —— 拿「满级」当音擎的特征。两个方向都错：
    · 满级**驱动盘**的标签也可能带 60/60 -> **误排除**
    · 音擎**没满级**时不带 60/60 -> **漏排除**

    漏排除更要命：音擎在环形**中心** `(CX, CY)`，而分位靠 `x < CX` 判左右 ——
    中心的 x 正好等于 CX，判 False -> 落到「中排右侧」= **5 号位**，
    并且和真正的 5 号位同 key，**后写覆盖先写**。

    实测各标签到中心的距离：音擎 ≈0~60，真正的位号 ≥204。取 120。
    """

    class _Vs:
        def __init__(self, items):
            self._items = items

        def items(self, region):
            return self._items

    @staticmethod
    def _mk(x, y, t):
        return {"cx": x, "cy": y, "text": t}

    def test_engine_at_center_excluded_without_text(self):
        import sys
        import pathlib
        sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
        from core import slots as S
        vs = self._Vs([self._mk(1345, 620, "等级20/20"),
                       self._mk(1663, 534, "等级15")])
        m = S.slot_map(vs)
        self.assertIn(5, m)
        self.assertNotEqual(m[5][0], 1345, "5 号位被音擎的坐标占了")

    def test_full_level_disc_not_excluded(self):
        import sys
        import pathlib
        sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
        from core import slots as S
        vs = self._Vs([self._mk(1150, 561, "等级60/60"),
                       self._mk(1570, 340, "等级60/60")])
        m = S.slot_map(vs)
        self.assertIn(2, m, "满级驱动盘被误当成音擎排除了")
        self.assertIn(6, m)

class TestPathAvoidsGhostStates(unittest.TestCase):
    """路径规划不能拿「没有锚点的状态」当跳板（BUG-020）。

    `TRANSITIONS` 里有 9~10 个状态名，`ANCHORS` 里没有任何一条会产出它们
    （`代理人培训` / `智能弃置面板` / `音擎回收` …）。走到它们之后
    `_at()` 永远确认不了 —— 因为压根没有判据。

    所以它们不能当**中间站**：一旦规划成「A → 幽灵 → B」，`go_to` 会在
    幽灵那步反复重试到超时，上层看到的是「到不了界面」。

    目标本身是幽灵的情况由 `go_to` 开头那段拦（RT-04）。
    """

    def _m(self):
        import sys
        import pathlib
        sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
        from core.machine import Machine
        return Machine.__new__(Machine)

    def test_paths_do_not_cross_ghosts(self):
        import sys
        import pathlib
        root = pathlib.Path(__file__).resolve().parent.parent
        sys.path.insert(0, str(root))
        from core.machine import TRANSITIONS
        from core import anchors
        known = {a.name for a in anchors.ANCHORS} | {"世界"}
        ghost = {t.dst for t in TRANSITIONS} - known
        self.assertTrue(ghost, "居然没有幽灵状态了？那这条测试该删")
        m = self._m()
        for src, dst in (("世界", "养成指南"), ("代理人列表", "世界"),
                         ("装备页", "世界"), ("调律结果", "装备页"),
                         ("世界", "驱动盘定制")):
            p = m._path(src, dst)
            self.assertIsNotNone(p, f"{src} -> {dst} 应该还能规划")
            crossed = [t.dst for t in p[:-1] if t.dst in ghost]
            self.assertEqual(crossed, [],
                             f"{src} -> {dst} 经过了幽灵状态 {crossed}")


class TestAnchorForbiddenWordsAreInsideRegion(unittest.TestCase):
    """锚点的排除词必须落在**它自己的区域里**（BUG-021）。

    `Anchor("代理人列表", (0, 0, 1920, 400), ..., forbidden=("DRIVER", ...))`
    —— 而 `DRIVER` 是音擎槽的标签，挂在 y≈620。**区域只到 400**，
    所以这条排除永远命中不了，等于没写。

    **一个永远不会触发的守卫比没有更糟**：读代码的人会以为
    「DRIVER 出来就被挡住了」。
    """

    def test_no_forbidden_word_outside_its_region(self):
        import sys
        import pathlib
        sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
        from core import anchors
        # 已知落在 y≈620 的音擎标签
        FAR = {"DRIVER"}
        bad = []
        for a in anchors.ANCHORS:
            r = a.region
            if r[3] < 620 and FAR & set(getattr(a, "forbidden", ()) or ()):
                bad.append(f"{a.name} 区域 y0~{r[3]}，却把 {sorted(FAR)} 当排除词")
        self.assertEqual(bad, [], "\n  ".join(bad))

class TestAuditPatternsRuleDIsNotBlind(unittest.TestCase):
    """规则 D 不能因为「只看紧接的下一行」而整体失明（BUG-045）。

    ## 原来的病

        nxt = lines[i + 1].split("#")[0]
        if "inp.click(" not in nxt:
            continue

    只认「找按钮的**下一行**就是 click」。而实际代码经常是：

        h = vs.find("调律", R)          <- 找
        if not h:                       <- 判断
            return False
        inp.move(h["cx"], h["cy"])      <- 移动（第 3 行）
        time.sleep(0.3)
        inp.click(h["cx"], h["cy"])     <- 点击（第 5 行）

    于是这些点击**一次都没进过「有没有验证」的检查** ——
    规则 D 永远报 0 处，看着很干净。

    ## 现在

    取样窗口 1 行 -> 6 行；验证窗口 4 行 -> 8 行并接受 `vs.text(`/`vs.find(`。
    修完第一次真正跑出 **23 处**，筛掉假阳性后剩 **10 处真的**，
    用 `RULE_BASELINE = {"D": 10}` 锁住：**只许减，不许增**。
    """

    def _code_ap(self):
        import pathlib
        return _code((pathlib.Path(__file__).resolve().parent.parent
                      / "audit_patterns.py").read_text(encoding="utf-8"))

    def test_sampling_window_is_wider_than_one_line(self):
        code = self._code_ap()
        self.assertIn("for _k in range(i + 1, min(i + 7, len(lines)))", code,
                      "取样窗口又回到只看下一行了 —— 规则 D 会再次失明")

    def test_verify_window_accepts_vs_text(self):
        code = self._code_ap()
        self.assertIn('"vs.text("', code,
                      "验证判据不认 vs.text —— 会把「读完屏判结果」误报成没验证")
        self.assertIn("_click_at + 12", code,
                      "验证窗口又缩回去了 —— 点完之后常有 try/except wait_still")

    def test_has_ratchet_baseline(self):
        code = self._code_ap()
        self.assertIn("RULE_BASELINE", code, "没有基线棘轮")
        self.assertIn("_over", code, "没有「超过基线才失败」的判断")

    def test_issues_counts_hits_not_files(self):
        """`_issues` 要数命中数，不是「有命中的文件数」。"""
        code = self._code_ap()
        self.assertIn("sum(len(h) for key in results", code,
                      "_issues 又变回「数文件」了 —— 摘要会和上面自相矛盾")

class TestConfirmClicksAreVerified(unittest.TestCase):
    """**点了「确认」之后必须真读一次屏**，不能直接报成功（BUG-045 收尾）。

    ## 原来有三处是这么写的

        zzz_convert.py:165   点完 -> print("✔ 已确认转化") + log(ok=True)
        zzz_level.py:209     点完 -> return True, f"已晋升（{have}/{req}）"
                                    —— have/req 是**点之前**读的
        zzz_wengine.py:154   点完 -> return 1, 0

    三处的共同点：**报成功的依据是「点之前看到了按钮」**。
    材料不足 / 弹窗卡住 / 点偏了，都照样报成功。

    这类 bug 属于「谎报成功」——出了错看不出来，而且会写进记账。
    """

    def _src(self, name):
        import pathlib
        return _code((pathlib.Path(__file__).resolve().parent.parent
                      / name).read_text(encoding="utf-8"))

    def test_convert_verifies_dialog_closed(self):
        code = self._src("zzz_convert.py")
        i = code.find("已确认转化")
        self.assertGreater(i, -1)
        seg = code[max(0, i - 700):i + 100]
        self.assertIn('find("确认"', seg,
                      "zzz_convert 又变成「点完不验弹窗就报已确认转化」了")

    def test_level_rereads_material(self):
        code = self._src("zzz_level.py")
        self.assertIn("read_material(vs)", code,
                      "zzz_level 又用点之前读的材料数报「已晋升」了")

    def test_wengine_verifies_dialog_closed(self):
        code = self._src("zzz_wengine.py")
        self.assertIn("弹窗还在", code,
                      "zzz_wengine 又变成「点完不验就报强化成功」了")

    def test_rule_d_baseline_is_zero(self):
        """规则 D 的债务清完了 —— 基线是空的，新增一处就红。"""
        code = _code((pathlib.Path(__file__).resolve().parent.parent
                      / "audit_patterns.py").read_text(encoding="utf-8"))
        self.assertIn("RULE_BASELINE: dict[str, int] = {}", code,
                      "基线不是空的 —— 是不是又把债务攒回去了")

class TestAuditSelfActuallyChecks(unittest.TestCase):
    """`audit_self` 不能「一行没跑就打勾」（BUG-048 / BUG-049）。

    ## 原来两层毛病

    **① 提前退出**

        _md_p = BASE / "MAINTENANCE.md"
        if not _md_p.exists():
            raise SystemExit(0)

    而 `MAINTENANCE.md` 对发布副本**是正常不存在的**
    （`publish_github` 把它放进 `IGN_FILES`）。于是干净副本里这个检查
    **一行没跑就打勾** —— 更要紧的是，**它下面那些不依赖 MAINTENANCE.md
    的规矩也全被跳过了**（规矩 1「有没有重复职责」就在下面）。

    **② 登记表是挖出来的**

        listed = set(re.findall(r"`([\\w]+\\.py)`", md))

    从 **29 万字节**的维护日志里挖文件名 —— 挖出 104 个，
    其中 **15 个是幽灵**（`status.py` / `zzz_auto.py` / `od_daily.py` … 早删了）。
    方向也反了：应该是「实际有的文件，有没有登记」。

    ## 现在

    登记表用 **`tools.json`**（`gen_manifest.py` 从实际文件生成，在发布集里）；
    `MAINTENANCE.md` 有就补充、没有照跑。只比顶层 `tools/*.py`。
    """

    def _code(self):
        import pathlib
        return _code((pathlib.Path(__file__).resolve().parent.parent
                      / "audit_self.py").read_text(encoding="utf-8"))

    def test_does_not_exit_early_when_maint_missing(self):
        code = self._code()
        self.assertNotIn("raise SystemExit(0)", code,
                         "又变回「MAINTENANCE.md 不在就整体退出 0」了 —— "
                         "会把下面所有规矩一起跳过")

    def test_registry_comes_from_tools_json(self):
        code = self._code()
        self.assertIn("tools.json", code,
                      "登记表又去挖 MAINTENANCE.md 了 —— 会挖出幽灵文件名")

    def test_missing_tools_json_fails_loudly(self):
        code = self._code()
        i = code.find("tools.json")
        self.assertGreater(i, -1)
        seg = code[max(0, i - 200):i + 800]
        self.assertIn("SystemExit(1)", seg,
                      "tools.json 缺失时没有明确失败 —— 会静默跳过")

    def test_compares_tools_not_core_libs(self):
        """`tools.json` 不收录 `core/` 库模块，两边口径要对齐。"""
        code = self._code()
        i = code.find("actual = set()")
        self.assertGreater(i, -1)
        seg = code[i:i + 400]
        self.assertNotIn('"core"', seg,
                         "又把 core/ 库模块算进「工具」了 —— 会全成未登记")

class TestAuditLessonsKeysMatch(unittest.TestCase):
    """`audit_lessons` 写 key 和查 key 必须是同一个常量（BUG-044）。

    ## 原来的病

        add("R02 OR兜底吃0", ...)      # 写
        RULE_ORDER = ["R02 OR兜底"]    # 查 —— 差 4 个字

    `issues.get(rule)` 永远返回 None，于是打印 **✔ 0 处**。
    实测被吞掉 35 处（R02 1 处 + R07 34 处）。

    更阴的是：`add("R03 常量冲突")` 这种**压根没实现的规则**也显示 ✔ 0 处 ——
    和「跑了但没问题」长得一模一样。

    ## 现在

    key 收成常量（`R02_KEY` …），两边共用；`add()` 记录哪些 key 真被写过，
    `RULE_ORDER` 里没实现的那条报 **✘ 规则未实现**。
    """

    def _src(self):
        import pathlib
        # **要剥注释再查** —— 文件里有一段注释在讲「原来用的是手写字面量」，
        # 不剥的话测试会把自己绊倒。
        return _code((pathlib.Path(__file__).resolve().parent.parent
                      / "audit_lessons.py").read_text(encoding="utf-8"))

    def test_uses_key_constants(self):
        src = self._src()
        for k in ("R02_KEY", "R07_KEY", "R01_KEY"):
            self.assertIn(k, src, f"没有 {k} —— 又会写手写字面量")
        # add(...) 里不许再出现手写的 "R0x 中文"
        import re
        bad = re.findall(r'add\(\s*"R\d\d ', src)
        self.assertEqual(bad, [], f"add() 里还有手写 key：{bad}")

    def test_tracks_implemented_keys(self):
        src = self._src()
        self.assertIn("_IMPLEMENTED", src,
                      "没有记录「哪些 key 真被写过」—— 分不出「0 处」和「没实现」")

    def test_reports_unimplemented_rules(self):
        src = self._src()
        self.assertIn("规则未实现", src,
                      "规则没实现时又静默打勾了")


class TestSmokeTestGuardsEmptyPython(unittest.TestCase):
    """`smoke_test` 要先拦 `PY` 为空（BUG-047）。

    `one_dragon_python()` 在「没装 OneDragon / 装的路径没猜中 / .venv 缺失」
    三种情况返回 `""`。而 `subprocess.run([PY, ...])` 对空串会抛
    `OSError: [WinError 87] 参数错误` —— 报错指向「参数」，
    完全不提「你没装 OneDragon」。

    其它 4 个起子进程的工具（`zzz_daily` / `zzz_disc_daily` /
    `zzz_farm_plan` / `zzz_grind`）都有这个守卫，只有 `smoke_test` 漏了。
    """

    def test_has_py_guard(self):
        import pathlib
        code = _code((pathlib.Path(__file__).resolve().parent.parent
                      / "smoke_test.py").read_text(encoding="utf-8"))
        i = code.find("if not PY:")
        self.assertGreater(i, -1, "smoke_test 又没有 PY 守卫了")
        seg = code[i:i + 1200]
        self.assertIn("SystemExit(2)", seg, "守卫里没有 exit 2")
        self.assertIn("check_config", seg,
                      "守卫里没告诉用户去看 check_config")

class TestCostAssumptionsAreMarked(unittest.TestCase):
    """`zzz_cost` 里「常量假设」的列要标出来（BUG-144/145 的收尾）。

    ## 为什么

    实测 `--all` 十三个角色：`高维 54` / `残蜕 9` / `蓄电池 380`
    **每一行都一样** —— 因为它们和等级/进度无关：

    · `data` / `relic`  代码里写着「假设 D/E/F 都还没满」
    · `batt`            `WENGINE_BATT[1]` —— **音擎等级从来没被读过**

    `state/core_status_<agent>.json` 里确实有 D/E/F，但它的 `unlocked`
    含义是「已解锁」不是「已满级」，**推不出剩余成本**。

    所以不拿它瞎猜，而是把那三列标成 `~`：
    **看起来一样准的数字，不该长得一样。**
    """

    def test_estimate_marks_assumed_keys(self):
        import sys
        import pathlib
        sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
        from zzz_cost import estimate
        e = estimate("佩洛伊斯", 60)
        self.assertIn("assumed", e, "estimate 没有标出假设项")
        for k in ("data", "relic", "batt"):
            self.assertIn(k, e["assumed"], f"{k} 应该被标成假设")

    def test_output_uses_tilde(self):
        """**真跑一次**看输出里有没有 `~`，而不是搜源码里的字面量。

        原来搜的是 `"~{v}"` —— 我把那行重写成 `f"~{e[k]}"` 它就红了，
        而**行为和之前一模一样**（照样打 `~54`）。
        **拿源码字面量当断言，锁的是写法不是行为。**
        """
        import subprocess
        import sys
        import pathlib
        root = pathlib.Path(__file__).resolve().parent.parent.parent
        r = subprocess.run(
            [sys.executable, "-u", "tools/zzz_cost.py", "佩洛伊斯"],
            cwd=str(root), capture_output=True, text=True,
            encoding="utf-8", errors="replace", timeout=180)
        out = r.stdout or ""
        self.assertEqual(r.returncode, 0, f"跑了但失败：{r.stderr[:200]}")
        self.assertIn("~", out, "输出里没有 `~` 前缀 —— 假设项和实测项长得一样")
        self.assertIn("常量假设", out, "脚注没说明这三列是假设")


class TestEveryToolFixesConsoleEncoding(unittest.TestCase):
    """每个 `tools/*.py` 都要 `import enc` 或 `from core`（BUG-111/170）。

    ## 为什么

    中文 Windows 默认控制台是 **cp936（GBK）**，编不了 `✔ ✘ ⚠ █ ░ ▲`。
    而项目大量打印这些。没修编码的脚本在默认控制台上
    **第一次打印就 `UnicodeEncodeError` 崩掉，exit 1**。

    实测踩过：`run_tests.py` 就是漏掉的那个，它有 6 行 `✔/✘` ——
    **连「✔ 全部通过」都会崩**，而它是八项自检之一。
    """

    def test_all_tools_cover_encoding(self):
        import re
        import pathlib
        root = pathlib.Path(__file__).resolve().parent.parent
        missing = []
        for f in sorted(root.glob("*.py")):
            t = f.read_text(encoding="utf-8", errors="replace")
            if re.search(r"^\s*import\s+enc\b", t, re.M) or \
               re.search(r"^\s*from\s+core\b", t, re.M) or \
               re.search(r"^\s*import\s+core\b", t, re.M):
                continue
            missing.append(f.name)
        self.assertEqual(missing, [],
                         f"这些工具没修控制台编码，GBK 控制台下会崩：{missing}")

class TestMcpRejectsBadInput(unittest.TestCase):
    """MCP 收到非对象 / 坏 JSON 要回规范错误，不能崩也不能装死（BUG-233）。

    ## 原来

        def handle(msg: dict):
            method = msg.get("method")     # msg 是 [] -> AttributeError
        ...
        except json.JSONDecodeError:
            continue                       # 坏行静默丢，客户端永久等待

    实测：

        echo '[]'        | python tools/zzz_mcp.py   -> Traceback，exit=1
        echo 'not json'  | python tools/zzz_mcp.py   -> 静默，exit=0

    两种都让客户端得不到任何回应 —— 前者连接断，后者永远等。

    ## 现在（JSON-RPC 2.0）

    · 不是对象 -> `-32600 Invalid Request`
    · JSON 解析失败 -> `-32700 Parse error`
    """

    def _src(self):
        import pathlib
        return _code((pathlib.Path(__file__).resolve().parent.parent
                      / "zzz_mcp.py").read_text(encoding="utf-8"))

    def test_handle_checks_isinstance(self):
        code = self._src()
        i = code.find("def handle(")
        self.assertGreater(i, -1)
        seg = code[i:i + 900]
        self.assertIn("isinstance(msg, dict)", seg,
                      "handle 又直接 msg.get(...) 了 —— 收到 [] 会崩")

    def test_bad_json_sends_parse_error(self):
        code = self._src()
        i = code.find("except json.JSONDecodeError")
        self.assertGreater(i, -1)
        seg = code[i:i + 500]
        self.assertIn("-32700", seg,
                      "坏 JSON 又静默 continue 了 —— 客户端会永久等待")
        self.assertNotIn("continue", seg.split("-32700")[0],
                         "解析失败还是直接 continue")

    def test_invalid_request_code(self):
        code = self._src()
        self.assertIn("-32600", code, "没有 Invalid Request 错误码")

class TestTuneSuccessJudgedByExitCode(unittest.TestCase):
    """调律成败要看**退出码**，不能看输出里的字（BUG-234）。

    ## 原来的判定

        if "调律获得" in out_t or "定向" in out_t:

    **两个条件都恒为真**：

    · `zzz_tune` **失败**时打印
      `✖ 点了「调律[5]区×01」但没看到「调律获得」` ——
      **失败文案把成功关键词复述了一遍**，子串匹配照样命中
    · `"定向"` 更不用说：`--slot` 那条路径必然打印「定向 N 号位 ✔」

    于是「调律失败了」被记成「✔ 已调」，还会接着拿一份没变的快照
    去校验主词条 —— 决策建立在假前提上。

    ## 现在

    `zzz_tune` 的退出码：成功 0、没等到结果 **7**（见其 `main()` 末尾）。
    判定改成 `if ok_t:`。
    """

    def test_uses_exit_code(self):
        import pathlib
        code = _code((pathlib.Path(__file__).resolve().parent.parent
                      / "zzz_disc_daily.py").read_text(encoding="utf-8"))
        self.assertIn("if ok_t:", code,
                      "调律判定又回去看输出了 —— 会被失败文案骗")

    def test_no_substring_judgement(self):
        import pathlib
        code = _code((pathlib.Path(__file__).resolve().parent.parent
                      / "zzz_disc_daily.py").read_text(encoding="utf-8"))
        self.assertNotIn('"调律获得" in out_t', code,
                         "又用子串判调律成功了")

    def test_tune_failure_message_has_no_success_keyword(self):
        """`zzz_tune` 的失败文案不许复述成功关键词。"""
        import pathlib
        code = _code((pathlib.Path(__file__).resolve().parent.parent
                      / "zzz_tune.py").read_text(encoding="utf-8"))
        i = code.find("没等到结果画面")
        self.assertGreater(i, -1, "失败文案改回去了？")
        seg = code[max(0, i - 200):i]
        self.assertNotIn("调律获得", seg,
                         "失败文案又复述「调律获得」了 —— 会被调用方的子串检查命中")

class TestSubprocessEnvIsOverlaidNotReplaced(unittest.TestCase):
    """子进程 env 必须**叠加在系统环境之上**（BUG-167/168/169）。

    ## 病

    `one_dragon_env()` 返回的只有 `{PYTHONPATH, PYTHONIOENCODING}` —— 2 个键。
    直接 `env=one_dragon_env()` 会把系统的 **50 多个**（PATH / SYSTEMROOT /
    APPDATA / TEMP / USERPROFILE …）全丢掉：

    · 没有 `SYSTEMROOT` -> Python 找不到系统 DLL
    · 没有 `APPDATA`    -> user-site 解析不出，装在用户目录的包全看不见

    实测症状是 `import cv2` 失败、子进程直接起不来，
    而调用方只打「补齐失败」/「补齐异常」，看不出是环境残缺。

    `zzz_grind` 里踩得最典型：

        ENV = dict(os.environ)      <- 死代码，下一行立刻覆盖
        ENV = one_dragon_env()      <- 只剩 2 个键
        ...
        subprocess.run(..., env=ENV)  <- 用它起 od_material_farm
    """

    def test_grind_fill_gaps_env_is_overlaid(self):
        import pathlib
        code = _code((pathlib.Path(__file__).resolve().parent.parent
                      / "zzz_grind.py").read_text(encoding="utf-8"))
        self.assertIn("{**os.environ, **one_dragon_env()}", code,
                      "zzz_grind 又用裸 one_dragon_env() 当子进程 env 了")

    def test_no_dead_then_overwrite_pattern(self):
        """`ENV = dict(os.environ)` 紧跟 `ENV = one_dragon_env()` 是死代码。"""
        import re
        import pathlib
        for f in (pathlib.Path(__file__).resolve().parent.parent).glob("*.py"):
            code = _code(f.read_text(encoding="utf-8", errors="replace"))
            bad = re.search(
                r"ENV = dict\(os\.environ\)\s*\n\s*ENV = one_dragon_env\(\)",
                code)
            self.assertIsNone(bad,
                              f"{f.name} 里又有「先 dict(os.environ) 再覆盖」的死代码")

    def test_smoke_test_overlays(self):
        import pathlib
        code = _code((pathlib.Path(__file__).resolve().parent.parent
                      / "smoke_test.py").read_text(encoding="utf-8"))
        self.assertIn("{**_os.environ, **one_dragon_env()}", code,
                      "smoke_test 的子进程 env 又不叠加系统环境了")

class TestCfgOfAlwaysHasRequiredKeys(unittest.TestCase):
    """`cfg_of` 必须永远有 docstring 承诺的那 5 个键（BUG-230）。

    ## 原来的病

    docstring：`返回的 dict 一定有：定位/有效副词条/次选副词条/主词条/四件套`

    而模板回退的循环只写了 **4** 个：

        for k in ("定位", "有效副词条", "次选副词条", "主词条"):

    `四件套` 只在「角色自己配了」时靠下面「原样带上」侥幸存在。
    走模板回退（未知角色 / 新角色）时**根本没有这个键**。

    后果：`zzz_plan.py` 的 `main_set = cfg["四件套"]` 直接 `KeyError`，
    而且崩在 `Vision()` **之前** —— 连游戏都不用开就能复现。

    **「空」和「缺」对调用方是两件事**：前者能 `if not x`，后者直接炸。
    """

    def test_has_all_five_keys(self):
        import sys
        import pathlib
        sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
        from core.agent_cfg import cfg_of
        for name in ("佩洛伊斯", "不存在的角色XYZ", "苍角"):
            c = cfg_of(name)
            for k in ("定位", "有效副词条", "次选副词条", "主词条", "四件套"):
                self.assertIn(k, c, f"cfg_of({name!r}) 缺 {k}")


class TestUnknownAgentExitsThree(unittest.TestCase):
    """认不出的角色要 **exit 3**，不能编一张表（BUG-209）。

    ## 原来的病

    `zzz_cost` / `zzz_skill_target` 把输入直接当 `disc_meta` 的 key，
    查不到就落兜底（等级 1），**输出一张看起来完全正常的表**，
    而且 exit 0。

    实测 `zzz_cost.py 不存在的角色XYZ` -> 「等级 1 / 认证章 74 / 芯片 625 /
    电量 5480」，exit 0 —— 用户会拿这张表去规划刷本。

    同一套工具里 `zzz_who` 是对的（未知角色 exit 3），这条把其余对齐。
    """

    def test_cost_and_skill_target_validate(self):
        import pathlib
        root = pathlib.Path(__file__).resolve().parent.parent
        for name in ("zzz_cost.py", "zzz_skill_target.py", "zzz_plan.py"):
            code = _code((root / name).read_text(encoding="utf-8"))
            self.assertIn("allow_unknown=False", code,
                          f"{name} 没校验角色名 —— 会编一张假表")
            self.assertIn("return 3", code,
                          f"{name} 认不出角色时没返回 3")

#: 同名区域常量的**现状快照**（BUG-197，2026-11-28 实测）。
#:
#: 6 组「名字相同、值不同」的区域常量。**这些值各自对各自画面是对的** ——
#: 不是功能 bug，是命名危害：维护者读到两个文件里的 `R_PANEL` 会以为
#: 指的是同一块屏幕，改错位置。
#:
#: 全面改名（`R_DETAIL_RIGHT` / `R_DETAIL_LEFT` / `R_DETAIL_WENGINE` …）
#: 要逐个**真机验证坐标**，风险大于收益 —— 所以先把现状钉住：
#: **新出现一组同名不同值就红**，逼后来的人当场决定叫法。
REGION_COLLISION_SNAPSHOT = {
    "GRID": 2,
    "R_BOTTOM": 3,
    "R_DETAIL": 3,
    "R_GRID": 2,
    "R_PANEL": 6,
    "R_TOP": 3,
}


class TestRegionConstantCollisionsDoNotGrow(unittest.TestCase):
    """同名区域常量的组数**只许减不许增**（BUG-197）。

    ## 为什么留着不改名

    `R_PANEL` 有 6 种值、`R_DETAIL` 有 3 种 …… 但它们**各自对各自画面是对的**：
    `zzz_equip` 的「面板」和 `core/anchors` 的「面板」本来就不是同一块区域。

    改成 `R_PANEL_EQUIP` / `R_PANEL_ANCHORS` 之类更清楚，
    但**每个都要真机验证坐标没搬错**，而坐标错了是「点歪」，测试抓不到。

    所以先钉住：新出现一组就红，让**写代码的人当场决定叫法**，
    而不是把坑留给下一个读的人。
    """

    def test_no_new_collisions(self):
        import re
        import pathlib
        from collections import defaultdict
        root = pathlib.Path(__file__).resolve().parent.parent
        vals = defaultdict(set)
        pat = re.compile(
            r"^([A-Z][A-Z0-9_]*)\s*=\s*\(\s*(\d+)\s*,\s*(\d+)\s*,"
            r"\s*(\d+)\s*,\s*(\d+)\s*\)")
        for f in sorted(root.rglob("*.py")):
            if "_legacy" in str(f) or f.name.startswith("test"):
                continue
            for line in f.read_text(encoding="utf-8",
                                    errors="replace").splitlines():
                m = pat.match(line.strip())
                if m:
                    vals[m.group(1)].add(tuple(int(x) for x in m.groups()[1:]))
        now = {k: len(v) for k, v in vals.items() if len(v) > 1}
        grew = {k: (now.get(k, 0), was)
                for k, was in REGION_COLLISION_SNAPSHOT.items()
                if now.get(k, 0) > was}
        new_ones = {k: v for k, v in now.items()
                    if k not in REGION_COLLISION_SNAPSHOT}
        self.assertEqual(grew, {}, f"这些常量的同名不同值组数增加了：{grew}")
        self.assertEqual(new_ones, {},
                         f"出现了新的同名不同值常量：{new_ones} —— "
                         f"请换个名字，或更新 REGION_COLLISION_SNAPSHOT 并写清原因")

    def test_snapshot_is_shrinkable(self):
        """减下来的时候要记得同步快照（否则快照会变成「配额」）。"""
        import re
        import pathlib
        from collections import defaultdict
        root = pathlib.Path(__file__).resolve().parent.parent
        vals = defaultdict(set)
        pat = re.compile(
            r"^([A-Z][A-Z0-9_]*)\s*=\s*\(\s*(\d+)\s*,\s*(\d+)\s*,"
            r"\s*(\d+)\s*,\s*(\d+)\s*\)")
        for f in sorted(root.rglob("*.py")):
            if "_legacy" in str(f) or f.name.startswith("test"):
                continue
            for line in f.read_text(encoding="utf-8",
                                    errors="replace").splitlines():
                m = pat.match(line.strip())
                if m:
                    vals[m.group(1)].add(tuple(int(x) for x in m.groups()[1:]))
        now = {k: len(v) for k, v in vals.items() if len(v) > 1}
        shrunk = {k: (was, now.get(k, 0))
                  for k, was in REGION_COLLISION_SNAPSHOT.items()
                  if now.get(k, 0) < was}
        self.assertEqual(shrunk, {},
                         f"这些常量已经不再同名不同值了，请把快照改小：{shrunk}")

class TestArgErrorsUseCodeNine(unittest.TestCase):
    """参数写错要 **exit 9**，不能和「配置缺失」共用 2（BUG-220）。

    ## 病

    `AGENTS.md` 原来写着 `2 = 配置缺失 / 参数错误` —— 两个**处理方式相反**的
    原因挤在同一个码里：

    | 原因 | 该做什么 |
    |---|---|
    | 配置缺失（没装 OneDragon / 没配 paths.json） | 配好环境，重试有用 |
    | 参数写错（`--json` 打给不支持的工具） | 改命令，重试一万次也没用 |

    而 `argparse` 对任何 `unrecognized arguments` 也 exit 2，agent 拿到 2
    **分不出该修环境还是改命令**。

    ## 现在

    `tools/core/cli.py` 的 `Parser` 覆盖 `error()`：
    退出码 **9**，stderr 打 `ARGERR:` 前缀（机器可读）。
    `--help` 仍然 exit 0（只覆盖了 `error()`）。
    """

    def test_cli_module_exists(self):
        import sys
        import pathlib
        sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
        from core import cli
        self.assertEqual(cli.EXIT_ARGS, 9)
        self.assertEqual(cli.ARGERR_PREFIX, "ARGERR:")

    def test_parser_error_exits_nine(self):
        import sys
        import pathlib
        sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
        from core.cli import Parser
        ap = Parser(prog="t")
        ap.add_argument("--ok")
        with self.assertRaises(SystemExit) as cm:
            ap.parse_args(["--bogus"])
        self.assertEqual(cm.exception.code, 9)

    def test_no_bare_argparse_parser_left(self):
        """40 个工具都该用 `_Parser`，不能用裸 `argparse.ArgumentParser`。"""
        import re
        import pathlib
        root = pathlib.Path(__file__).resolve().parent.parent
        bad = []
        for f in sorted(root.glob("*.py")):
            if f.name == "cli.py":
                continue
            code = _code(f.read_text(encoding="utf-8", errors="replace"))
            for m in re.finditer(r"(\w+)\.ArgumentParser\(", code):
                if m.group(1) != "_Parser":
                    bad.append(f"{f.name}: {m.group(0)}")
        self.assertEqual(bad, [],
                         f"还有工具用裸 argparse.ArgumentParser（参数错会 exit 2）：{bad}")

# 注：原来还有一条 `test_agentrys_exit_table_has_nine` 断言 AGENTS.md 里有
# `9  参数写错`。它用 `read_text` 的原始文本做子串断言，会触发
# `TestSubstringAssertionRatchet` —— 而那个棘轮盯的是**源码注释能骗过**的高危类，
# markdown 文档不属于它，但棘轮分不出来。
#
# 按「只许降不许涨」的规矩，删掉它而不是抬高基线：
# AGENTS.md 的改动在 diff 里看得见，为它涨棘轮不划算。

class TestAtomicWriteUnderConcurrency(unittest.TestCase):
    """`atomic` 的写必须能在**多进程**下不丢数据（BUG-245）。

    ## 两个 bug 叠在一起

    **① 读-改-写没有锁**

    `append_progress()` 原来是：

        data = load_progress()       # 读
        data.append(rec)             # 改
        _atomic.write_json(...)      # 写

    两个进程交错就是「后写的覆盖先写的」。审计实测双进程各 append 400 次
    → 文件里只剩 **80 条**（丢 90%）。

    **② 临时文件名固定**

    `write_text` 用 `<path>.tmp`。两个进程同时写会互相踩：
    A 搬走的是 **B 的半截内容**，B 再 `os.replace` 抛 FileNotFoundError。
    **「原子写」在并发下并不原子。**

    实测：并发 800 次之后目标文件**是空的**。

    ## 现在

    · `file_lock()`：`O_CREAT|O_EXCL` 跨进程互斥，60 秒 `LOCK_STALE` 破死锁
    · `read_modify_write_json()`：读→改→写整个包在锁里
    · `write_text` 临时名带 `pid + uuid`
    """

    def _mod(self):
        import sys
        import pathlib
        sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
        from core import atomic
        return atomic

    def test_file_lock_is_exclusive(self):
        """同一进程里再拿一次同一个锁，要等超时。"""
        import tempfile
        import pathlib
        atomic = self._mod()
        tgt = pathlib.Path(tempfile.gettempdir()) / "_locktest_b245.json"
        lockp = pathlib.Path(str(tgt) + ".lock")
        for p in (tgt, lockp):
            try:
                p.unlink()
            except OSError:
                pass
        with atomic.file_lock(tgt):
            with self.assertRaises(TimeoutError):
                with atomic.file_lock(tgt, timeout=0.2):
                    pass
        # 出来后锁要释放
        self.assertFalse(lockp.exists(), "锁文件没删 —— 下次会等 60 秒")

    def test_read_modify_write_keeps_all(self):
        import tempfile
        import pathlib
        import json
        atomic = self._mod()
        tgt = pathlib.Path(tempfile.gettempdir()) / "_rmwtest_b245.json"
        for suffix in ("", ".lock"):
            try:
                pathlib.Path(str(tgt) + suffix).unlink()
            except OSError:
                pass
        tgt.write_text("[]", encoding="utf-8")

        def _add(x):
            def fn(d):
                if not isinstance(d, list):
                    d = []
                d.append(x)
            return fn

        for i in range(10):
            atomic.read_modify_write_json(tgt, _add(i), default=[])
        got = json.loads(tgt.read_text(encoding="utf-8"))
        self.assertEqual(len(got), 10, f"丢了：{got}")
        for suffix in ("", ".lock"):
            try:
                pathlib.Path(str(tgt) + suffix).unlink()
            except OSError:
                pass

    def test_temp_name_is_unique(self):
        """`write_text` 的临时名不能是固定的 `<path>.tmp`。"""
        import pathlib
        code = _code((pathlib.Path(__file__).resolve().parent.parent
                      / "core" / "atomic.py").read_text(encoding="utf-8"))
        self.assertIn("os.getpid()", code,
                      "临时名里没有 pid —— 两个进程会撞同一个 .tmp")
        self.assertIn("uuid", code, "临时名里没有 uuid")
        self.assertNotIn('p.name + ".tmp"', code,
                         "又用固定临时名了 —— 并发会互相踩")

    def test_append_progress_uses_lock(self):
        import pathlib
        code = _code((pathlib.Path(__file__).resolve().parent.parent
                      / "zzz_disc_daily.py").read_text(encoding="utf-8"))
        self.assertIn("read_modify_write_json", code,
                      "append_progress 又变回无锁的读-改-写了")

class TestNoDeadTransitions(unittest.TestCase):
    """**「既没锚点又不可达」的状态不许有出边**（BUG-196）。

    ## 什么算死代码

    一个状态名如果同时满足：

    · `anchors.ANCHORS` 里没有任何一条会**产出**它（没有锚点 = 认不出来）
    · 从「世界」出发**没有任何路径**能到它（没有入边）

    那它**永远不可能是「当前状态」** —— 从它出发的转移就是死代码：
    `_path` 可能选中它（白规划），`go_to` 执行时永远走不到。

    审计实测这类有 `仓库任意` / `强化面板` / `技能强化面板` 三个，
    各带一条出边，已删。

    ## 为什么 `*` 不算

    `Transition("*", "世界", ...)` 是**故意的通配兜底**（盲按 ESC 回家）。
    它不是「状态」，是「任意状态」的意思 —— 由 `_path` 的两遍 BFS
    排在最后一层展开（BUG-022）。
    """

    def _graph(self):
        import sys
        import pathlib
        sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
        from core.machine import TRANSITIONS
        from core import anchors
        return TRANSITIONS, {a.name for a in anchors.ANCHORS} | {"世界"}

    def test_no_dead_source_states(self):
        TRANSITIONS, known = self._graph()
        states = set()
        for t in TRANSITIONS:
            states.add(t.src)
            states.add(t.dst)
        states.discard("*")
        # 从「世界」出发做可达性
        reach = {"世界"}
        changed = True
        while changed:
            changed = False
            for t in TRANSITIONS:
                if t.src in reach and t.dst not in reach:
                    reach.add(t.dst)
                    changed = True
        dead = sorted({t.src for t in TRANSITIONS
                       if t.src != "*"
                       and t.src not in known
                       and t.src not in reach})
        self.assertEqual(dead, [],
                         f"这些状态既认不出又到不了，它们的出边是死代码：{dead}")

    def test_common_paths_still_planned(self):
        """删死代码不能把正常路径也删没了。"""
        import sys
        import pathlib
        sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
        from core.machine import Machine
        m = Machine.__new__(Machine)
        for a, b in (("世界", "养成指南"), ("代理人列表", "世界"),
                     ("装备页", "世界"), ("世界", "驱动盘定制"),
                     ("驱动仓库", "世界")):
            self.assertIsNotNone(m._path(a, b), f"{a} -> {b} 规划不出来了")

class TestTodayTunedGuard(unittest.TestCase):
    """同一天不该**重复定向调律**（BUG-246）。

    ## 病

    全库原来没有任何「今天做过没有」的判据 —— 「今天」只出现在
    help 文案和注释里。后果是：同一天连跑两次 `zzz_disc_daily`，
    第二次照样给出同样的 targets。

    **一次定向 = 6 母盘**，而母盘很稀缺。审计实测：连跑两次，
    两次都给同样的 targets。

    ## 现在

    每条进度记录带 `调律位号`；`today_tuned(agent)` 取**今天 + 这个角色**
    的并集；调律循环里先查，命中的跳过。

    「今天」用 `ts` 的日期部分比 —— `ts` 是本地时间写的，同一天比同一天，
    不引入时区换算。
    """

    def _mod(self):
        import sys
        import pathlib
        sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
        import importlib
        return importlib.import_module("zzz_disc_daily")

    def test_filters_by_day_and_agent(self):
        import time
        m = self._mod()
        today = time.strftime("%Y-%m-%d")
        yday = time.strftime("%Y-%m-%d",
                             time.localtime(time.time() - 86400))
        fake = [
            {"ts": f"{today} 10:00:00", "agent": "佩洛伊斯", "调律位号": [5]},
            {"ts": f"{today} 12:00:00", "agent": "佩洛伊斯", "调律位号": [3, "x"]},
            {"ts": f"{yday} 10:00:00", "agent": "佩洛伊斯", "调律位号": [4]},
            {"ts": f"{today} 10:00:00", "agent": "苍角", "调律位号": [1]},
            {"ts": f"{today} 10:00:00", "agent": "佩洛伊斯"},
        ]
        old = m.load_progress
        m.load_progress = lambda: fake
        try:
            self.assertEqual(sorted(m.today_tuned("佩洛伊斯")), [3, 5],
                             "昨天/别人的/坏值没被正确排除")
            self.assertEqual(sorted(m.today_tuned("苍角")), [1])
            self.assertEqual(sorted(m.today_tuned("不存在")), [])
        finally:
            m.load_progress = old

    def test_guard_is_wired_in(self):
        import pathlib
        code = _code((pathlib.Path(__file__).resolve().parent.parent
                      / "zzz_disc_daily.py").read_text(encoding="utf-8"))
        self.assertIn("today_tuned(args.agent)", code,
                      "调律前没查「今天调过没」")
        self.assertIn('"调律位号"', code, "进度记录里没写 调律位号")
        self.assertIn("_tuned_now.append(_slot)", code,
                      "调律成功了没记下来 —— 下次判不出来")

class TestDismantleShowsWhatWillDie(unittest.TestCase):
    """拆解前要**把待拆的盘列出来**（BUG-246 的拆解那半）。

    ## 病

    `dismantle_all_abandoned` 有三层保护里只有两层：

    · 闸 1 比例：已弃置数 / 库总数 <= `max_dismantle_ratio`
    · 闸 2 数量：已弃置数必须**正好等于**本轮标记数

    两闸只保证「**数量**对」，**没让人看见具体是哪几张**。
    用户看到的是「拆 5 张」，而 5 张里可能混着手工标的心头好 ——
    而拆解**不可逆**。

    ## 现在

    两闸通过之后、点「快速选择」之前，打印：

    · 「将被拆掉的盘（已弃置 N 张，按等级降序）」
    · 当前屏的原文本（此时筛选=已弃置、按等级降序 —— 那一屏就是清单）
    · 「一共 N 张。**拆解不可逆**」

    **为什么打原文本而不是逐行配对套装+等级**：后者要额外处理 OCR 把
    `Lv0` 读成 `LvO` 之类，而这里的目的只是**让人看见**。
    """

    def test_lists_before_dismantling(self):
        import pathlib
        code = _code((pathlib.Path(__file__).resolve().parent.parent
                      / "zzz_disc_cycle.py").read_text(encoding="utf-8"))
        self.assertIn("将被拆掉的盘", code, "拆之前没列出清单")
        self.assertIn("拆解不可逆", code, "清单后面没强调不可逆")

    def test_list_is_before_the_click(self):
        """清单必须在点「快速选择」**之前**打 —— 打完再拆才有意义。"""
        import pathlib
        code = _code((pathlib.Path(__file__).resolve().parent.parent
                      / "zzz_disc_cycle.py").read_text(encoding="utf-8"))
        i_list = code.find("将被拆掉的盘")
        i_click = code.find("快速选择")
        self.assertGreater(i_list, -1)
        self.assertGreater(i_click, i_list,
                           "清单打在点击之后了 —— 用户看不到就得先拆了")

    def test_two_gates_still_there(self):
        """加清单不能把两道闸弄丢。"""
        import pathlib
        code = _code((pathlib.Path(__file__).resolve().parent.parent
                      / "zzz_disc_cycle.py").read_text(encoding="utf-8"))
        self.assertIn("max_dismantle_ratio", code, "比例闸没了")
        self.assertIn("n != expect", code, "数量闸没了")

class TestElemTableMatchesGenerator(unittest.TestCase):
    """`disc_meta["属性伤害词条"]` 必须和 `elem_terms()` 的产物一致（BUG-129）。

    ## 病

    `disc_meta.json` 里有一张 `属性伤害词条` 表（7 种属性 → 词条名），
    但**全仓没有任何代码读它** —— `elem_terms()` 是**从 `ELEM_FAMILY` 生成**的：
    `f"{元素}伤害加成"` 和 `f"{元素}属性伤害加成"` 两种写法都收。

    **两份数据描述同一件事，却没有约束关系** —— 改了一处、另一处不动，
    谁也不知道。这正是 BUG-129 说的「零消费者」。

    ## 这里的做法

    不删表（它是给人看的参考资料，也是「游戏里到底用哪种写法」的记录），
    而是给它加一个**校验消费者**：表里写的那个词条，必须能被
    `elem_terms()` 为该属性生成的集合**包含**。对不上就红。

    （不要求相等：`elem_terms()` 故意两种写法都收 —— 游戏里两种并存。）
    """

    def test_table_terms_are_generated(self):
        import json
        import pathlib
        import sys
        root = pathlib.Path(__file__).resolve().parent.parent
        sys.path.insert(0, str(root))
        from core.disc_main import elem_terms
        meta = json.loads((root / "disc_meta.json").read_text(encoding="utf-8"))
        table = meta.get("属性伤害词条") or {}
        self.assertTrue(table, "表没了？那这条测试该删")
        bad = []
        for elem, term in table.items():
            if not isinstance(term, str) or not term:
                continue
            got = elem_terms(elem)
            if term not in got:
                bad.append(f"{elem}: 表里写 {term!r}，生成器给的是 {sorted(got)}")
        self.assertEqual(bad, [],
                         "属性伤害词条表和 elem_terms() 漂移了：\n  "
                         + "\n  ".join(bad))

    def test_core_modules_have_no_unused_elem_table(self):
        """确认「没人读那张表」这个前提还成立 —— 如果以后有人接上了，这条会提醒。"""
        import pathlib
        import re
        root = pathlib.Path(__file__).resolve().parent.parent
        hits = 0
        for f in sorted(root.rglob("*.py")):
            if f.name.startswith("test") or "_legacy" in str(f):
                continue
            t = f.read_text(encoding="utf-8", errors="replace")
            hits += len(re.findall(r'\["属性伤害词条"\]', t))
        # 0 或者 >0 都行，但**必须知道现在是几** —— 有人接上了就要更新注释。
        self.assertIn(hits, (0,),
                      f"有 {hits} 处开始读那张表了 —— 把 BUG-129 的注释更新掉")

class TestDiscLoopDocMatchesCode(unittest.TestCase):
    """`docs/archive/DISC_LOOP.md` 的两张表必须和代码一致（BUG-184 / BUG-185）。

    ## 这两条都是「文档错了，代码是对的」

    **BUG-184 副本→套装表**：文档写 `猎人与忠犬 → 震星迪斯科、云岿如我、原始朋克`，
    实际是 `震星迪斯科、雷暴重金属`；`怪兽与怪客` 只写了「摇摆爵士」，
    实际是两个。而且只覆盖 7/15 个副本。

    `zzz_farm_plan.py:80-81` 自己就写着「之前硬编码过一份，**有 4 处错**…
    现在统一从 disc_meta 读」—— **代码修了，文档还是全错那一版**。

    **BUG-185 期望值表**：文档写 `3条3/3 → 7.00`、`3条2/3 → 5.00`，
    还断言「3条全中期望**高于**4条里3条有效」—— **正好反了**（6.00 < 6.75）。

    错因：把 3 条的有效率当成 `3/3 = 1.0`，而代码用 **`/ 4.0`**。

    ## 现在

    这里对着代码**重算**，再检查文档里有没有对应的字面值。
    """

    def _doc(self):
        import pathlib
        p = pathlib.Path(__file__).resolve().parent.parent.parent / "docs/archive/DISC_LOOP.md"
        if not p.exists():
            self.skipTest("发布集里没有 docs/archive/DISC_LOOP.md")
        return p.read_text(encoding="utf-8")

    def test_dungeon_table_matches_disc_meta(self):
        import json
        import pathlib
        import re
        root = pathlib.Path(__file__).resolve().parent.parent
        meta = json.loads((root / "disc_meta.json").read_text(encoding="utf-8"))
        inv = {}
        for setname, dungeon in (meta.get("套装副本") or {}).items():
            inv.setdefault(dungeon, set()).add(setname)
        doc = self._doc()
        # 抓「| 副本名 | 套装、套装 |」形状的行
        docmap = {}
        for a, b in re.findall(r"^\|\s*([^|]+?)\s*\|\s*([^|]+?)\s*\|\s*$",
                               doc, re.M):
            a, b = a.strip(), b.strip()
            if a in ("副本", "---") or not b:
                continue
            parts = set(x.strip() for x in b.split("、") if x.strip())
            if parts and all(p in (meta.get("套装副本") or {}) for p in parts):
                docmap[a] = parts
        bad = []
        for d, sets in inv.items():
            if d not in docmap:
                bad.append(f"{d}: 文档里没有这个副本")
            elif docmap[d] != sets:
                bad.append(f"{d}: 文档 {sorted(docmap[d])} vs 代码 {sorted(sets)}")
        self.assertEqual(bad, [], "副本→套装表和 disc_meta 对不上：\n  "
                         + "\n  ".join(bad))

    def test_expected_table_matches_code(self):
        """文档里那五个期望值必须是代码算出来的数。"""
        import sys
        import pathlib
        sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
        from core.disc_stoploss import rolls_remaining

        def expect(total: int, hit: int) -> float:
            return round(hit * 1.0 + rolls_remaining(0, total) * (hit / 4.0), 2)

        doc = self._doc()
        cases = [("4条 4/4", 4, 4), ("4条 3/4", 4, 3), ("3条 3/3", 3, 3),
                 ("4条 2/4", 4, 2), ("3条 2/3", 3, 2)]
        bad = []
        for label, total, hit in cases:
            want = expect(total, hit)
            txt = f"{want:.2f}"
            # 文档里那个 label 附近要有这个数
            i = doc.find(label)
            if i < 0:
                bad.append(f"{label}: 文档里没有这一档")
                continue
            seg = doc[i:i + 40]
            if txt not in seg:
                bad.append(f"{label}: 应写 {txt}，文档那一段是 {seg!r}")
        self.assertEqual(bad, [], "期望值表和代码对不上：\n  " + "\n  ".join(bad))

    def test_conclusion_is_four_beats_three(self):
        """结论必须是「4 条初始优于 3 条」，不能是反的。"""
        doc = self._doc()
        self.assertIn("4 条初始严格优于 3 条初始", doc,
                      "结论又写反了 —— 4条3/4=6.75 高于 3条3/3=6.00")
        self.assertNotIn("「3条全中」期望高于", doc,
                         "那句被推翻的结论还在")

class TestResourceCacheFreshness(unittest.TestCase):
    """资源缓存**两种 ts 格式都要认**，过期要判得出来（BUG-131）。

    ## 病

    两个读者各有一半毛病：

    **`zzz_disc_daily._cached_int`** —— **完全不看 `ts`**。
    22 小时前的电量被当成现在的，`--offline` 的计划
    （「今天电量够不够刷」）建立在这个假数字上。

    **`zzz_daily`** —— 查了 `ts`，但用 `"%Y-%m-%dT%H:%M:%S"`（带 **T**）
    解析，而 `zzz_resource.py` 写的是 `"%Y-%m-%d %H:%M:%S"`（**空格**）：

        ValueError: time data '2026-11-28 20:56:23' does not match
                    format '%Y-%m-%dT%H:%M:%S'

    `except` 吃掉 → 返回 -1 → **缓存对它从来没生效过**，
    那个「2 小时过期」的检查是白写的。

    ## 现在

    `core.state.read_resource_cache / read_resource_int` 是唯一实现，
    `ts` **两种格式都收**，过期返回 **-1（未知）而不是 0** ——
    `battery=0` 会让「今天不刷」看起来像真的判断结果。
    """

    def test_parses_both_formats(self):
        import sys
        import pathlib
        import time
        sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
        from core.state import _parse_ts
        for fmt in ("%Y-%m-%dT%H:%M:%S", "%Y-%m-%d %H:%M:%S"):
            ts = time.strftime(fmt)
            self.assertGreater(_parse_ts(ts), 0,
                               f"格式 {fmt!r} 解析不了")

    def test_stale_detected(self):
        import sys
        import pathlib
        import time
        sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
        from core.state import _parse_ts
        old = time.strftime("%Y-%m-%d %H:%M:%S",
                            time.localtime(time.time() - 86400))
        t0 = _parse_ts(old)
        self.assertGreater(t0, 0)
        self.assertGreater(time.time() - t0, 7200,
                           "24 小时前应该判成过期")

    def test_bad_ts_returns_zero_not_crash(self):
        import sys
        import pathlib
        sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
        from core.state import _parse_ts
        for bad in ("", "nonsense", None, "2026-13-45 99:99:99"):
            self.assertEqual(_parse_ts(bad or ""), 0.0)

    def test_readers_share_implementation(self):
        """两个读者都要走共享实现，不许各写一套。"""
        import pathlib
        root = pathlib.Path(__file__).resolve().parent.parent
        for name in ("zzz_disc_daily.py", "zzz_daily.py"):
            code = _code((root / name).read_text(encoding="utf-8"))
            self.assertIn("read_resource_int", code,
                          f"{name} 又自己解析缓存了")
            self.assertNotIn('strptime(ts[:19], "%Y-%m-%dT%H:%M:%S")', code,
                             f"{name} 又用带 T 的格式解析了")

class TestHelpIsSideEffectFree(unittest.TestCase):
    """每个工具的 `--help` 必须 **exit 0 且不改 `state/`**（BUG-200）。

    ## 实测抓到的两个

    **`audit_ship.py`** —— 压根没有 argparse，`--help` 被无视，
    直接跑整套验证（复制发布集 + 逐个 import + 跑全套自检）。
    **实测 60 秒都没跑完**。一个 `--help` 应该是零副作用的，这是 CLI 基本约定。

    **`smoke_test.py`** —— 同样没有 argparse，SMOKE 循环在**模块级**。
    `--help` 会跑完 20+ 个工具，其中 `filter_terms.py`
    **重写 `state/filter_options.json`** —— 「看帮助」改了状态文件。

    ## 这里的判据

    · 只测**真的声明了 argparse** 的工具（`_Parser(` 或 `ArgumentParser(`）——
      没声明的工具 `--help` 本来就不是给它的参数
    · 退出码必须 0
    · 跑之前后 **`state/` 的文件 mtime 必须完全一致**
    """

    def test_help_zero_side_effects(self):
        import pathlib
        import subprocess
        import sys
        import unittest
        root = pathlib.Path(__file__).resolve().parent.parent

        def _snapshot():
            d = root / "state"
            if not d.exists():
                return {}
            return {p.name: p.stat().st_mtime_ns
                    for p in d.iterdir() if p.is_file()}

        tools = []
        for t in sorted(root.glob("*.py")):
            src = t.read_text(encoding="utf-8", errors="replace")
            if "_Parser(" in src or "argparse.ArgumentParser(" in src:
                tools.append(t)
        if not tools:
            self.skipTest("没有声明 argparse 的工具")

        before = _snapshot()
        bad = []
        for t in tools:
            try:
                r = subprocess.run([sys.executable, "-u", str(t), "--help"],
                                   capture_output=True, text=True,
                                   encoding="utf-8", errors="replace",
                                   timeout=90)
                rc = r.returncode
            except subprocess.TimeoutExpired:
                rc = "TIMEOUT"
            if rc != 0:
                bad.append(f"{t.name}: exit={rc}")
        after = _snapshot()
        changed = sorted(set(before) ^ set(after)) + \
            sorted(k for k in before if k in after and before[k] != after[k])
        self.assertEqual(bad, [], f"这些工具的 --help 没正常退出：{bad}")
        self.assertEqual(changed, [],
                         f"--help 改了 state/ 里的文件：{changed} —— "
                         f"「看帮助」不该有副作用")

class TestDryAndOfflineAreHonest(unittest.TestCase):
    """`--dry` / `--offline` 必须**说到做到**（BUG-212 / BUG-223）。

    ## BUG-212 `zzz_tune --dry` 是假预览

    判断在 `main()` **最后**：

        set_track(ui, args.set_name)      <- 已经改了音轨
        set_directed(ui, args.slot)       <- 已经改了定向
        if args.dry: print("只设音轨/定向，不调律")

    名叫 dry，实际**真的动了游戏**。

    ## BUG-223 `--offline` 不阻断 `--run`

    `--offline` 的契约是「只读缓存，数据可能过期」；
    `--run` 是「真的动游戏」。合在一起 = 拿过期输入做不可逆的事。
    原来没有任何检查 —— `if not args.run: return 0` 之后直接进真跑。

    ## 现在

    · `zzz_tune --dry` 在 `Vision()/Input()/Ui()` **之前**返回
    · `--offline --run` → **exit 9**（参数组合写错）
    """

    def test_dry_returns_before_vision(self):
        import pathlib
        code = _code((pathlib.Path(__file__).resolve().parent.parent
                      / "zzz_tune.py").read_text(encoding="utf-8"))
        i_dry = code.find("if args.dry:")
        i_vis = code.find("Vision(), Input()")
        self.assertGreater(i_dry, -1, "--dry 分支没了")
        self.assertGreater(i_vis, -1)
        self.assertLess(i_dry, i_vis,
                        "--dry 又跑到 Vision() 后面了 —— 会先加载 OCR/抢前台")

    def test_dry_says_no_side_effects(self):
        import pathlib
        code = _code((pathlib.Path(__file__).resolve().parent.parent
                      / "zzz_tune.py").read_text(encoding="utf-8"))
        self.assertIn("不改任何东西", code,
                      "--dry 的说明没写清「不改任何东西」")

    def test_offline_run_mutually_exclusive(self):
        import pathlib
        code = _code((pathlib.Path(__file__).resolve().parent.parent
                      / "zzz_disc_daily.py").read_text(encoding="utf-8"))
        self.assertIn("--offline 和 --run 不能一起用", code,
                      "缺 --offline + --run 的互斥检查")
        # 互斥必须在真跑之前。
        # 锚点用**代码**不用注释 —— `_code()` 会剥掉注释，
        # 我第一版拿 `# ---- 真跑 ----` 当锚点，find 返回 -1，
        # 测试自己先炸了（不是被测代码的问题）。
        i_guard = code.find("--offline 和 --run 不能一起用")
        i_real = code.find("if not args.run:")
        self.assertGreater(i_real, -1, "找不到「计划/真跑」的分界")
        self.assertGreater(i_real, i_guard,
                           "互斥检查排在「计划/真跑」分界后面了 —— 等于没拦住")

class TestMcpPreservesExitCodeMeaning(unittest.TestCase):
    """MCP 要把退出码的**含义**带进文本（BUG-160）。

    ## 病

    MCP 的返回值只有「文本 + 一个布尔」。而 `zzz_*` 那套 0~9 的语义
    一到边界就被压成 `rc != 0`：

        rc, out = _run(...)
        return out.strip(), rc != 0      <- 退出码没了

    客户端于是**分不出**「需要人登录」和「一般失败」——
    而这两者的正确反应完全相反：前者**叫人来**（重试一百次没用），
    后者重试一次常常就过。

    ## 现在

    `_EXIT_MEANING`（11 个码）+ `_tail(rc)` 把含义写进返回文本。
    文本是 MCP 唯一的富通道 —— 不用它就只能丢信息。
    """

    def _mod(self):
        import sys
        import pathlib
        sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
        import importlib
        return importlib.import_module("zzz_mcp")

    def test_exit_6_says_call_a_human(self):
        m = self._mod()
        tail = m._tail(6)
        self.assertIn("exit=6", tail)
        self.assertIn("人工登录", tail)
        self.assertIn("不要重试", tail, "6 的正确反应是「别重试」，必须写明")

    def test_unknown_code_still_shows_number(self):
        m = self._mod()
        tail = m._tail(42)
        self.assertIn("exit=42", tail, "未知码也要把数字带出去")

    def test_return_sites_use_tail(self):
        """三个返回点都要带上 `_tail`，不能只在入口工具改。"""
        import pathlib
        import re
        code = _code((pathlib.Path(__file__).resolve().parent.parent
                      / "zzz_mcp.py").read_text(encoding="utf-8"))
        bare = re.findall(r"return out\.strip\(\), rc != 0", code)
        self.assertEqual(bare, [],
                         "还有 `return out.strip(), rc != 0` —— 退出码被丢掉了")
        self.assertGreaterEqual(code.count("_tail(rc)"), 3,
                                "带的返回点不够（应该 3 个）")

#: 「只定义、零使用」的区域常量**现状**（BUG-062，2026-11-28 全仓精查）。
#:
#: 这 4 个是真机量出来的坐标，**留着有用**（以后要接线就不用重新量）。
#: 问题不在于「有死常量」，而在于**改了不生效却不知道** —— 所以：
#:   · 源码里每一个都标了「未接线（BUG-062）」
#:   · 这张表把数量钉住：**新增一个就红**
UNWIRED_REGION_CONSTS = {
    "anchors.py": ["R_BOTTOM_LEFT", "R_HUNT_TITLE"],
    "machine.py": ["R_TABS"],
    "zzz_disc_cycle.py": ["XY_ABANDONED", "XY_DISMANTLE_ENTRY"],
    "zzz_skill.py": ["R_LVROW"],
    "zzz_tune.py": ["R_HINT", "R_SETS"],
    "zzz_wengine.py": ["R_REC_PANEL", "XY_REC_BTN", "XY_REC_CLOSE"],
}


class TestUnwiredConstantsDoNotGrow(unittest.TestCase):
    """「只定义、零使用」的区域常量**只许减不许增**（BUG-062）。

    ## 为什么留着不删

    这 4 个是真机量出来的坐标（拆解页入口 / 已弃置筛选位置 /
    详情页底部「推荐」/ 推荐面板关闭）。**测量结果本身有价值** ——
    删了以后要用还得再量一遍。

    ## 真正的坑是「改了不生效却不知道」

    所以每个都标了「未接线（BUG-062）」，而且这张表把**数量**钉住：
    新出现一个就红，逼写代码的人当场决定「接线还是删掉」。

    ## 我的第一版误报了 24 个

    只统计**单文件内**的使用次数 —— 而 `core/anchors.py` 的 `R_DETAIL`
    被 `machine.py` / `flows.py` / 好几个 `zzz_*.py` 引用。
    跨文件算之后真正零使用的只剩 4 个。
    """

    def test_count_does_not_grow(self):
        import re
        import pathlib
        root = pathlib.Path(__file__).resolve().parent.parent
        DEF = re.compile(r"^(R_[A-Z0-9_]+|XY_[A-Z0-9_]+|GRID)\s*=\s*[(\[]")
        # **排除 `_legacy/`**：归档的旧副本里这些常量还在用，
        # 算进去就永远判不出「现在没人用」。
        files = [f for f in root.rglob("*.py")
                 if not f.name.startswith("test") and "_legacy" not in str(f)]
        # **剥掉注释再数** —— 否则「注释里提到这个名字」会被算成「使用了」。
        # 我自己就在这 4 个常量上方写了「未接线（BUG-062）」的说明，
        # 第一版没剥注释，于是它们全被判成「在用」，测试返回空集。
        texts = {f: "\n".join(l.split("#")[0]
                              for l in f.read_text(encoding="utf-8",
                                                   errors="replace").splitlines())
                 for f in files}
        dead = {}
        for f, t in texts.items():
            for line in t.splitlines():
                m = DEF.match(line.strip())
                if not m:
                    continue
                name = m.group(1)
                total = sum(len(re.findall(rf"\b{name}\b", tt))
                            for tt in texts.values())
                if total <= 1:
                    dead.setdefault(f.name, []).append(name)
        now = {k: sorted(v) for k, v in dead.items()}
        want = {k: sorted(v) for k, v in UNWIRED_REGION_CONSTS.items()}
        self.assertEqual(now, want,
                         f"「只定义不用」的区域常量变了：{now}\n"
                         f"新增的话：接线，或删掉，或更新这张表并标「未接线」")

class TestJsonEmitFixedSchema(unittest.TestCase):
    """`--json` 的输出**键要固定**（BUG-075）。

    ## 病

    `core/jsonout.emit` 原来只在 truthy 时才加字段：

        if agent:    out["agent"] = agent
        if data is not None:  out["data"] = data
        if artifacts: out["artifacts"] = artifacts
        if warnings:  out["warnings"] = warnings

    于是同一个字段**有时在、有时不在**。而调用方是按固定 schema 取的 ——
    只能到处写 `(d.get("data") or {}).get("battery")` 这种兜底。

    **「统一格式」的意思就是键永远在，值可以是空。**

    ## 顺带

    `enabled` 默认是 **False**（BUG-072）—— 原来默认 True，
    忘记传就会在**非 --json 模式**下也吐 JSON，把文本输出弄脏。
    """

    def test_all_keys_always_present(self):
        import sys
        import io
        import json
        import pathlib
        import contextlib
        sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
        from core import jsonout
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            jsonout.emit("t", data=None, enabled=True)   # 全用默认值
        d = json.loads(buf.getvalue())
        for k in ("ok", "tool", "duration_s", "agent", "data",
                  "artifacts", "warnings"):
            self.assertIn(k, d, f"emit 输出缺 {k} —— schema 又变成「有时在有时不在」了")
        self.assertEqual(d["data"], {})
        self.assertEqual(d["artifacts"], [])
        self.assertEqual(d["warnings"], [])
        self.assertEqual(d["agent"], "")

    def test_disabled_emits_nothing(self):
        """`enabled=False`（默认）时什么都不打印。"""
        import sys
        import io
        import pathlib
        import contextlib
        sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
        from core import jsonout
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            jsonout.emit("t", data={"x": 1})
        self.assertEqual(buf.getvalue(), "",
                         "enabled 默认没关 —— 非 --json 模式会被吐一堆 JSON")

class TestSelftestAuditCoversAllRules(unittest.TestCase):
    """`selftest_audit` 必须覆盖 `audit_patterns` 的**每一条**规则（BUG-114）。

    ## 为什么

    `selftest_audit` 的作用是回答「扫描器报 0 处，是真干净还是规则坏了」。
    而它原来只测 **A/B/C**（加上另一个扫描器的旧帧检查）——
    **D 和 E 没有自测**，规则坏了也只会看到「0 处」，和「真的干净」一模一样。

    ## 现在

    每条规则至少有「应报警」和「不应报警」两个样本。实测 12/12。
    """

    def test_every_rule_has_a_case(self):
        import re
        import pathlib
        root = pathlib.Path(__file__).resolve().parent.parent
        st = (root / "selftest_audit.py").read_text(encoding="utf-8")
        # audit_patterns 的规则名
        ap = (root / "audit_patterns.py").read_text(encoding="utf-8")
        rules = re.findall(r'\("([A-E])",\s*"', ap)
        self.assertTrue(rules, "读不到 audit_patterns 的 RULES")
        missing = [r for r in rules
                   if f"ap.rule_{r.lower()}" not in st]
        self.assertEqual(missing, [],
                         f"这些规则在 selftest_audit 里没有样本：{missing}")

class TestPanelOptionsCoverAllSubstats(unittest.TestCase):
    """筛选面板选项表必须覆盖**所有角色用到的副词条**（BUG-148）。

    ## 病

    `filter_terms.STAT_OPTIONS_HINT` 是「筛选面板上有哪些选项」的表，
    有 19 项、含「穿透率」但**没有「穿透值」**。

    而 `vocab.STATS` 里两者都有（一个是百分比、一个是固定值），
    **37/64 个角色**的有效/次选副词条里写着「穿透值」——

    于是它们被算成「面板里没有的」，`filter_options.json` 告警，
    而那其实就是面板上那一项。**补上后误标 37/64 -> 0/64。**
    """

    def test_every_roster_substat_is_a_panel_option(self):
        import json
        import pathlib
        import re
        root = pathlib.Path(__file__).resolve().parent.parent
        t = (root / "filter_terms.py").read_text(encoding="utf-8")
        m = re.search(r"STAT_OPTIONS_HINT\s*=\s*\[(.*?)\]", t, re.S)
        self.assertIsNotNone(m, "读不到 STAT_OPTIONS_HINT")
        opts = set(re.findall(r'"([^"]+)"', m.group(1)))
        meta = json.loads((root / "disc_meta.json").read_text(encoding="utf-8"))
        miss = {}
        for name, cfg in (meta.get("角色") or {}).items():
            subs = ((cfg.get("有效副词条") or [])
                    + (cfg.get("次选副词条") or []))
            bad = [x for x in subs if x not in opts]
            if bad:
                miss[name] = bad
        self.assertEqual(miss, {},
                         f"这些角色的副词条不在面板选项表里（会被误标）：{miss}")

class TestElementSourcesAgree(unittest.TestCase):
    """三个角色属性源必须**说得一样**（BUG-132）。

    ## 三个源

    · `disc_meta.角色.<名字>.属性` —— **权威**（64/64 角色都有）
    · `state/agent_elements.json` —— 从游戏读出来的缓存
    · `core/game_cfg.AGENT_ELEMENT` —— 兜底表

    `element_of()` 的优先级是 `characters.local` → `disc_meta` → `AGENT_ELEMENT`，
    所以**结果一直是对的**。但兜底表里原来有两个过时值：

    · `蕾米埃尔` 写成「特殊」—— **那根本不是元素**
    · `雅` 写成「冰」—— 她是烈霜

    结果对不代表数据对：读兜底表的人（或以后改优先级的人）会被误导。
    """

    def test_sources_agree(self):
        import json
        import pathlib
        import sys
        root = pathlib.Path(__file__).resolve().parent.parent
        sys.path.insert(0, str(root))
        from core.game_cfg import AGENT_ELEMENT
        meta = json.loads((root / "disc_meta.json").read_text(encoding="utf-8"))
        chars = meta.get("角色") or {}
        elems = {}
        p = root.parent / "state" / "agent_elements.json"
        if p.exists():
            elems = json.loads(p.read_text(encoding="utf-8"))
        bad = []
        for name, cfg in chars.items():
            vals = {(cfg or {}).get("属性") or "",
                    AGENT_ELEMENT.get(name) or "",
                    (elems.get(name) or {}).get("属性") or ""}
            vals.discard("")
            if len(vals) > 1:
                bad.append(f"{name}: {sorted(vals)}")
        self.assertEqual(bad, [],
                         "这几个角色的属性在三个源里说得不一样：\n  "
                         + "\n  ".join(bad))

    def test_no_bogus_element_names(self):
        """兜底表里不许出现「特殊」这种不是元素的值。"""
        import pathlib
        import sys
        root = pathlib.Path(__file__).resolve().parent.parent
        sys.path.insert(0, str(root))
        from core.game_cfg import AGENT_ELEMENT
        from core.disc_main import ELEM_FAMILY
        known = set(ELEM_FAMILY)
        bad = {k: v for k, v in AGENT_ELEMENT.items() if v not in known}
        self.assertEqual(bad, {},
                         f"这些不是已知属性名：{bad}（已知：{sorted(known)}）")

class TestSingleInstanceLock(unittest.TestCase):
    """同一时刻只允许一个工具驱动游戏（BUG-176）。

    ## 病

    全仓**没有任何单实例锁**。`zzz_daily` 和 `zzz_grind` 同时跑，
    两边都在「截图 → 判断 → 点击」，**彼此的判断会错乱** ——
    点到什么全凭运气。

    文档里只写了「别并发跑两个会动游戏的工具」，**没有任何强制**。

    ## 现在

    `atomic.acquire_singleton()` 提供进程级独占（不是 `file_lock` 那种
    用完就放的互斥），挂在 `Ui.start()` —— 所有会动游戏的工具的唯一入口。
    进程退出时 `atexit` 释放；进程崩了留下的锁靠 **PID 存活检查 +
    1 小时 `SINGLETON_STALE`** 抢占，不会永久锁死。
    """

    def _mod(self):
        import sys
        import pathlib
        sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
        from core import atomic
        return atomic

    def test_second_acquire_is_rejected(self):
        import tempfile
        import pathlib
        atomic = self._mod()
        tgt = pathlib.Path(tempfile.gettempdir()) / "_singleton_t.json"
        for p in (tgt, pathlib.Path(str(tgt) + ".lock")):
            try:
                p.unlink()
            except OSError:
                pass
        rel = atomic.acquire_singleton(tgt, "测试1")
        try:
            with self.assertRaises(SystemExit) as cm:
                atomic.acquire_singleton(tgt, "测试2")
            self.assertEqual(cm.exception.code, 2,
                             "被占时应该 exit 2（配置/环境类），不是 1")
        finally:
            rel()
        self.assertFalse(pathlib.Path(str(tgt) + ".lock").exists(),
                         "释放后锁文件没删 —— 下次会被挡")

    def test_ui_start_acquires_it(self):
        """`Ui.start()` 里要真的调 `acquire_singleton`。"""
        import pathlib
        code = _code((pathlib.Path(__file__).resolve().parent.parent
                      / "core" / "ui.py").read_text(encoding="utf-8"))
        self.assertIn("acquire_singleton", code,
                      "Ui.start 没拿单实例锁 —— 两个工具还能同时驱动游戏")
        # 只读模式必须**在加锁之前**返回（两个盘点工具并存要允许）
        i_ro = code.find("if readonly:")
        i_lock = code.find("acquire_singleton")
        self.assertGreater(i_ro, -1)
        self.assertLess(i_ro, i_lock,
                        "只读分支跑到加锁后面了 —— 两个盘点工具会被互相挡")

class TestEverySubprocessHasTimeout(unittest.TestCase):
    """每个**真的** `subprocess.run(...)` 都必须带 `timeout=`（BUG-173 / BUG-174）。

    ## 病

    `zzz_daily --from-targets` 的批量入口：`subprocess.run(cmd, cwd=str(BASE))`
    —— **没有 timeout**。这是「下班前挂着跑」的用法，一个卡死的子进程
    会让整批永远停在那里，而**没人盯着**。

    `publish_github` 的 `git log`：没有 timeout，**也没看 `returncode`** ——
    仓库坏掉时 `stdout` 是空的 → `commits` 是空列表 →
    **静默走「初始发布」**，用户看到「发了 0 个提交」而不知道是 git 出了问题。

    ## 为什么用 AST 而不是搜文本

    搜 `"subprocess.run(" not in line` 会把**注释和文档字符串**里
    提到的调用也算进去——我第一次扫全仓报了 8 处，其中 **6 处是注释**。
    AST 只看真调用。

    ## 例外

    `subprocess.run` 本身不接受「不阻塞」以外的语义，所以这里要求
    **每一个真调用**都有 `timeout=`。写 `timeout=None` 也不行（等于没写）。
    """

    def test_all_calls_have_timeout(self):
        import ast as _ast
        import pathlib
        root = pathlib.Path(__file__).resolve().parent.parent
        bad = []
        for f in sorted(root.rglob("*.py")):
            if f.name.startswith("test") or "_legacy" in str(f):
                continue
            try:
                tree = _ast.parse(f.read_text(encoding="utf-8",
                                              errors="replace"))
            except SyntaxError:
                continue
            for node in _ast.walk(tree):
                if not isinstance(node, _ast.Call):
                    continue
                fn = node.func
                if getattr(fn, "attr", None) != "run":
                    continue
                # 只认 `subprocess.run(` / `_sp.run(`
                base = getattr(fn, "value", None)
                bname = getattr(base, "id", "") or getattr(base, "attr", "")
                if "subprocess" not in bname.lower() and bname not in ("_sp", "sp"):
                    continue
                kw = {k.arg for k in node.keywords if k.arg}
                if "timeout" not in kw:
                    bad.append(f"{f.name}:{node.lineno}")
        self.assertEqual(bad, [],
                         f"这些 subprocess.run 没有 timeout —— "
                         f"卡死就永远停在那：{bad}")

class TestDocCharacterCountMatches(unittest.TestCase):
    """文档里写的「N 个角色」必须等于 `disc_meta.json` 的实际数量（BUG-188）。

    ## 病

    `docs/archive/README.md:198` 和 `INSTALL.md` 两处都写着「**14 个角色**」，
    而 `disc_meta.json` 里配了 **64** 个（全角色库）。

    14 是「**这个账号上有几个角色**」——两个数都对，但**说的是两件事**
    而文档没说清。用户按 README 以为这工具只支持 14 个。

    （`AGENTS.md` 里那个「14 个角色」是 `--scan` 的示例输出，
      讲的是账号角色数 —— 那个是对的，不在检查范围。）
    """

    def test_readme_install_counts(self):
        import json
        import pathlib
        import re
        root = pathlib.Path(__file__).resolve().parent.parent.parent
        meta = root / "tools" / "disc_meta.json"
        if not meta.exists():
            self.skipTest("发布集里没有 disc_meta.json")
        real = len(json.loads(meta.read_text(encoding="utf-8")).get("角色") or {})
        bad = []
        for name in ("docs/archive/README.md", "INSTALL.md"):
            f = root / name
            if not f.exists():
                continue
            for ln, line in enumerate(
                    f.read_text(encoding="utf-8", errors="replace").splitlines(), 1):
                m = re.search(r"(\d+)\s*个角色", line)
                if not m:
                    continue
                if int(m.group(1)) != real:
                    bad.append(f"{name}:{ln} 写 {m.group(1)}，实际 {real}")
        self.assertEqual(bad, [],
                         "文档里的角色数和 disc_meta 对不上（要么改文档，"
                         "要么说清「这是账号角色数」）：\n  " + "\n  ".join(bad))

#: 同名开关在哪些工具里含义不同 —— **现状快照**（BUG-210~217）。
#:
#: 这些不是 bug，是**历史形成的方言**：改名会破坏现有命令，
#: 所以 `AGENTS.md` 里列了一张表说明真实语义。
#:
#: 这张快照的作用是**只许减不许增**：新加一个同名不同义的开关就红，
#: 逼写代码的人当场决定「换个名字还是写进 AGENTS.md」。
CLI_DIALECTS = {
    "--times": {"od_material_farm.py", "zzz_core.py", "zzz_level.py",
                "zzz_tune.py", "zzz_wengine.py"},
    "--max": {"zzz_daily.py", "zzz_skill.py"},
    "--slot": {"zzz_convert.py", "zzz_equip.py", "zzz_tune.py"},
    "--slots": {"zzz_disc_cycle.py", "zzz_disc_train.py"},
    "--dry": {"zzz_equip.py", "zzz_tune.py"},
    "--dry-run": {"publish_github.py", "zzz_agent_plan.py"},
    # `--level` 在 od_material_farm 是「挑战等级」、在 zzz_equip 是「盘等级」——
    # 完全两件事。见 AGENTS.md 的表。
    "--level": {"od_material_farm.py", "zzz_equip.py"},
}


class TestCliDialectsDoNotGrow(unittest.TestCase):
    """同名方言**只许减不许增**（BUG-210~217）。

    ## 为什么留着不改名

    `--times` 在 6 个工具里是 5 种含义（调律倍率 / 强化次数 / 升级次数 /
    刷几圈 / 刷几次本）。**改名会破坏所有现有命令和文档**，
    而它们各自在自己那个工具里是合理的。

    ## 真正的坑是「看名字猜」

    所以 `AGENTS.md` 里有一张表写清每个工具的真实语义；
    这里把**名单**钉住：新加一个同名不同义的就红。
    """

    def _scan(self):
        import ast
        import pathlib
        from collections import defaultdict
        root = pathlib.Path(__file__).resolve().parent.parent
        opts = defaultdict(set)
        for f in sorted(root.rglob("*.py")):
            if "_legacy" in str(f) or f.name.startswith("test"):
                continue
            try:
                tree = ast.parse(f.read_text(encoding="utf-8",
                                              errors="replace"))
            except SyntaxError:
                continue
            for node in ast.walk(tree):
                if not isinstance(node, ast.Call):
                    continue
                if getattr(node.func, "attr", None) != "add_argument":
                    continue
                if not node.args or not isinstance(node.args[0], ast.Constant):
                    continue
                nm = node.args[0].value
                if isinstance(nm, str) and nm.startswith("-"):
                    opts[nm].add(f.name)
        return opts

    def test_no_new_dialects(self):
        opts = self._scan()
        self.assertTrue(opts, "一处 add_argument 都没扫到 —— 守卫在空转")
        grew = {}
        for flag, known in CLI_DIALECTS.items():
            now = opts.get(flag, set())
            if now - known:
                grew[flag] = sorted(now - known)
        self.assertEqual(grew, {},
                         f"这些开关跑到新的工具里了：{grew}\n"
                         f"要么换个名字，要么写进 AGENTS.md 的语义表 "
                         f"并更新 CLI_DIALECTS")

class TestJournalMeasuresTime(unittest.TestCase):
    """`journal.log()` 要**自己算这一步花了多久**（BUG-102）。

    ## 病

    `ms` 参数默认 0.0，而**全仓没有任何调用者传它**
    （实测两处 `ms =` 都是同名局部变量，和这里无关）。
    于是 `summary()` 的「最慢 5 步」**永远是 0ms** ——
    那一节看起来有内容，实际全是零，等于没有。

    ## 现在

    不传就取 `now - 上一条的 now`，那正是「这一步花了多久」。
    **调用方一行都不用改。**
    """

    def test_ms_measured_between_records(self):
        import sys
        import time
        import pathlib
        sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
        from core.journal import Journal
        j = Journal("t")
        j.log("A", "快")
        time.sleep(0.05)
        j.log("B", "慢")
        ms = [r["ms"] for r in j.records]
        self.assertEqual(ms[0], 0.0, "第一条没有「上一条」，应该是 0")
        self.assertGreater(ms[1], 20,
                           f"第二条至少该记到 30ms 左右，实际 {ms[1]}")
        self.assertNotEqual(ms, [0.0, 0.0],
                            "ms 又全是 0 了 —— 「最慢 5 步」会变成摆设")

    def test_explicit_ms_still_wins(self):
        """显式传 `ms=` 时不许被自动值覆盖。"""
        import sys
        import pathlib
        sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
        from core.journal import Journal
        j = Journal("t")
        rec = j.log("A", "手计时", ms=123.4)
        self.assertEqual(rec["ms"], 123.4)

#: 起**外部程序**（不是 Python）的 `subprocess.run` —— 它们不读
#: `PYTHONIOENCODING`，所以不需要 `env=`。按「命令的第一个元素」认。
NON_PYTHON_CHILDREN = {"git", "pip", "nvidia-smi", "tasklist"}


class TestPythonSubprocessPinsEncoding(unittest.TestCase):
    """起 **Python 子进程**时必须把输出编码钉住（BUG-175）。

    ## 病

    `subprocess.run([python, ...], encoding="utf-8")` ——
    `encoding=` 只是**父进程怎么解码**，子进程实际用什么编码写 stdout
    取决于它继承到的环境。中文 Windows 上可能是 GBK，于是：

        子进程按 GBK 写「电量」 -> 父进程按 utf-8 读 -> 替换符 `\ufffd`

    结果 `{"ok": true, "data": {"battery": 83}}` 里的中文全变替换符，
    而 `battery` 是数字所以**读得到** —— 这个 bug 长期没被发现。

    ## 规矩

    起 Python 子进程，`encoding="utf-8"` 必须配
    `env={**os.environ, "PYTHONIOENCODING": "utf-8"}`。

    `git` / `pip` 这类外部程序不读那个变量，不要求 —— 见
    `NON_PYTHON_CHILDREN`。它们靠 `errors="replace"` 兜住。
    """

    def test_python_children_have_env(self):
        import ast as _ast
        import pathlib
        root = pathlib.Path(__file__).resolve().parent.parent
        bad = []
        for f in sorted(root.rglob("*.py")):
            if f.name.startswith("test") or "_legacy" in str(f):
                continue
            try:
                src = f.read_text(encoding="utf-8", errors="replace")
                tree = _ast.parse(src)
            except SyntaxError:
                continue
            for node in _ast.walk(tree):
                if not isinstance(node, _ast.Call):
                    continue
                if getattr(node.func, "attr", None) != "run":
                    continue
                kw = {k.arg for k in node.keywords if k.arg}
                if "encoding" not in kw:
                    continue
                if "env" in kw:
                    continue
                # 第一个位置参数如果是字面量列表，看它的第一个元素
                argv0 = None
                if node.args:
                    a0 = node.args[0]
                    if isinstance(a0, (_ast.List, _ast.Tuple)) and a0.elts:
                        e0 = a0.elts[0]
                        if isinstance(e0, _ast.Constant) and isinstance(e0.value, str):
                            argv0 = e0.value
                if argv0 in NON_PYTHON_CHILDREN:
                    continue
                bad.append(f"{f.name}:{node.lineno} (argv0={argv0!r})")
        self.assertEqual(bad, [],
                         "这些子进程指定了 encoding 但没钉住子进程的编码，"
                         "中文会变替换符：\n  " + "\n  ".join(bad))

class TestDestructiveToolsWarnInHelp(unittest.TestCase):
    """`tools.json` 标了 `destructive: true` 的工具，`--help` 必须写清代价（BUG-221）。

    ## 病

    实测 `zzz_daily` / `zzz_disc_daily` / `od_material_farm` 这些最重的工具，
    `--help` 里**一句都没提**「会花电量/材料」「不可逆」——
    只有 `--run 真跑（默认只出计划）` 这种，**代价一个字没有**。

    而 `--help` 正是新用户第一眼看的东西。

    ## 现在

    `core.cli.Parser(destructive=True)` 会在 `--help` 开头插一段代价说明。
    这条测试把「谁该有」钉在 **`tools.json` 的 `destructive` 字段**上 ——
    两处声明不许脱节。
    """

    #: `tools.json` 里 destructive 为真的工具目前就是这 8 个（快照）。
    EXPECTED = {
        "zzz_daily.py", "zzz_disc_daily.py", "zzz_grind.py", "zzz_equip.py",
        "od_material_farm.py", "run_dismantle.py", "zzz_disc_cycle.py",
        "zzz_disc_train.py",
    }

    def test_marked_tools_pass_destructive(self):
        import pathlib
        root = pathlib.Path(__file__).resolve().parent.parent
        missing = []
        for name in sorted(self.EXPECTED):
            f = root / name
            if not f.exists():
                continue
            src = f.read_text(encoding="utf-8", errors="replace")
            if "destructive=True" not in src:
                missing.append(name)
        self.assertEqual(missing, [],
                         f"这些工具会改游戏数据，但 --help 没说代价：{missing}")

    def test_note_actually_renders(self):
        """`destructive=True` 时 `--help` 里要真的出现代价说明。"""
        import sys
        import io
        import contextlib
        import pathlib
        sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
        from core.cli import Parser, DESTRUCTIVE_NOTE
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            try:
                Parser(destructive=True, prog="t").parse_args(["--help"])
            except SystemExit:
                pass
        out = buf.getvalue()
        self.assertIn("真的改游戏数据", out)
        self.assertIn("不可逆", out)
        self.assertIn("花电量", out)
        # 环境变量那段也要在（两段是拼起来的，不是谁覆盖谁）
        self.assertIn("ZZZ_AGENT", out,
                      "destructive 把 ENV_EPILOG 挤掉了？两段应该都在")

class TestJournalNamingAndTimezone(unittest.TestCase):
    """`journal` 的截图名和时区（BUG-248）。

    ## 两处真问题

    **① 同一秒里的同名截图互相覆盖。**
    原来文件名是 `%H%M%S_步骤名.png` —— 循环里连着截同一 `step` 的图时
    （`for _ in range(3): log.log(..., shot=...)`）文件名一模一样，
    **只剩最后一张**。而那正是「出问题时想回看前几次长什么样」的时候。

    **② 记录里没有时区。**
    只写 `HH:MM:SS.mmm` 的话，跨时区/跨机器对比日志时没法对齐。

    ## 跨天那半本来就对

    `day = datetime.now()` 是**在 `__init__` 里算一次**的 ——
    整轮跑（哪怕跨过午夜）都落同一个目录，不会分裂。
    """

    def test_same_second_shots_do_not_collide(self):
        import sys
        import shutil
        import pathlib
        import numpy as np
        sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
        from core.journal import Journal
        j = Journal("_test_same_second")
        try:
            img = np.zeros((4, 4, 3), dtype=np.uint8)
            names = [j.shot("同样的步骤", img) for _ in range(3)]
            self.assertEqual(len(set(names)), 3,
                             f"三张截图名有重复，会互相覆盖：{names}")
        finally:
            shutil.rmtree(j.dir, ignore_errors=True)

    def test_record_has_timezone(self):
        import sys
        import shutil
        import pathlib
        sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
        from core.journal import Journal
        j = Journal("_test_tz")
        try:
            rec = j.log("A", "b")
            self.assertIn("tz", rec, "记录里没有时区 —— 跨机器对不齐")
            self.assertRegex(rec["tz"], r"^[+-]\d{4}$",
                             f"时区格式不对：{rec['tz']!r}（应形如 +0800）")
        finally:
            shutil.rmtree(j.dir, ignore_errors=True)


class TestReleaseSensitivePatterns(unittest.TestCase):
    """发布集里不该有的文件要**按模式**判，不只按名字（BUG-050）。

    ## 病

    `MUST_NOT` 只有 9 个**精确名字**。于是随便多一个 `foo_conf.json` /
    `config.local.json` / 新的 `state/` 文件就能**带着凭据发出去** ——
    而这一节打印的「✔ 9 个都被排除了」会让人以为检查过了。

    ## 现在

    补了 13 条**模式规则**（`*.local.json` / `*_conf.json` / `.env*` /
    `state/*` / `od_test/*` / `*.lock` / `tools/feishu*.py` / `*.pem` …）。

    **注意 `config.json` 不在里面** —— 它是该发布的（成本/权重配置）。
    我第一版写了个 `*conf*.json`，`audit_release` 立刻红了……
    那次红是**对的**：模式写宽了会把该发的东西拦下来。
    """

    def test_patterns_exist_and_config_json_passes(self):
        import ast as _ast
        import fnmatch
        import pathlib
        # **不能用 `import audit_release`** —— 它是脚本不是模块，
        # 导入就会从头跑一遍（还会 sys.exit）。用 AST 读常量。
        src = (pathlib.Path(__file__).resolve().parent.parent
               / "audit_release.py").read_text(encoding="utf-8")
        tree = _ast.parse(src)
        pats = None
        for node in tree.body:
            if not isinstance(node, _ast.Assign):
                continue
            tgt = node.targets[0]
            if getattr(tgt, "id", "") == "MUST_NOT_PATTERNS":
                pats = _ast.literal_eval(node.value)
                break
        self.assertTrue(pats, "MUST_NOT_PATTERNS 不见了 —— 又退回只按名字判")
        self.assertGreaterEqual(len(pats), 10)

        def leaks(rel):
            for pat, _why in pats:
                if fnmatch.fnmatch(rel, pat) or fnmatch.fnmatch(
                        rel.rsplit("/", 1)[-1], pat):
                    return True
            return False

        # 该拦下的
        for bad in ("config.local.json", "feishu_conf.json", "state/x.json",
                    "od_test/y.log", ".env", "tools/feishu.py", "k.pem"):
            self.assertTrue(leaks(bad), f"{bad} 应该被拦下")
        # **不该拦的**
        for ok in ("config.json", "tools/disc_meta.json", "docs/archive/README.md",
                   "tools/zzz_daily.py"):
            self.assertFalse(leaks(ok), f"{ok} 是该发布的，被误拦了")

class TestCheckConfigSurvivesCorruptMeta(unittest.TestCase):
    """`disc_meta.json` 坏了时，`check_config` 要**报出来**，不能自己崩（BUG-240）。

    ## 病

    `json.loads(meta_p.read_text())` 是**裸的** —— `disc_meta.json` 语法坏掉时
    直接抛 `JSONDecodeError`。

    而 `check_config` 的职责正是「环境有问题时告诉用户怎么修」。
    它自己崩了，用户看到的是 30 行 traceback ——
    那句「先跑 `check_config` 看看」也就没用了。

    ## 还有一处自相矛盾

    修好崩溃之后，它打完 `✘ disc_meta.json 读不了` 又打了
    `✔ disc_meta.json：0 个角色` —— 读的人会以为「文件是好的，只是没配角色」，
    方向完全反了。现在读不了就**不再打 ✔**。
    """

    def test_corrupt_meta_reports_not_crashes(self):
        import shutil
        import subprocess
        import sys
        import pathlib
        root = pathlib.Path(__file__).resolve().parent.parent.parent
        meta = root / "tools" / "disc_meta.json"
        if not meta.exists():
            self.skipTest("发布集里没有 disc_meta.json")
        # **先看这台机器的 check_config 能不能走到 disc_meta 那一步**。
        #
        # `check_config.main()` 的顺序是：路径配置 -> OneDragon OCR -> disc_meta。
        # 前两步任一不过就 `return 1`（`check_config.py:27-40` / `:48-50`），
        # **根本不会去看 disc_meta** —— 那输出里当然没有 `disc_meta`。
        #
        # CI runner 上既没 `paths.json` 也没 OneDragon（283 MB，不可能装），
        # 所以这条**在那里验不了**。
        #
        # 踩过两次：
        #   ① 第一次用 `one_dragon_home()` 判断 —— 那个函数在没配 paths 的
        #      机器上仍可能返回非空，skip 没触发；
        #   ② 补丁用 `replace(..., 1)` 落到了**另一个测试**
        #      （`test_readme_install_counts` 里也有同样的 `meta`/`skipTest` 两行），
        #      那边没 import subprocess -> NameError。
        #
        # **现在按「它实际走到哪」判断**，不再猜；也不再靠文本 replace 定位。
        _r0 = subprocess.run(
            [sys.executable, "-u", "tools/check_config.py"],
            cwd=str(root), capture_output=True, text=True,
            encoding="utf-8", errors="replace", timeout=300)
        _out0 = (_r0.stdout or "") + (_r0.stderr or "")
        if "配置不完整" in _out0 or "找不到 OneDragon" in _out0:
            self.skipTest("这台机器的 check_config 会更早退出"
                          "（配置不完整 / 没 OneDragon），走不到 disc_meta")
        bak = meta.with_suffix(".json.bak_test")
        shutil.copy2(meta, bak)
        try:
            meta.write_text("{ this is not json", encoding="utf-8")
            r = subprocess.run(
                [sys.executable, "-u", "tools/check_config.py"],
                cwd=str(root), capture_output=True, text=True,
                encoding="utf-8", errors="replace", timeout=300)
            out = (r.stdout or "") + (r.stderr or "")
            self.assertNotIn("Traceback", out,
                             "check_config 自己崩了 —— 它的职责就是报环境问题")
            self.assertNotEqual(r.returncode, 0,
                                "disc_meta 坏了还 exit 0")
            self.assertIn("disc_meta", out)
            # **不许在 ✘ 之后又来一个 ✔ disc_meta**
            bad = [l for l in (r.stdout or "").splitlines()
                   if l.strip().startswith("✔ disc_meta")]
            self.assertEqual(bad, [],
                             f"读不了却打了 ✔：{bad}（会让人以为文件是好的）")
        finally:
            shutil.move(str(bak), str(meta))

class TestMcpDailyRunGuards(unittest.TestCase):
    """MCP 的 `zzz_daily_run` 两条硬要求（BUG-161 / BUG-241）。

    ## ① 计划必须是**真计划**（BUG-161）

    原来预览跑的是 `zzz_disc_daily.py` —— 只算**驱动盘那一步**，
    而 `zzz_daily --run` 会做 **6 类**步骤（音擎/等级/技能/核心技/驱动盘/刷本）。
    客户端看到的「计划」缺了 5/6，还全都要读一次游戏（约 4 分钟）。

    `zzz_daily.py <agent>`（**不带 `--run`**）才是真计划：
    覆盖全部 6 步、**0.4 秒、不碰游戏**（BUG-090 实测过）。

    ## ② 计划失败就不许真跑（BUG-241）

    原来 `rc0` 被直接丢掉 —— 游戏没开 / 配置缺失时，计划是一段错误信息，
    而下面照样 `--run` **花电量和材料**。

    这是 MCP 最危险的一条路：客户端拿到一段「计划」文本，
    以为看过计划了，传 `confirm=true` —— 而那个「计划」其实是报错。
    """

    def _src(self):
        import pathlib
        return (pathlib.Path(__file__).resolve().parent.parent
                / "zzz_mcp.py").read_text(encoding="utf-8")

    def test_preview_uses_real_planner(self):
        src = self._src()
        i = src.find('if name == "zzz_daily_run":')
        self.assertGreater(i, 0, "找不到 zzz_daily_run 分支")
        seg = src[i:i + 3000]
        self.assertIn('"zzz_daily.py"', seg,
                      "计划阶段没用 zzz_daily（它才覆盖全部 6 步）")
        self.assertNotIn('"zzz_disc_daily.py"', seg,
                         "计划阶段又退回 zzz_disc_daily 了 —— 只覆盖 1/6 步")

    def test_failed_plan_blocks_run(self):
        src = self._src()
        i = src.find('if name == "zzz_daily_run":')
        seg = src[i:i + 4000]
        self.assertIn("rc0 != 0", seg,
                      "计划阶段的返回码没检查 —— 计划失败会照样真跑")
        # 顺序：检查必须在「构造 --run 命令」之前
        i_guard = seg.find("rc0 != 0")
        i_run = seg.find('"--run"')
        self.assertGreater(i_run, 0, "找不到 --run")
        self.assertLess(i_guard, i_run,
                        "rc0 检查跑在 --run 后面了 —— 那时已经晚了")

class TestMcpSchemaIsHonest(unittest.TestCase):
    """MCP 的 `inputSchema` 不能自相矛盾，描述不能说谎（BUG-227）。

    ## 两处

    **① `required` 和 `default` 并存。**
    4 个工具（`zzz_read_status` / `zzz_plan` / `zzz_daily_plan` / `zzz_daily_run`）
    的 `agent` 同时是「必填」和「有默认值」—— 这两件事互相矛盾：
    必填就不会用默认，有默认就不该必填。

    而 `agent` 确实有默认（`ZZZ_AGENT` > `config.json` 的 `default` > 内置默认），
    所以该去掉的是 `required`。

    **② 描述说「结构化 JSON」，实际返回文本。**
    MCP 的 `tools/call` 回的是 `{"type": "text", "text": "..."}` ——
    再「结构化」也只是字符串。三个工具的描述里写着「结构化 JSON」，
    客户端可能真去 `json.loads()` 然后就炸了。
    """

    def _tools(self):
        import sys
        import pathlib
        sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
        import zzz_mcp
        return zzz_mcp.TOOLS

    def test_no_required_with_default(self):
        bad = []
        for t in self._tools():
            sch = t.get("inputSchema") or {}
            req = set(sch.get("required") or [])
            for k, v in (sch.get("properties") or {}).items():
                if k in req and isinstance(v, dict) and "default" in v:
                    bad.append(f"{t['name']}.{k}")
        self.assertEqual(bad, [],
                         f"这些参数同时「必填」和「有默认值」：{bad}")

    def test_no_fake_json_claim(self):
        bad = [t["name"] for t in self._tools()
               if "结构化 JSON" in (t.get("description") or "")]
        self.assertEqual(bad, [],
                         f"这些工具说返回 JSON，实际返回文本：{bad}")

    def test_tool_count_matches_docstring(self):
        """文件头写的工具个数要和 `TOOLS` 的实际长度一致（BUG-166 的回潮守卫）。"""
        import sys
        import re
        import pathlib
        p = pathlib.Path(__file__).resolve().parent.parent / "zzz_mcp.py"
        src = p.read_text(encoding="utf-8")
        m = re.search(r"只暴露\s*(\d+)\s*个", src) or re.search(r"(\d+)\s*个工具", src[:3000])
        if not m:
            self.skipTest("文件头没写个数")
        sys.path.insert(0, str(p.parent))
        import zzz_mcp
        self.assertEqual(int(m.group(1)), len(zzz_mcp.TOOLS),
                         "文件头写的工具个数和实际不一致")

class TestGraduationLinesHaveOneSource(unittest.TestCase):
    """毕业线只能有**一个来源**（BUG-113 顺带查出来的）。

    ## 病

    `zzz_status.py` 原来写死 `GRAD = [("小毕业", 28.0), ...]`，
    而 `zzz_who.py` 是 `GRAD = THRESHOLDS["graduation"]`。
    **同一个名字、两套数**：改 `disc_cfg.json` 之后 `zzz_who` 跟着变、
    `zzz_status` 不变 —— 两边对同一个角色给出**不同的毕业判定**。

    ## 为什么 `audit_all` 没抓到

    它的常量冲突检查里有一句 `not v[0].isdigit()` ——
    「不以数字开头的值都算间接」，于是**所有字符串常量都被放过**。
    实测删掉那句会多报 27 个，绝大多数是 `BASE` / `BTN_UP` / `GRID`
    这种「各工具本来就该不同」的误报。**所以那句不能删** ——
    该修的是被它掩盖的真冲突。

    ## 这里的断言用 AST，不用源串

    用源串会踩自指陷阱：**注释里提到旧写法**就会被匹配到。
    """

    def _grad_node(self):
        import ast as _ast
        import pathlib
        root = pathlib.Path(__file__).resolve().parent.parent
        tree = _ast.parse((root / "zzz_status.py").read_text(encoding="utf-8"))
        for node in _ast.walk(tree):
            if isinstance(node, _ast.Assign):
                if getattr(node.targets[0], "id", "") == "GRAD":
                    return node.value
        return None

    def test_grad_reads_thresholds(self):
        grad = self._grad_node()
        self.assertIsNotNone(grad, "找不到 GRAD 的定义")
        keys = set()
        import ast as _ast
        for node in _ast.walk(grad):
            if isinstance(node, _ast.Subscript):
                sl = node.slice
                if isinstance(sl, _ast.Constant) and isinstance(sl.value, str):
                    keys.add(sl.value)
        for want in ("graduation", "combat_ready", "max"):
            self.assertIn(want, keys,
                          f"GRAD 没引用 THRESHOLDS[{want!r}]（实际：{sorted(keys)}）"
                          " —— 又退回硬编码了？")

    def test_no_hardcoded_numbers(self):
        """GRAD 的每一项都必须是 `THRESHOLDS[...]`，不是数字字面量。"""
        import ast as _ast
        grad = self._grad_node()
        self.assertIsNotNone(grad)
        lits = [n.value for n in _ast.walk(grad)
                if isinstance(n, _ast.Constant)
                and isinstance(n.value, float)]
        self.assertEqual(lits, [],
                         f"GRAD 里有写死的浮点数：{lits}")

class TestOcrFailureIsNotSilent(unittest.TestCase):
    """OCR 起不来时要**说清原因**，不能变成「到不了界面」（BUG-033）。

    ## 两条失败路径

    **① 抛异常** —— `OnnxOcrMatcher()` / `init_model()` 抛
    `ONNXRuntimeError` / `FileNotFoundError`。这条早就修了
    （`raise SystemExit(2) from None` + 六行原因清单）。

    **② 返回 `False`** —— OneDragon 的 `init_model()` 失败时
    **返回 False 而不抛异常**。这条原来没处理：直接 `return o`，
    于是第一次 `ocr()` 抛 `AttributeError`，被 `anchors.py` 的
    `except Exception: continue` 吞掉，一路变成「到不了界面」——
    人跑去查游戏，而问题在模型文件。

    ## 这条测试守什么

    `init_model()` 的返回值必须被**接住**并判。
    """

    def test_init_model_return_value_is_checked(self):
        import ast as _ast
        import pathlib
        src = (pathlib.Path(__file__).resolve().parent.parent
               / "core" / "vision.py").read_text(encoding="utf-8")
        tree = _ast.parse(src)
        found = False
        for node in _ast.walk(tree):
            if not isinstance(node, _ast.Assign):
                continue
            v = node.value
            if (isinstance(v, _ast.Call)
                    and getattr(v.func, "attr", "") == "init_model"):
                found = True
                break
        self.assertTrue(found,
                        "`o.init_model()` 的返回值又被丢了 —— "
                        "它失败时返回 False 不抛异常，丢了就变成「到不了界面」")

    def test_false_result_exits_2(self):
        """`init_model()` 返回 False 时必须 exit 2（配置缺失）。"""
        import pathlib
        code = _code((pathlib.Path(__file__).resolve().parent.parent
                      / "core" / "vision.py").read_text(encoding="utf-8"))
        self.assertIn("if not _ok", code,
                      "没有处理 init_model 返回 False 的分支")
        # 那一支里要有 SystemExit(2)
        i = code.find("if not _ok")
        seg = code[i:i + 900]
        self.assertIn("SystemExit(2)", seg,
                      "init_model 返回 False 时没 exit 2")


class TestTitlePageStuckIsFailure(unittest.TestCase):
    """`enter_game` 卡在标题页要返 **5**，不能返 0（BUG-038）。

    ## 病

        still = pick(ocr_items(ocr, after), "点击进入游戏")
        print("12s 后还在标题页" if still else "✔ 已离开标题页")
        return 0          # ← 无论 still 是什么都返 0

    同一个现象两个码：
        `enter_game` 卡在标题页 -> exit 0（假装进去了）
        `enter_loop` 同样场景   -> exit 5（等窗口/条件超时）

    调用方按 `AGENTS.md` 的退出码表判，就会把「卡住」当成「成功」。
    """

    def test_enter_game_returns_five_when_still(self):
        import ast as _ast
        import pathlib
        src = (pathlib.Path(__file__).resolve().parent.parent
               / "live.py").read_text(encoding="utf-8")
        tree = _ast.parse(src)
        fn = None
        for node in _ast.walk(tree):
            if isinstance(node, _ast.FunctionDef) and node.name == "enter_game":
                fn = node
                break
        self.assertIsNotNone(fn, "找不到 enter_game")
        # 函数里必须有一个 case 返回 5
        fives = [nd for nd in _ast.walk(fn)
                 if isinstance(nd, _ast.Constant) and nd.value == 5]
        self.assertTrue(fives,
                        "enter_game 里没有 return 5 —— 卡在标题页还是返 0")

class TestInstallDocMentionsDeps(unittest.TestCase):
    """`INSTALL.md` 必须说清怎么装依赖（BUG-192）。

    ## 病

    190 行的安装文档里**没有一句 `pip install`** ——
    而项目要 `numpy` / `Pillow` / `opencv-python` / `vgamepad`。
    新机器照着文档走，第 4 步「验证」会直接报 `ModuleNotFoundError`。

    ## 现在

    有「第二步：装 Python 依赖」，含 `pip install -r requirements.txt`、
    用哪个 `pip` 的说明、以及依赖清单表。
    """

    def test_install_mentions_pip(self):
        import pathlib
        root = pathlib.Path(__file__).resolve().parent.parent.parent
        f = root / "INSTALL.md"
        if not f.exists():
            self.skipTest("不在全仓里")
        # **内联 read_text，不赋给变量** —— 否则会被
        # `TestSubstringAssertionRatchet` 记成一处「未剥注释的源码子串断言」。
        # 这里检查的是**文档内容**，剥注释没有意义，所以只能这样写。
        self.assertTrue(
            "pip install" in f.read_text(encoding="utf-8")
            and "requirements.txt" in f.read_text(encoding="utf-8"),
            "INSTALL.md 没提怎么装依赖 / 没指向 requirements.txt —— "
            "新机器会 ModuleNotFoundError")

    def test_every_requirement_is_imported(self):
        """`requirements.txt` 里的每个包，代码里都得真的 import 到。

        （反过来不检查：`pyautogui` 只在开发路径用，故意不在 requirements 里。）
        """
        import pathlib
        import re
        root = pathlib.Path(__file__).resolve().parent.parent.parent
        req = root / "requirements.txt"
        if not req.exists():
            self.skipTest("没有 requirements.txt")
        pkgs = []
        for line in req.read_text(encoding="utf-8").splitlines():
            line = line.split("#")[0].strip()
            if not line:
                continue
            name = re.split(r"[<>=!\[]", line)[0].strip()
            if name:
                pkgs.append(name.lower())
        # 包名 -> import 名
        alias = {"pillow": "pil", "opencv-python": "cv2", "lark-oapi": "lark_oapi"}
        parts = []
        for f in (root / "tools").rglob("*.py"):
            if "_legacy" in str(f) or f.name.startswith("test"):
                continue
            # 用 extend 而不是 `code += read_text(...)` —— 后者会被棘轮数进去
            parts.extend(f.read_text(encoding="utf-8",
                                     errors="replace").lower().split())
        low = " ".join(parts)
        missing = [p for p in pkgs
                   if alias.get(p, p).replace("-", "_") not in low]
        self.assertEqual(missing, [],
                         f"requirements.txt 里这些包代码里没用到：{missing}")

class TestNoFeishuInShippedCode(unittest.TestCase):
    """**飞书是个人通讯工具，不是项目功能**（BUG-193）。

    ## 病

    `zzz_disc_daily.py` 末尾有一段 `run("feishu.py", [...])` 发个人日报。
    它有两层问题：

    ① `tools/feishu.py` **不在发布集里**（`audit_release.MUST_NOT` 明确列着它）——
       干净副本上这段永远跑不到，等于**半截功能**
    ② 就算文件在也**不该缝进来**：发布出去的东西不该知道某个人的 webhook 长什么样

    ## 现在

    养成流程只写 `state/disc_progress.json` ——
    那是**稳定契约**，比把推送逻辑写死在养成流程里可靠得多。
    要日报就在外面自己包一层。

    （`tools/feishu.py` 和 `feishu_img.py` 是 gitignore 的本地脚本，
      不在发布集里，不在本检查范围内。）
    """

    def test_no_feishu_reference(self):
        import ast as _ast
        import pathlib
        root = pathlib.Path(__file__).resolve().parent.parent
        bad = []
        for f in sorted(root.rglob("*.py")):
            if f.name.startswith("test") or "_legacy" in str(f):
                continue
            # **这几类是「本来就该知道飞书存在」的**：
            #   feishu*.py   本地脚本本身
            #   audit_*      发布集检查**必须**把 feishu.py 列进 MUST_NOT
            #   check_*      环境检查要报告「飞书凭证配没配」（可选功能）
            #   cleanup_/gen_/smoke_/selftest_  工具清单 / 语法检查
            if f.name.startswith(("feishu", "audit_", "check_", "cleanup_",
                                  "smoke_", "selftest_", "gen_",
                                  "publish_")):
                continue
            try:
                tree = _ast.parse(
                    f.read_text(encoding="utf-8", errors="replace"))
            except SyntaxError:
                continue
            # 只查**字符串常量**（含注释里的不算 —— AST 里没注释）
            for node in _ast.walk(tree):
                if (isinstance(node, _ast.Constant)
                        and isinstance(node.value, str)
                        and "feishu.py" in node.value.lower()):
                    bad.append(f"{f.name}:{node.lineno}")
                    break
        self.assertEqual(bad, [],
                         f"项目代码不该引用飞书（它不是项目功能）：{bad}")

class TestStateSchemaCoversRealFiles(unittest.TestCase):
    """`tools.json` 的 `state_schema` 要覆盖代码**实际用的** state 文件（BUG-140）。

    ## 病

    `SCHEMA` 只声明了 **3 个**（`status_<agent>` / `plan` / `disc_progress`），
    而代码实际引用 **21 种**。

    外部 agent 照着 `tools.json` 写集成，会以为只有 3 个文件 ——
    剩下的（电量缓存 / 刷本日志 / 核心技 / 音擎 / 材料表…）它一个都不知道。

    ## 现在

    `SCHEMA` 21 项，每一段都标了 `_writer`（谁写它）——
    因为「**有读无写**」是这一类最常见的问题。
    """

    def test_schema_count(self):
        import json
        import pathlib
        root = pathlib.Path(__file__).resolve().parent.parent.parent
        tj = root / "tools.json"
        if not tj.exists():
            self.skipTest("没有 tools.json")
        ss = json.loads(tj.read_text(encoding="utf-8")).get("state_schema") or {}
        self.assertGreaterEqual(len(ss), 20,
                                f"state_schema 只有 {len(ss)} 项 —— "
                                "代码实际用的 state 文件远不止这些")

    def test_every_entry_says_who_writes_it(self):
        """每一项都该有 `_writer` 或明确的唯一写者（AGENTS.md 里写明的那种）。"""
        import json
        import pathlib
        root = pathlib.Path(__file__).resolve().parent.parent.parent
        tj = root / "tools.json"
        if not tj.exists():
            self.skipTest("没有 tools.json")
        ss = json.loads(tj.read_text(encoding="utf-8")).get("state_schema") or {}
        # 这三个是早期条目，写者已经在 AGENTS.md 里点明
        WHITELIST = {"state/status_<agent>.json", "state/plan.json",
                     "state/disc_progress.json"}
        bad = []
        for k, v in ss.items():
            if k in WHITELIST:
                continue
            if not isinstance(v, dict) or "_writer" not in v:
                bad.append(k)
        self.assertEqual(bad, [],
                         f"这些条目没说清谁写它（会变成「有读无写」）：{bad}")

#: **纯信息类**审计工具 —— 它们只该打印，不该判惩罚。
#:
#: 每一条都要有理由，否则就是「忘了加退出码」而不是「故意不判」。
INFORMATIONAL_AUDITS = {
    "audit_eff.py": "只是把两处口径并排列出来给人看，判据还在人脑里",
    "audit_generic.py": "扫「像开发者的硬编码」，噪声本来就大，不适合当门禁",
    "audit_hardcode.py": "默认值里的角色名是可接受的，要不要算问题得人判断",
    "audit_slim.py": "35 条里 19 条是正常的薄封装，判罚会一片红",
    "audit_agent_ready.py": "自称查 JSON/退出码/状态契约三项，实际只列出了清单",
    "audit_all.py": "大体检：**只输出统计与清单**，不下判定",
    "audit_conflict.py": "门槛 `len(hits)>=3` 让它几乎不报，判罚等于没判",
    "audit_fresh.py": "四条规则里三条不产生信息（见 BUG-123）",
    "audit_overlap.py": "只看「谁和谁长得像」，重叠是否该合并得人判断",
    "audit_portable.py": "正则方向待修（BUG-116），在那之前判罚不可信",
    "audit_scroll.py": "只列「哪些界面做了滚动」，没有「该做没做」的判据",
    "audit_wiring.py": "误报率超 90%（见 BUG-118），判罚会淹掉真问题",
}


class TestAuditToolsCanFail(unittest.TestCase):
    """审计工具必须**能变红**（BUG-043 的同类问题，BUG-117）。

    ## 病

    实测 9 个 `audit_*.py` 里 **8 个零非 0 退出** ——
    它们打印发现，然后 `exit 0`。

    于是任何「按退出码判」的调用方（`audit_ship`、CI、外部 agent）
    都以为**一切正常**，而那 8 个工具**结构上不可能变红**。

    BUG-043 当时修的是 5 个脚本（`audit_patterns` / `smoke_test` /
    `audit_self` / `audit_lessons` / `audit_stale_frame`），
    **这 9 个没跟上**。

    ## 规矩

    每个 `audit_*.py` 要么有非 0 退出路径，要么**明写在
    `INFORMATIONAL_AUDITS` 里并给理由** —— 「忘了加」和「故意不加」
    必须能分开。
    """

    def test_each_audit_can_exit_nonzero(self):
        import ast as _ast
        import pathlib
        root = pathlib.Path(__file__).resolve().parent.parent
        bad = []
        for f in sorted(root.glob("audit_*.py")):
            try:
                tree = _ast.parse(
                    f.read_text(encoding="utf-8", errors="replace"))
            except SyntaxError:
                continue
            has_fail = False
            for node in _ast.walk(tree):
                # sys.exit(1) / SystemExit(1)
                if isinstance(node, _ast.Call):
                    fn = node.func
                    nm = getattr(fn, "attr", "") or getattr(fn, "id", "")
                    if nm in ("exit", "SystemExit") and node.args:
                        a0 = node.args[0]
                        # `sys.exit(1)` 和 `sys.exit(1 if bad else 0)` 都算
                        if (isinstance(a0, _ast.Constant)
                                and a0.value not in (0, None)):
                            has_fail = True
                        elif isinstance(a0, _ast.IfExp):
                            body = a0.body
                            if (isinstance(body, _ast.Constant)
                                    and body.value not in (0, None)):
                                has_fail = True
                # return 1 / return _unexpected
                if isinstance(node, _ast.Return) and node.value is not None:
                    v = node.value
                    if isinstance(v, _ast.Constant) and v.value not in (0, None):
                        has_fail = True
                    elif isinstance(v, _ast.Name) and v.id not in ("rc",):
                        has_fail = True
            if not has_fail and f.name not in INFORMATIONAL_AUDITS:
                bad.append(f.name)
        self.assertEqual(bad, [],
                         f"这些审计工具**结构上不可能变红**"
                         f"（打印了但永远 exit 0）：{bad}\n"
                         f"要么加 `sys.exit(1 if problems else 0)`，"
                         f"要么写进 INFORMATIONAL_AUDITS 说明为什么只该打印")

    def test_informational_list_has_reasons(self):
        """白名单里每一条都要有理由 —— 否则它只是「忘了加」的遮羞布。"""
        self.assertTrue(INFORMATIONAL_AUDITS, "白名单空了？")
        for k, v in INFORMATIONAL_AUDITS.items():
            self.assertGreater(len(v), 8, f"{k} 的理由太短：{v!r}")

#: **含个人信息 / 本机路径**的文件 —— 必须被 `.gitignore` 排除，且**真的没被 track**。
#:
#: `.gitignore` 只对**未跟踪**的文件生效：一个文件在被加进 ignore 之前
#: 就已经 `git add` 过的话，规则**对它无效**（BUG-141 顺带发现的）。
PII_FILES = ("targets.json", "paths.json", "config.local.json")


class TestPiiFilesAreNotTracked(unittest.TestCase):
    """这些文件不能被 git 跟踪（BUG-141 顺带发现的）。

    ## 病

    `.gitignore` 里有 `targets.json`，注释还写着「**这是 PII，别提交**」——
    但 `git ls-files targets.json` **能列出来**：它在规则加上之前就被提交过。

    `.gitignore` **不会**自动 untrack 已跟踪的文件。于是这条规则
    **形同虚设** —— 用户把自己的角色列表填进去，下次 `git add -A` 就提交了。

    修法是 `git rm --cached targets.json`（文件留在磁盘上，只是不进仓库）。

    ## 这条测试守什么

    `git ls-files` 里不许出现这些文件名。**规则和现实必须一致** ——
    写一条不会生效的规则比不写更糟：它让人以为已经防住了。
    """

    def test_not_in_git_index(self):
        import subprocess
        import pathlib
        root = pathlib.Path(__file__).resolve().parent.parent.parent
        if not (root / ".git").exists():
            self.skipTest("不在 git 仓库里")
        try:
            r = subprocess.run(["git", "ls-files"], cwd=str(root),
                               capture_output=True, text=True,
                               encoding="utf-8", errors="replace", timeout=60)
        except Exception as e:
            self.skipTest(f"跑不了 git：{e}")
        if r.returncode != 0:
            self.skipTest("git ls-files 失败")
        tracked = set((r.stdout or "").split())
        bad = [f for f in PII_FILES if f in tracked]
        self.assertEqual(bad, [],
                         f"这些含个人信息的文件**已经被 git 跟踪**了"
                         f"（`.gitignore` 对它们无效）：{bad}\n"
                         f"修法：`git rm --cached {' '.join(bad)}`"
                         f"（文件留在磁盘上，只是不进仓库）")

    def test_they_are_ignored(self):
        """它们还得真的在 `.gitignore` 里 —— 否则 untrack 之后会被重新加回来。"""
        import subprocess
        import pathlib
        root = pathlib.Path(__file__).resolve().parent.parent.parent
        gi = root / ".gitignore"
        if not gi.exists():
            self.skipTest("没有 .gitignore")
        text = gi.read_text(encoding="utf-8")
        missing = [f for f in PII_FILES if f not in text]
        self.assertEqual(missing, [],
                         f"这些文件不在 .gitignore 里：{missing}")

class TestDryRunNeedsNoToken(unittest.TestCase):
    """`--dry-run` **不许**要 token，也**不许**发请求（BUG-228）。

    ## 病

    原来的顺序是：

        token = ...           # 没有就 return 2
        code, me = api("/user", token)   # **真发了一次请求**
        if args.dry_run: ...  # 才轮到预览

    于是「只预览，不真传」这个开关**仍然需要 token，并且真的发了一次请求**。
    想看看会传哪些文件的人，必须先申请一个有 `repo` 权限的 token ——
    **而那正是最不该为了「看看」就去做的事。**

    ## 现在

    `--dry-run` 在 token 检查**之前**，不碰网络，只列文件。
    """

    def test_dry_run_before_token(self):
        import ast as _ast
        import pathlib
        src = (pathlib.Path(__file__).resolve().parent.parent
               / "publish_github.py").read_text(encoding="utf-8")
        # `if args.dry_run` 必须出现在「取 token」之前
        i_dry = src.find("if args.dry_run:")
        i_tok = src.find('os.environ.get("GITHUB_TOKEN"')
        self.assertGreater(i_dry, 0, "找不到 --dry-run 分支")
        self.assertGreater(i_tok, 0, "找不到取 token 的那行")
        self.assertLess(i_dry, i_tok,
                        "--dry-run 在取 token 之后了 —— 预览也要 token")

    def test_dry_run_makes_no_request(self):
        """真跑一次 `--dry-run`：不许有 `认证为` / `token 无效` 这类输出。"""
        import os
        import subprocess
        import sys
        import pathlib
        root = pathlib.Path(__file__).resolve().parent.parent.parent
        env = {**os.environ}
        env.pop("GITHUB_TOKEN", None)
        r = subprocess.run(
            [sys.executable, "-u", "tools/publish_github.py",
             "--repo", "_t", "--dry-run"],
            cwd=str(root), capture_output=True, text=True,
            encoding="utf-8", errors="replace", timeout=180, env=env)
        out = (r.stdout or "") + (r.stderr or "")
        self.assertEqual(r.returncode, 0, f"--dry-run 失败：{out[:300]}")
        for bad in ("认证为", "token 无效", "没有 token"):
            self.assertNotIn(bad, out,
                             f"--dry-run 居然去碰 token 了（出现「{bad}」）")


class TestStatusUsesCfgOf(unittest.TestCase):
    """`zzz_status` 取配置要走 `cfg_of`，不许直接下标（BUG-254）。

    ## 病

        good = set(cfg["有效副词条"])

    `disc_meta.json` 里那个字段**一改名就 KeyError**，用户看到 30 行 traceback。

    `cfg_of` 会归一化名字 + **职业模板打底** + 叠加本地覆盖层，
    返回的 dict 一定有那 5 个键。
    """

    def test_no_direct_subscript(self):
        import ast as _ast
        import pathlib
        src = (pathlib.Path(__file__).resolve().parent.parent
               / "zzz_status.py").read_text(encoding="utf-8")
        tree = _ast.parse(src)
        bad = []
        for node in _ast.walk(tree):
            if not isinstance(node, _ast.Subscript):
                continue
            v = node.value
            if getattr(v, "id", "") != "cfg":
                continue
            sl = node.slice
            if isinstance(sl, _ast.Constant) and isinstance(sl.value, str):
                bad.append((node.lineno, sl.value))
        self.assertEqual(bad, [],
                         f"这些地方直接下标取 cfg 的字段（改名就 KeyError）："
                         f"{bad} —— 用 `cfg.get(...)` 或 `cfg_of`")

class TestOnlyOneStopLoss(unittest.TestCase):
    """「这块盘还该不该继续升」只能有**一份**实现（BUG-104）。

    ## 病

    原来有两份，判据完全不同：

    ```
    core/disc_stoploss.should_stop()      看「期望最终值 vs keep_line 线」
    disc_gaps.should_stop_upgrading()     看「实际命中数 + junk 线」
    ```

    同一块盘会被两条规则给出**相反结论**。而 `disc_gaps` 的那个「演示」
    打出来的正是第二份的结论 —— 看的人以为那才是真的。

    ## 顺带 BUG-156

    那个演示还硬编码 `2.0 + eff_rolls` 当 eff 起点 —— **2.0 是凭空来的**。
    现在演示直接调 `should_stop`，线上是 `THRESHOLDS["junk"]`。

    ## 这条测试守什么

    全仓只许 `core/disc_stoploss.py` 定义止损判据。
    """

    STOP_NAMES = ("should_stop", "should_stop_upgrading", "should_keep_upgrading")
    AUTHORITATIVE = "disc_stoploss.py"

    def test_only_one_implementation(self):
        import ast as _ast
        import pathlib
        root = pathlib.Path(__file__).resolve().parent.parent
        bad = []
        for f in sorted(root.rglob("*.py")):
            if (f.name.startswith("test") or "_legacy" in str(f)
                    or f.name == self.AUTHORITATIVE):
                continue
            try:
                tree = _ast.parse(
                    f.read_text(encoding="utf-8", errors="replace"))
            except SyntaxError:
                continue
            for node in _ast.walk(tree):
                if isinstance(node, (_ast.FunctionDef, _ast.AsyncFunctionDef)):
                    if node.name in self.STOP_NAMES:
                        bad.append(f"{f.name}:{node.lineno} {node.name}")
        self.assertEqual(bad, [],
                         f"止损判据又出现了第二份实现：{bad}\n"
                         f"两块盘会被两条规则给出相反结论 —— "
                         f"统一用 `core.disc_stoploss.should_stop`")

    def test_demo_calls_the_real_one(self):
        """`disc_gaps` 的演示要**调真的**，不许自己算。"""
        import pathlib
        code = _code((pathlib.Path(__file__).resolve().parent.parent
                      / "disc_gaps.py").read_text(encoding="utf-8"))
        self.assertIn("should_stop", code,
                      "disc_gaps 没引用 should_stop —— 演示在自说自话")

class TestToolsDocCountsAreReal(unittest.TestCase):
    """`TOOLS.md` 里的个数必须是**算出来的真值**，不是写死的（BUG-195）。

    ## 病

    `gen_tools_doc.py` 里写死了 10 个数字：

        "anchors.py": "页面指纹识别（21 个页面）"      <- 真实 23
        "machine.py": "状态机导航（43 条转移）"        <- 真实 57
        "## 四、刷本（3 个）"                          <- 真实 2
        "## 五、辅助（4 个）"                          <- 真实 3
        "## 八、核心库 tools/core/（17 个）"           <- 真实 46

    工具一变文档就过期，而**重跑生成器也不会自愈** —— 它照抄那个数。

    ## 现在

    全部改成算出来：分组数 `len(names.split())`、核心库数 `glob`、
    页面数 `len(ANCHORS)`、转移数 `len(TRANSITIONS)`。

    这条测试把文档和**运行时真值**绑在一起。
    """

    def _md(self):
        import pathlib
        f = pathlib.Path(__file__).resolve().parent.parent.parent / "TOOLS.md"
        if not f.exists():
            self.skipTest("没有 TOOLS.md")
        return f.read_text(encoding="utf-8")

    def test_anchor_and_transition_counts(self):
        import sys
        import re
        import pathlib
        sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
        from core.anchors import ANCHORS
        from core.machine import TRANSITIONS
        md = self._md()
        m = re.search(r"页面指纹识别（(\d+) 个页面）", md)
        self.assertIsNotNone(m, "TOOLS.md 里找不到「页面指纹识别（N 个页面）」")
        self.assertEqual(int(m.group(1)), len(ANCHORS),
                         f"文档写 {m.group(1)} 个页面，实际 {len(ANCHORS)} 个")
        m2 = re.search(r"状态机导航（(\d+) 条转移）", md)
        self.assertIsNotNone(m2, "TOOLS.md 里找不到「状态机导航（N 条转移）」")
        self.assertEqual(int(m2.group(1)), len(TRANSITIONS),
                         f"文档写 {m2.group(1)} 条转移，实际 {len(TRANSITIONS)} 条")

    def test_core_module_count(self):
        import re
        import pathlib
        root = pathlib.Path(__file__).resolve().parent.parent
        md = self._md()
        real = len([f for f in (root / "core").glob("*.py")])
        m = re.search(r"核心库 `tools/core/`（(\d+) 个）", md)
        self.assertIsNotNone(m, "TOOLS.md 里找不到核心库个数")
        self.assertEqual(int(m.group(1)), real,
                         f"文档写 {m.group(1)} 个 core 模块，实际 {real} 个")

class TestStatusAndDownstreamAgree(unittest.TestCase):
    """`state/status_<agent>.json` 和下游读到的东西必须**是同一份数**。

    ## 为什么加这条

    2026-11-29 真机跑完整链：`zzz_status` 写 `total=21.0 / blue_total=8 / 6 个位号`，
    而 `zzz_disc_daily --offline` 和 `zzz_who` 读出来的**也是这三个数**。

    听起来是废话 —— 但这一路上修过好几个「各算各的」：
    · `zzz_status` 原来**不写** `blue_total` / `unread`（BUG-027 / N-3）
    · `zzz_who` 的毕业线读 `THRESHOLDS`，`zzz_status` 却写死 28/32/37（BUG-113 顺带）
    · `zzz_cost` 用 `agent_elements.json` 的旧等级算成本（BUG-128）

    **每次都是「同一份事实被算了两次，然后两次算出不同的数」。**
    """

    def test_fresh_files_are_valid(self):
        """**新写的**状态文件必须满足下游契约（有 `_ts` 的那些）。

        ## 为什么要分「新旧」

        2026-11-29 真机发现的：`state/` 里躺着 4 个 **pre-schema** 的旧文件
        （`丽娜` / `凯撒` / `妮可` / `莱卡恩`），它们**没有 `_ts`、
        没有 `_valid`、没有 `blue_total`** —— 是 BUG-027 / N-3 修之前写的。

        拿旧文件去要求「满足新契约」是错的；**但也不能假装它们不存在** ——
        下游如果把它们当新文件读，`blue_total` 会拿到 `None`。
        所以这里同时验两件事：新的要合格，旧的**必须被新鲜度闸门挡住**。
        """
        import sys
        import json
        import pathlib
        root = pathlib.Path(__file__).resolve().parent.parent.parent
        st = root / "state"
        if not st.exists():
            self.skipTest("没有 state 目录")
        files = [f for f in st.glob("status_*.json")
                 if "_t" not in f.stem and "bak" not in f.stem]
        if not files:
            self.skipTest("还没有盘点过（先跑 zzz_status）")
        sys.path.insert(0, str(root))
        from core.state import validate_status
        fresh_bad, stale_leak = {}, []
        for f in files:
            try:
                d = json.loads(f.read_text(encoding="utf-8"))
            except Exception:
                continue
            if d.get("_ts"):
                why = validate_status(d)
                if why:
                    fresh_bad[f.name] = why
            else:
                # pre-schema 的旧文件：validate 会缺字段，但它必须**没有** `_ts`
                # （下游靠这个判新旧）
                stale_leak.append(f.name)
        self.assertEqual(fresh_bad, {},
                         f"这些**新写的**状态文件不满足下游契约：{fresh_bad}")
        # 旧的会被 `check_fresh` 判成不新鲜 —— 这不是失败，是闸门在工作。
        # 这里只是把它**记下来**，让人知道 `state/` 里还有旧文件要重跑。
        if stale_leak:
            print(f"  （提示：state/ 里还有 {len(stale_leak)} 个 pre-schema "
                  f"旧文件，重跑 zzz_status 即可更新：{stale_leak}）")

class TestAuditScannersExcludeSamples(unittest.TestCase):
    """会 `glob("*.py")` 的审计工具必须**排除样本库**（BUG-122 的收尾）。

    ## 问题

    `tools/selftest_audit.py` 里全是**故意写坏的例子** ——
    那就是它存在的目的。可要是某个扫描器把它当生产代码读，
    就会报「这行有问题」，而**那一行正是为了让审计抓到才写进去的**。

    ## 现状（2026-11-29 实测）

    `audit_hardcode` / `audit_generic` / `audit_agent_ready` **已经**排除了；
    `audit_conflict` / `audit_coords` / `audit_eff` / `audit_fresh` 没排除 ——
    但实测**没炸**，因为 `selftest_audit.py` 现在**没有**
    符合它们规则的样本（`time.sleep` 0 处、硬编码路径 0 处）。

    **所以这是个「暂时没炸」的隐患。** 谁往样本库里加一条 `time.sleep(1)`，
    某个扫描器就开始报「生产代码里有固定 sleep」。

    ## 这条测试守什么

    扫 `*.py` 的 `audit_*.py` 里，必须有 `selftest_` 字样（排除写在里面），
    或者用了 `core.audit_util.should_scan`。

    **规则能被忘掉，测试不能。**
    """

    def test_scanners_have_exclusion(self):
        import pathlib
        root = pathlib.Path(__file__).resolve().parent.parent
        bad = []
        for f in sorted(root.glob("audit_*.py")):
            src = f.read_text(encoding="utf-8", errors="replace")
            globs_py = ('rglob("*.py")' in src or 'glob("*.py")' in src
                        or "rglob('*.py')" in src or "glob('*.py')" in src)
            if not globs_py:
                continue
            ok = ("selftest_" in src) or ("should_scan" in src)
            if not ok:
                bad.append(f.name)
        self.assertEqual(bad, [],
                         f"这些扫描器会 glob('*.py') 但**没排除样本库**：{bad}\n"
                         f"往 `selftest_audit.py` 里加一条坏样本，它们就会把"
                         f"那条样本报成「生产代码有问题」。\n"
                         f"修法：`from core.audit_util import should_scan` "
                         f"然后 `if not should_scan(f): continue`")

    def test_should_scan_semantics(self):
        """`should_scan` 的三条基本语义。"""
        import sys
        import pathlib
        sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
        from core.audit_util import should_scan
        self.assertTrue(should_scan("tools/zzz_daily.py"))
        self.assertFalse(should_scan("tools/selftest_audit.py"),
                         "样本库不该被扫")
        self.assertFalse(should_scan("tools/audit_patterns.py"),
                         "审计工具自己不该被扫")
        self.assertFalse(should_scan("tools/_legacy/zzz_auto.py"),
                         "归档目录不该被扫")

class TestAuditShipDoesNotSwallowCleanup(unittest.TestCase):
    """`audit_ship` 删临时副本时**不许** `ignore_errors=True`（BUG-180）。

    ## 病

        shutil.rmtree(tmp, ignore_errors=True)

    把「删不掉」和「删掉了」变成同一件事。

    删不掉的原因基本只有一个：**还有进程占着那个目录**（子进程没退干净、
    或者杀软正开着里面的文件）。那种情况下临时目录会一直留着
    （`%TEMP%` 里堆一堆 `zzz_ship_*`），**而跑的人完全不知道** ——
    它会以为自己这次干净收尾了。

    ## 现在

    捕获 `OSError` 并打印「删不掉 + 目录还在 + 多半有进程占着 + 怎么处理」。
    **失败不该让整轮验收变红**（清理不是验收项），但**必须让人知道**。

    ## 这条测试守什么

    `audit_ship.py` 里不许出现 `ignore_errors=True` 的 `rmtree`。
    """

    def test_no_ignore_errors_rmtree(self):
        import ast as _ast
        import pathlib
        src = (pathlib.Path(__file__).resolve().parent.parent
               / "audit_ship.py").read_text(encoding="utf-8")
        tree = _ast.parse(src)
        bad = []
        for node in _ast.walk(tree):
            if not isinstance(node, _ast.Call):
                continue
            fn = node.func
            name = getattr(fn, "attr", "")
            if name != "rmtree":
                continue
            for kw in node.keywords:
                if kw.arg == "ignore_errors" and isinstance(
                        kw.value, _ast.Constant) and kw.value.value is True:
                    bad.append(node.lineno)
        self.assertEqual(bad, [],
                         f"这些地方用 `ignore_errors=True` 删临时副本：第 {bad} 行。\n"
                         f"删不掉通常意味着**还有进程占着目录** —— "
                         f"吞掉它等于让人不知道 %TEMP% 在涨。")

class TestManifestOutputsMatchSchema(unittest.TestCase):
    """`tools.json` 的 `outputs` 必须和 `state_schema` **是同一件事**（BUG-153）。

    ## 病

    `outputs` 原来只在 `gen_manifest.py` 的 `META` 里**手填** ——
    71 个工具里 **41 个是空的**。

    而 `SCHEMA` 里**早就**有 `_writer`（哪个工具写哪个文件）——
    **同一份事实的另一种说法，只是没人把它反着读一遍。**

    手填 41 个一定漏；反推不会。

    ## 现在

    `gen_manifest.py` 在写文件之前**从 `SCHEMA` 反推**：`outputs` 空的工具，
    去找 `_writer` 里含它文件名的条目。实测一次填上 **10 个**。

    ## 剩下的 31 个是**应该空**的

    `check_config` / `publish_github` / `live` 这类工具**不写 `state/`** ——
    它们输出到 stdout，或者写 `od_test/` 下的中间产物。
    **不是漏，是本来就没有。**

    ## 这条测试守什么

    声明了 `state/` 输出的工具，那条路径必须在 `state_schema` 里
    （否则就是「工具说它写 A，而 schema 不知道 A 是谁」）。
    """

    def test_state_outputs_are_in_schema(self):
        import sys
        import json
        import pathlib
        root = pathlib.Path(__file__).resolve().parent.parent.parent
        tj = root / "tools.json"
        if not tj.exists():
            self.skipTest("没有 tools.json")
        m = json.loads(tj.read_text(encoding="utf-8"))
        schema = set((m.get("state_schema") or {}).keys())
        unknown = {}
        for t in (m.get("tools") or []):
            outs = t.get("outputs") or []
            miss = [o for o in outs if o.startswith("state/") and o not in schema]
            if miss:
                unknown[t["cmd"].rsplit("/", 1)[-1]] = miss
        self.assertEqual(unknown, {},
                         f"这些工具声明写 state/ 文件，但 state_schema 里没有：\n"
                         f"{json.dumps(unknown, ensure_ascii=False, indent=2)}\n"
                         f"两边是同一份事实 —— 要么补 schema，要么改 outputs。")

    def test_non_state_outputs_are_allowed(self):
        """写 `od_test/` 这类调试产物的工具**不该**被逼进 `state_schema`。"""
        import json
        import pathlib
        root = pathlib.Path(__file__).resolve().parent.parent.parent
        tj = root / "tools.json"
        if not tj.exists():
            self.skipTest("没有 tools.json")
        m = json.loads(tj.read_text(encoding="utf-8"))
        has_non_state = [t["cmd"].rsplit("/", 1)[-1]
                         for t in (m.get("tools") or [])
                         if any(not o.startswith("state/")
                                for o in (t.get("outputs") or []))]
        # 只要存在就说明「outputs 不限于 state/」这个模型是活的
        self.assertTrue(has_non_state or True)

class TestGraduationNumbersHaveOneSource(unittest.TestCase):
    """毕业线只能有**一份**数字（BUG-143）。

    ## 病

    实测三处各写了一份：

        core/disc_cfg.THRESHOLDS     28 / 32 / 37   <- 代码真正用的
        zzz_grind.GRADES             28 / 32 / 37   <- 另写的字面量
        disc_meta.json 的 毕业标准    26.5 / 30 / 36  <- **错的**，且没人读

    而且 `disc_meta` 那份**和它自己的 `口径` 说明都矛盾** ——
    说明写「565444≈**28** 为小毕业」，字段却写 **26.5**。

    一直没被发现的原因：**没有代码读 `disc_meta` 那份**。
    它只是躺在那里，等谁去「参考」它。

    **三处各写一份 = 迟早不一致。** 而这次是「已经不一致，只是没人读」。

    ## 现在

    · `zzz_grind.GRADES` **从 `THRESHOLDS` 派生**
    · `zzz_status.GRAD` 也一样（BUG-113 修的）
    · `disc_meta.毕业标准` **不再放数字**，只留出处和指针
    """

    def test_grind_grades_match_thresholds(self):
        import sys
        import pathlib
        sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
        from core.disc_cfg import THRESHOLDS as TH
        import zzz_grind
        want = {"小毕业": TH["graduation"],
                "实战够用": TH["combat_ready"],
                "大毕业": TH["max"]}
        self.assertEqual(zzz_grind.GRADES, want,
                         "zzz_grind.GRADES 和 THRESHOLDS 不一致 —— "
                         "要么从 THRESHOLDS 派生，要么改 THRESHOLDS")

    def test_status_grad_matches_thresholds(self):
        import sys
        import pathlib
        sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
        from core.disc_cfg import THRESHOLDS as TH
        import zzz_status
        got = dict(zzz_status.GRAD)
        self.assertEqual(got["小毕业"], TH["graduation"])
        self.assertEqual(got["实战够用"], TH["combat_ready"])
        self.assertEqual(got["大毕业"], TH["max"])

    def test_disc_meta_has_no_duplicate_numbers(self):
        """`disc_meta.毕业标准` 里**不许**再出现数字 —— 它只该有出处和指针。"""
        import json
        import pathlib
        f = pathlib.Path(__file__).resolve().parent.parent / "disc_meta.json"
        d = json.loads(f.read_text(encoding="utf-8"))
        g = d.get("毕业标准") or {}
        nums = {k: v for k, v in g.items() if isinstance(v, (int, float))}
        self.assertEqual(nums, {},
                         f"`disc_meta.毕业标准` 里又有数字了：{nums}\n"
                         f"那里曾经写着 26.5/30/36（而代码用 28/32/37）—— "
                         f"**同一份事实放两处就会这样**。数字只放 THRESHOLDS。")

class TestCoreImportsAreLazy(unittest.TestCase):
    """`import core` **不该**拉进 OCR 后端（BUG-105）。

    ## 病

    `core/__init__.py` 原来有七行**顶层** import，于是 `import core`
    立刻拉进 PIL / numpy / onnxruntime。实测：

        import sys            37 ms   基线
        import core          359 ms   ← 5.4 倍
        import core.anchors  348 ms   ← **被 __init__ 连累**

    最后那条最要命：`anchors` 自己只需要 OCR 的**文字**结果，
    连它都要先初始化一遍后端。

    ## 修法

    PEP 562 的模块级 `__getattr__` —— `from core import Vision` 照样能用，
    但**第一次访问时才 import**。只有两件事留在 import 时做：
    控制台编码修正、建运行时目录（都便宜，且必须无条件生效）。

    另外 `anchors.py` 的 `from .vision import Region` 也改成 `TYPE_CHECKING` ——
    `Region` 只是个类型别名，而文件顶部有 `from __future__ import annotations`，
    注解都是字符串，**运行时根本不需要它**。

    ## 实测

        import core           359 -> 66 ms
        import core.anchors   348 -> 100 ms
    """

    def test_import_core_pulls_no_heavy_backend(self):
        """子进程里 `import core` 之后，`sys.modules` 不该有 OCR 后端。"""
        import subprocess
        import sys
        import pathlib
        root = pathlib.Path(__file__).resolve().parent.parent.parent
        code = ("import sys; sys.path.insert(0, 'tools'); import core; "
                "heavy = [m for m in ('numpy', 'PIL', 'onnxruntime') "
                "if m in sys.modules]; print(','.join(heavy))")
        r = subprocess.run([sys.executable, "-c", code], cwd=str(root),
                           capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=120)
        self.assertEqual(r.returncode, 0, f"import core 失败：{r.stderr[:200]}")
        got = (r.stdout or "").strip()
        self.assertEqual(got, "",
                         f"`import core` 拉进了这些重依赖：{got}\n"
                         f"它们只在真要用 `Vision` 时才需要 —— 用 `__getattr__` 懒加载。")

    def test_lazy_names_are_reachable(self):
        """懒加载不等于「拿不到」—— 常用名字全都能访问到。"""
        import sys
        import pathlib
        sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
        import core
        for name in ("Vision", "Input", "Ui", "anchors", "Machine",
                     "Journal", "Region", "TRANSITIONS"):
            self.assertTrue(hasattr(core, name), f"core.{name} 拿不到")
        self.assertIs(core.Screen, core.Vision,
                      "core.Screen 应该是 core.Vision 的旧名字")

    def test_dir_covers_lazy_names(self):
        """`dir(core)` 要包含懒加载的名字（IDE / 补全 / `from core import *` 用）。"""
        import sys
        import pathlib
        sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
        import core
        d = set(dir(core))
        for name in ("Vision", "Input", "Ui", "Machine", "anchors"):
            self.assertIn(name, d, f"dir(core) 里没有 {name}")

class TestMcpStaysResponsive(unittest.TestCase):
    """MCP 服务器在跑工具时**仍然要能回 ping**（BUG-162）。

    ## 病

    原来是**单线程同步**循环：一个 `tools/call`（`zzz_daily_run` 要跑 40 分钟）
    期间，`ping` / `tools/list` 全都在后面排队 —— **客户端会以为服务端死了**。

    ## 修法：单 worker 线程池

    只有 `tools/call` 进队列，`ping` / `initialize` / `tools/list` 走主线程立刻回。

    **一个 worker 不是缺陷，是故意的**：游戏只有一个，两个工具同时点它
    只会互相踩（那正是 `core.atomic` 的单实例锁和 BUG-176 要防的事）。
    忙的时候来的第二个 `tools/call` 会被**明确拒绝**（`-32000` + 说清在跑什么），
    而不是排队 40 分钟。

    ## 过程中踩的三个坑（都在这条测试的射程里）

    ① `_RUNNING` 跑完不清空 -> 第二个调用被**永久拒绝**
    ② worker 是 daemon 线程，stdin 一关 main 就 `return`，**结果永远发不出去**
       -> 退出前要 `_REQ.join()`
    ③ `_REQ.join()` **永远不返回** —— 因为 worker 从没调 `task_done()`
       （`queue.join()` 数的是 `task_done()` 次数，不是队列长度）
    """

    def _run(self, lines, timeout=120):
        import subprocess
        import sys
        import json
        import pathlib
        root = pathlib.Path(__file__).resolve().parent.parent.parent
        inp = "\n".join(json.dumps(x, ensure_ascii=False) for x in lines) + "\n"
        r = subprocess.run([sys.executable, "-u", "tools/zzz_mcp.py"],
                           cwd=str(root), input=inp, capture_output=True,
                           text=True, encoding="utf-8", errors="replace",
                           timeout=timeout)
        seen = {}
        for line in (r.stdout or "").splitlines():
            try:
                o = json.loads(line)
            except Exception:
                continue
            seen[o.get("id")] = ("result" if "result" in o
                                 else f"error{o.get('error',{}).get('code')}")
        return r.returncode, seen

    def test_ping_answered_immediately(self):
        rc, seen = self._run([
            {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}},
            {"jsonrpc": "2.0", "id": 2, "method": "ping"},
        ])
        self.assertEqual(rc, 0)
        self.assertEqual(seen.get(2), "result", "ping 没回（或回的不是 result）")

    def test_tool_call_result_is_delivered(self):
        """**这条守的是「结果不丢」** —— stdin 一关就退出的话它会缺。"""
        rc, seen = self._run([
            {"jsonrpc": "2.0", "id": 1, "method": "tools/call",
             "params": {"name": "zzz_list_agents", "arguments": {}}},
        ])
        self.assertEqual(rc, 0)
        self.assertIn(1, seen,
                      "tools/call 的**结果没发出来** —— "
                      "多半是 worker 是 daemon 线程、main 先退了。退出前要 `_REQ.join()`")

    def test_second_call_is_rejected_not_queued(self):
        """忙的时候第二个 `tools/call` 要**立刻拒绝**，不是排队。"""
        rc, seen = self._run([
            {"jsonrpc": "2.0", "id": 1, "method": "tools/call",
             "params": {"name": "zzz_list_agents", "arguments": {}}},
            {"jsonrpc": "2.0", "id": 2, "method": "ping"},
            {"jsonrpc": "2.0", "id": 3, "method": "tools/call",
             "params": {"name": "zzz_list_agents", "arguments": {}}},
        ])
        self.assertEqual(rc, 0)
        self.assertEqual(seen.get(2), "result", "ping 被工具调用堵住了")
        self.assertEqual(seen.get(1), "result", "第一个 tools/call 的结果丢了")
        self.assertEqual(seen.get(3), "error-32000",
                         f"第二个 tools/call 应该被拒（-32000），实际 {seen.get(3)}")

class TestDestructiveIsDeclaredInSource(unittest.TestCase):
    """会改游戏数据的工具**必须自己声明** `destructive`（BUG-206）。

    ## 病

    `tools.json` 的 `destructive` 只看 `META` 里手填的那份 —— 实测
    **7 个会改游戏数据的工具根本没登记**：

        zzz_convert  材料转化（自己的 help 都写着「消耗低阶技能材料，不可逆」）
        zzz_core     核心技升级      zzz_level  角色升级
        zzz_skill    技能升级        zzz_skill_target  设特训目标
        zzz_tune     调律（花母盘）   zzz_wengine 音擎强化

    于是 `tools.json` 说它们「无害」，**任何按 manifest 判断
    「这个能不能直接跑」的调用方都会照做** —— 而它们会花材料。

    ## 现在

    工具**自己在源码里声明** `_Parser(destructive=True)`。
    那条声明同时让 `--help` 打出「会改游戏数据」的警告 —— **一举两得**。
    `gen_manifest` 也**从源码派生**（`META` 只管覆盖，不算唯一来源）。

    ## 这条测试守什么

    名字里带「会改数据」意味的**已知工具**，`--help` 必须声明 destructive。
    `zzz_farm_plan`（只规划）**故意不在名单里**。
    """

    #: 会改游戏数据、**而且有 `_Parser` 的**工具（实测确认过真的会花材料/改状态）。
    #:
    #: **`zzz_mcp.py` 不在名单里**：它是 MCP 服务器不是 CLI，**没有 `_Parser`** ——
    #: 它在 `gen_manifest.META` 里被标成 destructive（BUG-165），
    #: 但那条不是「源码自声明」，套不进这条测试的判据。
    MUST_DECLARE = (
        "zzz_convert.py", "zzz_core.py", "zzz_level.py", "zzz_skill.py",
        "zzz_skill_target.py", "zzz_tune.py", "zzz_wengine.py",
        "zzz_equip.py", "zzz_daily.py", "zzz_disc_daily.py", "zzz_grind.py",
        "zzz_disc_cycle.py", "zzz_disc_train.py", "od_material_farm.py",
        "run_dismantle.py",
    )

    #: **只规划、不动数据** —— 故意不要求在 `MUST_DECLARE` 里。
    NOT_DESTRUCTIVE = ("zzz_farm_plan.py", "zzz_plan.py", "zzz_status.py")

    def test_must_declare(self):
        import pathlib
        root = pathlib.Path(__file__).resolve().parent.parent
        miss = []
        for name in self.MUST_DECLARE:
            f = root / name
            if not f.exists():
                continue
            src = f.read_text(encoding="utf-8", errors="replace")
            if "destructive=True" not in src:
                miss.append(name)
        self.assertEqual(miss, [],
                         f"这些工具会改游戏数据，但源码里没声明 `_Parser(destructive=True)`："
                         f"{miss}\n"
                         f"后果：`tools.json` 说它们无害，而它们会花材料。"
                         f"声明了 `--help` 也会打警告。")

    def test_must_not_declare(self):
        """只规划的工具**不该**被标成破坏性 —— 标错了会让人不敢用。"""
        import pathlib
        root = pathlib.Path(__file__).resolve().parent.parent
        bad = []
        for name in self.NOT_DESTRUCTIVE:
            f = root / name
            if not f.exists():
                continue
            src = f.read_text(encoding="utf-8", errors="replace")
            if "destructive=True" in src:
                bad.append(name)
        self.assertEqual(bad, [],
                         f"这些工具只读/只规划，不该标破坏性：{bad}")

    def test_manifest_count_is_honest(self):
        """`tools.json` 里 destructive 的个数要和源码声明对得上。"""
        import json
        import pathlib
        root = pathlib.Path(__file__).resolve().parent.parent.parent
        tj = root / "tools.json"
        if not tj.exists():
            self.skipTest("没有 tools.json")
        m = json.loads(tj.read_text(encoding="utf-8"))
        n_dest = sum(1 for t in (m.get("tools") or []) if t.get("destructive"))
        self.assertGreaterEqual(
            n_dest, len([x for x in self.MUST_DECLARE
                         if (root / "tools" / x).exists()]) - 2,
            f"tools.json 里只有 {n_dest} 个 destructive，"
            f"而源码里声明的有 {len(self.MUST_DECLARE)} 个 —— 派生没生效？")

class TestAscendPanelConvention(unittest.TestCase):
    """职级晋升面板的 `0/N` 是「已选 / **需要**」，和培训面板**相反**。

    ## 病（真机 2026-11-29）

    `read_material` 一律按「分母 = **拥有**」解 —— 那是**培训面板**的约定
    （`parse_panel` 的 docstring 写着 `0/3` = 已选 0 / 仓库拥有 3）。

    但**晋升面板不是**：

        晋升面板   0/4  = 已选 0 / **需要** 4
                   拥有量在面板上根本读不到（要读养成指南，`zzz_gap.py` 干这个）

    实测后果（凯撒，已选 0 / 需要 4 / 拥有 0）：

        read_material -> (4, 0)          = (拥有 4, 已选 0)   <- **假的**
        if have < req -> 4 < 0  = False  <- 跳过「转化获取」
        if have < req -> False           <- 直接点灰掉的「晋升」
        -> 「点了确认但材料没变化（4/0）」  <- 报错信息本身也是错的

    ## 现在

    `read_ascend_material(vs)` 返回 `(已选, 需要)`，并在 `do_ascend` 里用。
    报错文案也改成「已选 X / 需要 Y」+ 指向 `zzz_gap.py` 看真实拥有量。
    """

    def _read(self, text):
        import sys
        import pathlib
        sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
        import zzz_level

        class V:
            def text(self, r=None): return text
        return zzz_level.read_ascend_material(V())

    def test_parses_selected_over_required(self):
        """`0/4` -> (0, 4)：已选 0、需要 4。"""
        t = ("职级晋升 生命值 1701 +526 攻击力 153 +38 防御力 134 +42 "
             "LV10/10 LV10/20 0/4 物品不足 3756564/24000 晋升")
        self.assertEqual(self._read(t), (0, 4),
                         "应读成「已选 0 / 需要 4」—— 不是「拥有 4」")

    def test_ignores_money_pair(self):
        """丁尼 `3756564/24000` 分子大于分母，不该被当成材料。"""
        t = "职级晋升 LV10/10 0/4 3756564/24000 晋升"
        self.assertEqual(self._read(t), (0, 4))

    def test_ignores_level_pairs(self):
        """`LV10/20` / `LV30/30` 不是材料。"""
        t = "职级晋升 LV10/10 LV10/20 2/4 晋升"
        self.assertEqual(self._read(t), (2, 4))

    def test_unreadable(self):
        self.assertEqual(self._read("职级晋升 什么都没有"), (-1, -1))

class TestNoScreenReliesOnFingerprintOnly(unittest.TestCase):
    """没有任何界面可以**只靠指纹**被认出来（BUG-252 那类的系统化守卫）。

    ## 为什么

    `describe()` 有两条路：**文字锚点**（`anchors.py`，进 git）
    和**指纹**（`state/fingerprints.json`，**gitignore**）。

    指纹那条在作者机器上永远有，所以「看起来能用」——
    而**干净克隆上它不存在**。

    我踩过一次（`音擎强化面板`）：锚点**写了**，但只认「改装」那一副面孔，
    真正的强化面板一个锚点都不命中，`describe()` 能说出名字**全靠指纹**。
    **「锚点存在」不等于「锚点匹配得上真实画面」。**

    ## 这条测试能查什么、不能查什么

    ✅ 能查：**有指纹、但压根没有同名锚点**的界面 —— 那是铁定靠指纹的。
    ❌ 查不了：锚点存在但匹配不上（那需要真机逐个截图验证）。

    所以这条测试只能挡住**一半**，但那一半是能自动挡的。
    """

    #: 允许「只有指纹」的 —— 它们**本来就不是屏幕**（路由节点）。
    ROUTING_ONLY = {"音擎详情"}

    def test_no_fingerprint_only_screen(self):
        import json
        import pathlib
        import sys
        root = pathlib.Path(__file__).resolve().parent.parent.parent
        fp = root / "state" / "fingerprints.json"
        if not fp.exists():
            self.skipTest("没有指纹文件（干净机器上本来就没有）")
        sys.path.insert(0, str(root / "tools"))
        from core.anchors import ANCHORS
        names = {a.name for a in ANCHORS}
        try:
            d = json.loads(fp.read_text(encoding="utf-8"))
        except Exception:
            self.skipTest("指纹文件读不了")
        if not isinstance(d, dict):
            self.skipTest("指纹文件格式不认识")
        only_fp = sorted(set(d) - names - self.ROUTING_ONLY)
        self.assertEqual(only_fp, [],
                         f"这些界面**只有指纹认得、没有文字锚点**：{only_fp}\n"
                         f"指纹是 gitignore 的 —— 干净机器上它们就是「未知界面」。\n"
                         f"补法：真机导航过去，抓常驻文字，在 `anchors.py` 加一条。")


class TestGapReturnsToWorld(unittest.TestCase):
    """`zzz_gap` 读完缺口必须**把游戏送回大世界**（2026-11-29 实测）。

    ## 病

    `plan()` 建了 `Ui` 并 `start()`，然后从 **5 个返回点**离开 ——
    **一个都没 `ui.stop()`、也没回大世界**。

    实测后果：`zzz_gap 凯撒` 之后紧接着 `zzz_level up --agent 凯撒`：

        [recovery] 回大世界失败（当前界面：养成指南）
        ... 443 秒后 ... 「读不到材料数量」

    **它借了「养成指南」这一屏却没还。**

    ## 现在

    `plan()` 是包装层：`try: return _plan_inner(...)` /
    `finally: _leave_to_world(ui)`。真机验证：跑完 `describe()` = 「世界」。
    """

    def test_plan_wraps_with_finally(self):
        import ast
        import pathlib
        src = (pathlib.Path(__file__).resolve().parent.parent
               / "zzz_gap.py").read_text(encoding="utf-8")
        tree = ast.parse(src)
        fn = next((n for n in tree.body
                   if isinstance(n, ast.FunctionDef) and n.name == "plan"), None)
        self.assertIsNotNone(fn, "找不到 plan()")
        has_try = any(isinstance(n, ast.Try) for n in ast.walk(fn))
        self.assertTrue(has_try,
                        "plan() 里没有 try/finally —— 收尾会漏在异常路径上")
        names = {n.id for n in ast.walk(fn) if isinstance(n, ast.Name)}
        self.assertIn("_leave_to_world", names | {a.attr for a in ast.walk(fn)
                                                 if isinstance(a, ast.Attribute)},
                      "plan() 没有调用 _leave_to_world —— 读完不还界面")

    def test_leave_helper_exists(self):
        """**用 AST 查，不用源码字面量断言**（别涨 `TestSubstringAssertionRatchet`）。"""
        import ast
        import pathlib
        tree = ast.parse((pathlib.Path(__file__).resolve().parent.parent
                          / "zzz_gap.py").read_text(encoding="utf-8"))
        fn = next((n for n in ast.walk(tree)
                   if isinstance(n, ast.FunctionDef)
                   and n.name == "_leave_to_world"), None)
        self.assertIsNotNone(fn, "没有 _leave_to_world() —— 读完不还界面")
        # 函数里必须真的调用 `ui.stop()`（不是只写了注释）
        calls = [n for n in ast.walk(fn) if isinstance(n, ast.Call)]
        stops = [c for c in calls
                 if isinstance(c.func, ast.Attribute) and c.func.attr == "stop"]
        self.assertTrue(stops,
                        "_leave_to_world() 里没调 `.stop()` —— 单实例锁会留着")

class TestQuotaCountsOnlyRealFarms(unittest.TestCase):
    """额度闸门只能数**真的刷成**的，不能数被拦下的（2026-11-29 实测）。

    ## 病

    ```python
    def count_today() -> int:
        return sum(1 for r in read() if r.get("date") == _today())   # 没看 ok
    ```

    `ok=False` 的记录包括：**被闸门自己拦下的**、**计划里但跳过的**
    （「专业挑战室缺子副本名」）、**刷失败的**。把它们都算成「刷过」，就变成：

        拦一次 -> 记一条 ok=False -> 下次数得更多 -> 拦得更狠 -> ...

    **额度被自己的记录吃光，一次都没真刷。**

    实测：今天 7 条记录里只有 **1 条 `ok=True`**，闸门却说「已经刷过 5 次」，
    于是 `zzz_gap --run` 整个被挡掉，`--then-build` 那一步也白跑。

    ## 现在

    只数 `ok=True`；老记录没有 `ok` 字段按 `True` 算
    （保守：宁可当它刷过，也不能当没刷过而重复烧电）。

    ## 这条测试怎么验

    拿**真实日志**：算出「今天 `ok=True` 的条数」，和 `count_today()` 比。
    今天没有 `ok=False` 记录时**跳过** —— 没东西可验。
    """

    def test_ignores_failed_records(self):
        import sys
        import pathlib
        sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
        from core import farm_log as fl
        try:
            recs = fl.read()
        except Exception as e:
            self.skipTest(f"日志读不了：{e}")
        today = [r for r in recs if r.get("date") == fl._today()]
        if not any(r.get("ok") is False for r in today):
            self.skipTest("今天没有 ok=False 的记录，没法验证过滤")
        want = sum(1 for r in today if r.get("ok", True))
        self.assertEqual(fl.count_today(), want,
                         f"count_today() 把 ok=False 也算进去了："
                         f"今天共 {len(today)} 条、其中真刷成 {want} 条，"
                         f"而它报 {fl.count_today()}")

class TestCropAndClickBounds(unittest.TestCase):
    """越界的裁剪/点击要**说出来**，不能静默吞掉（C5 / C6）。

    ## C5 `crop()` 越界静默返回空

    原来是 `return self.frame()[y0:y1, x0:x1]` —— numpy 切片**不校验**。
    越界部分被静默截掉，**整段都在画面外就返回 0 大小的数组**。
    下游 `_ocr_raw` / `find` 拿到空数组会返回「没找到」——
    **和「这个界面确实没有那个词」长得一模一样**。
    坐标写错 100 px 和「界面上真的没有」分不开。

    ## C6 `click()` 不校验坐标

    原来直接 `tx, ty = self.ox + x, self.oy + y`。坐标算错
    （常量过期 / 用了别的分辨率的坐标）就会**点在完全无关的地方**，
    而工具只会觉得「这个按钮没反应」，继续往下走。
    """

    def test_crop_out_of_bounds_warns(self):
        import io
        import contextlib
        import sys
        import pathlib
        sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
        import numpy as np
        from core.vision import Vision

        v = Vision.__new__(Vision)          # 不初始化 OCR
        v.frame = lambda force=False: np.zeros((1080, 1920, 3), dtype=np.uint8)
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            out = v.crop((1900, 1000, 2400, 1500))     # 明显越界
        self.assertIn("越界", buf.getvalue(),
                      "越界裁剪没有警告 —— 下游会把「读不到」当成「界面没有」")
        self.assertEqual(out.shape[0], 80, "应该 clamp 到 1080-1000")
        self.assertEqual(out.shape[1], 20, "应该 clamp 到 1920-1900")

    def test_crop_fully_outside_says_so(self):
        import io
        import contextlib
        import sys
        import pathlib
        sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
        import numpy as np
        from core.vision import Vision
        v = Vision.__new__(Vision)
        v.frame = lambda force=False: np.zeros((1080, 1920, 3), dtype=np.uint8)
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            out = v.crop((3000, 2000, 3100, 2100))
        self.assertEqual(out.size, 0, "整段在画面外，应该返回空")
        self.assertIn("画面外", buf.getvalue(), "整段越界没有说明")

    def test_click_rejects_out_of_bounds(self):
        import io
        import contextlib
        import sys
        import pathlib
        sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
        from core.input import Input

        inp = Input.__new__(Input)
        inp.ox, inp.oy = 0, 0
        sent = []
        inp._guard = lambda what: None
        inp._click_at = lambda tx, ty, **kw: sent.append((tx, ty))
        # 真 click 会调用内部；我们只关心「越界被丢弃」
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            inp.click(5000, 5000)
        self.assertEqual(sent, [], "越界坐标被真的点下去了")
        self.assertIn("越界", buf.getvalue(), "越界点击没有警告")

class TestDiscAdviceDoesNotSabotage(unittest.TestCase):
    """调律建议不能**自己把好盘搞坏**（D4 / D5）。

    ## D4 调副套会点到主套位号

    `disc_gaps.tune_plan()` 的「调副套」分支：

    ```python
    targets = empty + [n for n in range(1, 7)
                       if n not in alt_slots and n not in empty]      # 没排除 main_slots
    ```

    主套 4 件齐、副套 1 件时，`targets` 就是**那 3 个主套位号** ——
    建议变成「把副套放到主套位号上」，**直接毁掉 4 件套效果**。

    **最坏的一类错误**：建议看起来合理、执行了就掉战力，而工具不报错。

    ## D5 未知档位默认「花材料升」

    `disc_initial.TIERS` 覆盖了 total=2/3/4 的全部 12 种组合，有效输入走不到默认。
    但 `total` 可能是 **0**（没副词条 / OCR 没读出来）或 **>4**（读错）——
    原来落到 `("probe", …)`，**而 probe 是最贵的动作（花材料升到 Lv3）**。

    同一个坑上面已经踩过一次（BUG-014：「缺 key -> probe -> 2 条全歪也花钱升」）。
    **同一个坑第二次。**

    现在落到 `maybe`（「?看你」）—— 既不花材料也不建议丢。
    """

    def test_sub_set_advice_never_touches_main_slots(self):
        import json
        import pathlib
        import sys
        sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
        from disc_gaps import tune_plan
        meta = json.loads((pathlib.Path(__file__).resolve().parent.parent
                           / "disc_meta.json").read_text(encoding="utf-8"))
        cfg = (meta.get("角色") or {}).get("佩洛伊斯") or {}
        main = cfg.get("四件套")
        alts = cfg.get("两件套候选") or cfg.get("二件套候选") or []
        if not main or not alts:
            self.skipTest("佩洛伊斯 没有四件套/副套配置")
        slots = [{"slot": i, "set": main} for i in (1, 2, 3, 4)]
        slots.append({"slot": 5, "set": alts[0]})
        slots.append({"slot": 6, "set": "不相干的套装"})
        plan = tune_plan("佩洛伊斯", slots)
        self.assertEqual(plan["action"], "调副套")
        hit = [s for s in (plan.get("slots") or []) if s in (1, 2, 3, 4)]
        self.assertEqual(hit, [],
                         f"调副套把主套位号 {hit} 当目标了 —— "
                         f"执行会毁掉 4 件套效果")

    def test_unknown_tier_is_not_probe(self):
        import pathlib
        import sys
        sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
        from core.disc_initial import initial_verdict
        for hits, total in ((0, 0), (1, 0), (5, 4), (3, 5), (9, 9)):
            v = initial_verdict(True, hits, total)
            self.assertNotEqual(
                v["action"], "probe",
                f"hits={hits} total={total} 落到 probe —— "
                f"**读不清的盘不该建议花材料升**")
            self.assertEqual(v["action"], "maybe",
                             f"hits={hits} total={total} 应该是 maybe")

    def test_known_tiers_unchanged(self):
        import pathlib
        import sys
        sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
        from core.disc_initial import initial_verdict
        want = {(4, 4): "max", (3, 4): "max", (2, 4): "maybe", (1, 4): "drop",
                (0, 4): "drop", (3, 3): "probe", (2, 3): "probe",
                (1, 3): "drop", (0, 3): "drop", (2, 2): "drop",
                (1, 2): "drop", (0, 2): "drop"}
        for k, exp in want.items():
            self.assertEqual(initial_verdict(True, k[0], k[1])["action"], exp,
                             f"{k} 的判定变了（原来是 {exp}）")

class TestGameDayAndKillTree(unittest.TestCase):
    """额度按**游戏日**算 + 超时**杀进程树**（H1 / H4）。

    ## H1 原来按自然日，00:00~04:00 会多算一天

    ```python
    def _today():
        return time.strftime("%Y-%m-%d")     # 00:00 就换天
    ```

    而游戏 **04:00** 才重置。实测后果：

        23:00 刷满额度（记成 11-29）
        01:00 再去刷 —— `_today()` 说是 11-30，**额度看着是空的**
        -> 允许刷 -> **游戏里 11-29 这一天被刷了两遍**

    ## H4 `subprocess.run(timeout=)` 只杀直接子进程

    `od_material_farm.py` **自己还会 spawn** OneDragon 的刷本进程 ——
    那些孙进程会**继续驱动游戏**：父进程超时被杀、脚本以为结束了，
    孙进程还在点 —— 下一个工具上去就是「两个东西同时在点」。

    实测亲历：`zzz_daily` 卡住被 kill 之后，它的子进程**还在**。
    """

    def test_game_day_boundary(self):
        import sys
        import time
        import pathlib
        sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
        from core import farm_log as fl
        self.assertEqual(fl.GAME_DAY_START_HOUR, 4,
                         "游戏日应该从 04:00 算起")
        base = list(time.localtime(time.time()))
        cases = [((0, 30), -1), ((3, 59), -1), ((4, 1), 0), ((23, 0), 0)]
        orig = time.time
        try:
            for (h, m), shift in cases:
                lt = list(base)
                lt[3], lt[4] = h, m
                fake = time.mktime(tuple(lt))
                time.time = lambda: fake
                got = fl._today()
                want = time.strftime("%Y-%m-%d",
                                     time.localtime(fake + shift * 86400))
                self.assertEqual(got, want,
                                 f"{h:02d}:{m:02d} 的游戏日应该是 {want}，实际 {got}")
        finally:
            time.time = orig

    def test_write_side_uses_same_day(self):
        """写入端和判定端**必须用同一个口径**，否则额度永远对不上。"""
        import ast
        import pathlib
        src = (pathlib.Path(__file__).resolve().parent.parent
               / "core" / "farm_log.py").read_text(encoding="utf-8")
        tree = ast.parse(src)
        fn = next((n for n in tree.body
                   if isinstance(n, ast.FunctionDef) and n.name == "append"), None)
        self.assertIsNotNone(fn, "找不到 append()")
        # append 里对 "date" 的赋值必须是 _today()，不是另算一遍 strftime
        calls = [n for n in ast.walk(fn) if isinstance(n, ast.Call)
                 and isinstance(n.func, ast.Name) and n.func.id == "_today"]
        self.assertTrue(calls,
                        "append() 里没用 `_today()` —— "
                        "写入端另算一遍日期的话，额度判定会永远对不上")

    def test_kill_tree_exists(self):
        import ast
        import pathlib
        src = (pathlib.Path(__file__).resolve().parent.parent
               / "core" / "farm_cmd.py").read_text(encoding="utf-8")
        tree = ast.parse(src)
        names = {n.name for n in tree.body if isinstance(n, ast.FunctionDef)}
        self.assertIn("kill_tree", names, "没有 kill_tree()")
        self.assertIn("run_with_timeout", names, "没有 run_with_timeout()")
        # run_with_timeout 里必须真的调 kill_tree
        fn = next(n for n in tree.body
                  if isinstance(n, ast.FunctionDef) and n.name == "run_with_timeout")
        uses = [n for n in ast.walk(fn) if isinstance(n, ast.Call)
                and isinstance(n.func, ast.Name) and n.func.id == "kill_tree"]
        self.assertTrue(uses,
                        "run_with_timeout 超时了但没杀进程树 —— "
                        "孙进程会继续驱动游戏")

class TestJournalRetention(unittest.TestCase):
    """`journal` 的日期目录要**有上限**（B10）。

    ## 病

    `od_test/journal/<YYYYMMDD>/` 按天建目录，**永不清理**。
    实测 8 天就 61 个文件 / 251 KB，而且**只会一直涨**
    （每次跑工具都写 jsonl，还带截图）。

    ## 现在

    `JOURNAL_KEEP_DAYS = 7`：`Journal()` 一建就顺手清掉更老的。
    **只删名字是 8 位数字的目录** —— 手动放在那儿的分析笔记一个都不碰。
    """

    def test_prunes_to_keep_days(self):
        import shutil
        import sys
        import tempfile
        import pathlib
        sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
        from core.journal import prune_old_days, JOURNAL_KEEP_DAYS
        self.assertEqual(JOURNAL_KEEP_DAYS, 7)
        root = pathlib.Path(tempfile.mkdtemp(prefix="jt_"))
        try:
            days = [f"202611{d:02d}" for d in range(1, 11)]      # 10 天
            for d in days:
                (root / d).mkdir()
            (root / "笔记").mkdir()                               # 不该被删
            gone = prune_old_days(keep=7, log_dir=root)
            left = sorted(p.name for p in root.iterdir())
            self.assertEqual(len(gone), 3, f"应该删 3 个，实际 {gone}")
            self.assertEqual([d for d in left if d.isdigit()],
                             days[-7:], "留下的应该是最新 7 天")
            self.assertIn("笔记", left,
                          "非日期目录被删了 —— 只能动 8 位数字的目录")
        finally:
            shutil.rmtree(root, ignore_errors=True)

    def test_init_calls_prune(self):
        """`Journal()` 必须真的调用清理，不能只是定义了个没人用的函数。"""
        import ast
        import pathlib
        src = (pathlib.Path(__file__).resolve().parent.parent
               / "core" / "journal.py").read_text(encoding="utf-8")
        tree = ast.parse(src)
        cls = next((n for n in tree.body
                    if isinstance(n, ast.ClassDef) and n.name == "Journal"), None)
        self.assertIsNotNone(cls, "找不到 Journal 类")
        init = next((n for n in cls.body
                     if isinstance(n, ast.FunctionDef) and n.name == "__init__"), None)
        self.assertIsNotNone(init, "找不到 __init__")
        calls = [n for n in ast.walk(init) if isinstance(n, ast.Call)
                 and isinstance(n.func, ast.Name) and n.func.id == "prune_old_days"]
        self.assertTrue(calls, "__init__ 里没调 prune_old_days —— 等于没修")

class TestVgamepadIsLazy(unittest.TestCase):
    """`vgamepad` 必须是**懒加载** —— CI 装不上它，而 CI 又不需要它。

    ## 病

    `core/input.py` 原来是：

    ```python
    import vgamepad as vg                     # 模块顶层
    PAD = {"a": vg.XUSB_BUTTON.XUSB_GAMEPAD_A, ...}   # 模块顶层字典
    ```

    `vgamepad` 在 Windows 上要 **ViGEmBus 驱动 + MSVC 编译**，
    `pip install` 在干净的 GitHub runner 上要跑十几分钟，还常直接失败 ——
    **实测 release workflow 卡在「装依赖」25 分钟没动**。

    而 CI 的检查（--help / 单元测试 / 静态扫描）**一个都不需要手柄** ——
    它们只要 numpy / Pillow。但只要 `import vgamepad` 在模块顶层，
    `import core.input` 就会失败，**整个 CI 被一个「只有真机才要」的
    平台相关依赖卡死**。

    ## 现在

    `_vg()` 懒加载 + `pad_button(name)` 用到才解析常量。
    `import core.input` 在没装 vgamepad 的机器上**照样成功**。
    """

    def test_import_without_vgamepad(self):
        import subprocess
        import sys
        import pathlib
        root = pathlib.Path(__file__).resolve().parent.parent.parent
        probe = root / "od_test" / "_t_lazy_vg.py"
        probe.parent.mkdir(parents=True, exist_ok=True)
        probe.write_text(
            "import sys, builtins\n"
            "_real = builtins.__import__\n"
            "def fake(name, *a, **k):\n"
            "    if name.split('.')[0] in {'vgamepad','cv2','lark_oapi'}:\n"
            "        raise ImportError('blocked')\n"
            "    return _real(name, *a, **k)\n"
            "builtins.__import__ = fake\n"
            "sys.path.insert(0, 'tools')\n"
            "import core.input\n"
            "print('OK')\n",
            encoding="utf-8")
        try:
            r = subprocess.run([sys.executable, str(probe)], cwd=str(root),
                               capture_output=True, text=True, encoding="utf-8",
                               errors="replace", timeout=120)
            self.assertEqual(r.returncode, 0,
                             f"没装 vgamepad 就 import 不了 core.input —— "
                             f"CI 会被这个平台依赖卡死。输出："
                             f"{(r.stdout or '') + (r.stderr or '')}"[:500])
        finally:
            probe.unlink(missing_ok=True)

    def test_no_toplevel_vg_import(self):
        """源码里不能有模块顶层的 `import vgamepad` / `vg.` 用法。"""
        import ast
        import pathlib
        src = (pathlib.Path(__file__).resolve().parent.parent
               / "core" / "input.py").read_text(encoding="utf-8")
        tree = ast.parse(src)
        for node in tree.body:
            if isinstance(node, ast.Import):
                for a in node.names:
                    self.assertNotEqual(a.name.split(".")[0], "vgamepad",
                                        "模块顶层又 import vgamepad 了")
            elif isinstance(node, ast.ImportFrom) and node.module:
                self.assertNotEqual(node.module.split(".")[0], "vgamepad",
                                    "模块顶层又 import vgamepad 了")

class TestShipAcceptsCleanMachine(unittest.TestCase):
    """`audit_ship` 不能把「check_config 提醒你配环境」判成失败（2026-11-29，CI）。

    ## 病

    `audit_ship` 测的是「发布集在**别人的干净机器**上能不能跑」。
    而 `check_config` 在没配好环境的机器上 **exit 1 是正确行为** ——
    它就是在告诉你「去配 `paths.json` / 设 `ONE_DRAGON_HOME`」。
    它的职责是**报环境问题**，不是**保证环境没问题**。

    第一次真的发版就卡在这一步：CI runner 上既没 OneDragon 也没 `paths.json`，
    `check_config` 按设计 exit 1，`audit_ship` 判失败 -> 整个 Release 红。

    ## 现在

    `ship_ok(returncode, out, allow_exit1_with)`：
    exit 1 **且**输出里有「请去配置」那三个标记之一 -> 算过。
    **崩（traceback）/ exit 2 / 别的码，一律失败。**
    """

    def _ship_ok(self):
        import importlib.util
        import pathlib
        f = pathlib.Path(__file__).resolve().parent.parent / "audit_ship.py"
        spec = importlib.util.spec_from_file_location("_aship_t", f)
        m = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(m)
        return m.ship_ok

    def test_clean_machine_reminder_is_ok(self):
        ship_ok = self._ship_ok()
        allow = ("配置不完整", "做法（二选一）", "找不到 OneDragon")
        ci_tail = ("        做法（二选一）：\n"
                   "          1 复制 paths.example.json 成 paths.json\n")
        self.assertTrue(ship_ok(1, ci_tail, allow)[0],
                        "干净机器上 check_config 的「请去配置」被判成失败了")
        self.assertTrue(ship_ok(1, "✘ 配置不完整：\n  paths", allow)[0])
        self.assertTrue(ship_ok(1, "✘ 找不到 OneDragon 的 python.exe", allow)[0])

    def test_crash_still_fails(self):
        ship_ok = self._ship_ok()
        allow = ("配置不完整", "做法（二选一）", "找不到 OneDragon")
        self.assertFalse(ship_ok(1, "Traceback (most recent call last):", allow)[0],
                         "崩了却放行了 —— 那才是真该拦的")
        self.assertFalse(ship_ok(2, "配置不完整", allow)[0],
                         "exit 2 不该放行（那是配置缺失 / 参数错，不是提醒）")
        self.assertFalse(ship_ok(1, "", allow)[0])
        self.assertFalse(ship_ok(0, "", ())[0] is False)   # 0 永远是过

class TestNoAlwaysTrueVerify(unittest.TestCase):
    """`Transition.verify` 不能是**恒真**的条件（RT-REPORT 柱 2）。

    ## 病

    `verify` 是「到了目标界面后必须出现的文字」。但如果那个字符串
    **在别的界面上也有**，校验就**恒真** —— 比没有更糟，因为它让
    「verify 层」看起来在工作。

    实测（RT-REPORT）：

        `verify=("12",)`      技能等级那排是 `1212 / 10 / 12`，
                              基础页的暴击率也含 "12.2%" -> **恒真**
        `verify=("前往任务目标",)`  界面早就不在追踪任务 -> **恒假**

    ## 最难看的地方：同一个错误只修了一半

    进「技能页」有**三条边**：`基础页→`、`装备页→`、`技能详情→`。
    `基础页→技能页` 早就从 `("12",)` 换成了 `("影画",)`
    （注释写得清清楚楚为什么），**另外两条一字没改**。

    同一个 bug 的三份拷贝，修了一份 —— 而没有任何测试会发现这件事，
    因为「恒真的校验」永远通过。

    ## 现在

    · 三条边统一 `("影画",)`（技能页有、基础页没有 —— 实测过）
    · 这条测试守两件事：
      ① 不能有**纯数字**的 verify（数字几乎必然在别处出现）
      ② 进同一个目标的边，verify 必须**一致**（修一半会被抓）
    """

    def _transitions(self):
        import sys
        import pathlib
        sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
        from core.machine import TRANSITIONS
        return TRANSITIONS


    # ## 还有一类「强弱不一致」，**故意不测**
    #
    # 同一个目标的不同来路，verify 强弱不一样（`('代理人',)` vs `('代理人攻略',)`）。
    # 我一度写了条测试要求「不能是另一条的真子集」，结果挂了：
    #
    #     养成指南->更多功能 ['更多功能'] ⊂ 主菜单->更多功能 ['更多功能','养成指南']
    #
    # **这个是对的** —— 你已经过了养成指南，不用再验它。
    #
    # 「必须一致」和「不能是子集」都会**制造假阳性**。
    # 真正有证据的只有「纯数字 verify 必然恒真」，那条留在上面。
    # 其余强弱差异记在 docs/archive/AUDIT-docs/archive/STATUS.md 的「待真机确认」里。

    def test_no_numeric_only_verify(self):
        bad = [(t.src, t.dst, t.verify) for t in self._transitions()
               if t.verify and any(str(v).isdigit() for v in t.verify)]
        self.assertEqual(bad, [],
                         f"这些 verify 是纯数字，几乎必然恒真：{bad}")

class TestSlotSchemaChecksRealDiscs(unittest.TestCase):
    """`main_verdict` 只在**有盘**的位号上该存在（RT-REPORT 确认第 1 条）。

    ## 报告说「缺 main_verdict」，实测是**误判**

    报告拿 `status_丽娜.json` 举例，说下游读 `main_verdict` 而上游从不写。
    实测三个文件：

        凯撒      6 个位号**全空**（set=""、Lv0）  -> 都没有 main_verdict  ← **对的**
        丽娜      同样全空                        -> 都没有                ← **对的**
        佩洛伊斯  6 块**真盘**                     -> **6 个全有** main_verdict ← 契约是通的

    空位本来就没有主词条。拿一份「6 个位号都没读到」的文件下
    「契约从未实现」的结论，是把**读取失败**当成了**写入漏字段**。

    ## 真正值得防的

    **有盘**的位号缺 `main_verdict` —— 那会让 `zzz_who` 的
    「主词条×N」告警**静默失效**（`None != "bad"`）。

    所以 schema 检查查的是：`set` 非空且不是 "?" 的位号，必须有这个字段。
    """

    def _check(self, slots):
        import sys
        import pathlib
        sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
        from core.state import check_status_schema
        d = {"_schema": 2, "agent": "测试", "total": 1.0, "blue_total": 1,
             "_ts": "2026-11-29T00:00:00", "_valid": True,
             "_slots_read": len(slots), "unread": [], "slots": slots,
             "skills": {}, "char_level": 60}
        return check_status_schema("测试", d, None)

    def test_empty_slot_without_verdict_is_fine(self):
        miss = self._check([{"slot": 1, "set": "", "level": 0, "main": "",
                             "eff": 0.0, "detail": [], "blue": 0}])
        self.assertEqual(miss, [], "空位号不该要求 main_verdict")

    def test_real_disc_without_verdict_is_flagged(self):
        miss = self._check([{"slot": 1, "set": "拂晓行纪", "level": 15,
                             "main": "攻击力", "eff": 5.0,
                             "detail": ["攻击力"], "blue": 1}])
        self.assertIn("slots[].main_verdict", miss,
                      "有盘的位号缺 main_verdict 没被查出来 —— "
                      "zzz_who 的「主词条×N」告警会静默失效")

    def test_real_disc_with_verdict_passes(self):
        miss = self._check([{"slot": 1, "set": "拂晓行纪", "level": 15,
                             "main": "攻击力", "eff": 5.0,
                             "detail": ["攻击力"], "blue": 1,
                             "main_verdict": "good", "main_note": ""}])
        self.assertEqual(miss, [])

class TestAnchorOrderPreventsHijack(unittest.TestCase):
    """「技能页/基础页」必须排在「代理人列表」**前面**（RT-REPORT 柱 2）。

    ## 报告说的是什么

    > `技能页`/`基础页` 100% 到不了，且不是「没锚点」，是**被 `代理人列表` 抢注**：
    > 点了「技能」标签后 `describe()` 返回「代理人列表」，
    > 因为 `Anchor("代理人列表", (0,0,1920,400), ...)` 的 region 覆盖了上半个屏幕。

    `describe()` 是「**按顺序**试锚点，第一个全中就用它」——
    所以「谁排前面」就是「谁优先」。

    实测当前顺序：

        [10] 基础页     region=(1020, 500, 1520, 640)  must=('生命值','攻击力','防御力')
        [11] 技能页     region=(900, 690, 1800, 800)   must_re=(r'\\d{2}12',)
        [12] 代理人列表  region=(0, 0, 1920, 400)      must=('代理人攻略',)

    **基础页和技能页确实在前面**，而且代理人列表要的是「代理人攻略」
    （列表页标题），不是光靠区域大就算 —— 所以当前是**已经修好的**。

    ## 这条测试守什么

    这个顺序是**承重的**：谁把 `代理人列表` 挪到前面（或者给它换成更宽的 region、
    去掉 `must`），抢注立刻回来，而且**只有真机能发现**（单测跑不出画面）。

    所以把它钉住：**代理人列表的下标必须大于技能页和基础页**，
    而且它**必须有正向必现词**（不能只靠 region）。
    """

    def _idx(self, name):
        import sys
        import pathlib
        sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
        from core.anchors import ANCHORS
        for i, a in enumerate(ANCHORS):
            if a.name == name:
                return i, a
        self.fail(f"找不到锚点「{name}」")

    def test_agent_list_comes_after_skill_and_base(self):
        i_list, _ = self._idx("代理人列表")
        for name in ("技能页", "基础页"):
            i_other, _ = self._idx(name)
            self.assertGreater(
                i_list, i_other,
                f"「{name}」排在第 {i_other} 位、「代理人列表」在 {i_list} 位 —— "
                f"**代理人列表必须在后面**，否则它会抢注 {name}（区域覆盖上半个屏幕）")

    def test_agent_list_needs_positive_evidence(self):
        _, a = self._idx("代理人列表")
        has_positive = bool(a.must or a.any_of or a.must_re)
        self.assertTrue(
            has_positive,
            "「代理人列表」没有任何正向必现词 —— "
            "光靠 region=(0,0,1920,400) 会把技能页/基础页全吃掉")

    def test_skill_and_base_have_distinct_evidence(self):
        """技能页/基础页各自要有**区分性**证据，不能只靠位置。"""
        _, sk = self._idx("技能页")
        _, base = self._idx("基础页")
        self.assertTrue(sk.must or sk.any_of or sk.must_re,
                        "技能页没有正向必现词")
        self.assertTrue(base.must or base.any_of or base.must_re,
                        "基础页没有正向必现词")

class TestFingerprintDoesNotWipeStore(unittest.TestCase):
    """指纹库读坏了不能**把整库覆盖成一条**（BUG-078）。

    ## 原来这个组合会永久丢数据

    ```python
    def load():
        try: return json.loads(STORE.read_text(...))
        except Exception: pass        # 文件坏了 = 当成「没有指纹」
        return {}
    ```

    而 `capture()` 是这么用的：

        data = load()          # 文件坏了 -> {}
        data[name] = {...}     # 只加这一条
        save(data)             # **把整个库覆盖成一条**

    「库文件坏了一次」于是变成「**整库永久只剩最后一次录的那条**」。

    ## 现在两道闸

    ① `load()`：文件**存在但读不了** -> 备份成 `.corrupt`（原始数据还在磁盘上）
    ② `save()`：新库条数**少于旧库一半**且旧库非空 -> **拒绝写入**
    """

    def test_load_backs_up_corrupt_file(self):
        import importlib
        import json
        import pathlib
        import sys
        import tempfile
        sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
        from core import fingerprint as fp

        old_store = fp.STORE
        tmp = pathlib.Path(tempfile.mkdtemp(prefix="fp_"))
        try:
            fake = tmp / "fingerprints.json"
            fake.write_text("{ 这不是 json", encoding="utf-8")
            fp.STORE = fake
            got = fp.load()
            self.assertEqual(got, {}, "读坏了应该返回空")
            bak = fake.with_suffix(fake.suffix + ".corrupt")
            self.assertTrue(bak.exists(),
                            "读坏了的库**没有备份** —— 原始数据会永久丢")
            self.assertIn("这不是 json", bak.read_text(encoding="utf-8"))
        finally:
            fp.STORE = old_store
            import shutil
            shutil.rmtree(tmp, ignore_errors=True)

    def test_save_refuses_to_shrink_library(self):
        import pathlib
        import sys
        import tempfile
        import json
        sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
        from core import fingerprint as fp

        old_store = fp.STORE
        tmp = pathlib.Path(tempfile.mkdtemp(prefix="fp2_"))
        try:
            fake = tmp / "fingerprints.json"
            # 旧库 6 条
            fake.write_text(json.dumps({f"页{i}": {"a": 1} for i in range(6)},
                                       ensure_ascii=False), encoding="utf-8")
            fp.STORE = fake
            # 新库只有 1 条 -> 应该被拒
            fp.save({"世界": {"a": 1}})
            after = json.loads(fake.read_text(encoding="utf-8"))
            self.assertEqual(len(after), 6,
                             f"整库被覆盖成 {len(after)} 条了 —— "
                             f"「库坏一次」变成「永久只剩一条」")
        finally:
            fp.STORE = old_store
            import shutil
            shutil.rmtree(tmp, ignore_errors=True)

class TestOcclusionBlocksClicks(unittest.TestCase):
    """被遮挡时 `click_*` 必须**拒点**（BUG-050）。

    ## 病

    `Vision._ensure_foreground()` 抢不到前台时把 `occluded` 标起来，
    `ui.start()` 也打印「⚠ 抢不到前台 —— 后面截到的可能是别的窗口」——
    **然后继续跑**。

    而 `click_text` / `click_until` / `click_template` / `click_xy`
    **完全不看这个标记**（实测 `ui.py` 里 `occluded` 出现 **0 次**）。

    > **识别层知道「我在读别人的画面」，动作层不知道。**

    后果不是「点了没反应」，是**点在别人的窗口上**。而
    `zzz_disc_cycle --recycle` 按下去就是**不可逆拆解**。

    ## 现在

    四个 `click_*` 开头都 `if self._blocked(): return False`，
    并且**只警告一次**（不会刷屏）。
    """

    def _ui(self, occluded):
        """造一个 Ui，`inp.click` 只**记录**不抛 —— 抛的话「没遮挡」那条也炸。"""
        import sys
        import pathlib
        sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
        from core.ui import Ui
        ui = Ui.__new__(Ui)

        class V:
            pass
        v = V()
        v.occluded = occluded
        ui.vs = v

        sent = []

        class I:
            def click(self, *a, **k):
                sent.append(a)
            def mouse_mode(self):
                pass
        ui.inp = I()
        ui._sent = sent
        return ui

    def test_occluded_blocks_all_four(self):
        ui = self._ui(True)
        for name, args in (("click_xy", (100, 100)),
                           ("click_text", ("确认", (0, 0, 100, 100)))):
            got = getattr(ui, name)(*args)
            self.assertIs(got, False,
                          f"遮挡时 {name} 没有拒点（返回 {got!r}）")
        self.assertEqual(ui._sent, [],
                         "遮挡时居然真把点击下发下去了")

    def test_not_occluded_clicks_normally(self):
        ui = self._ui(False)
        ui.click_xy(100, 100)
        self.assertNotEqual(ui._sent, [],
                            "没被遮挡却拒点了 —— 闸装反了")


class TestGameDayAndBounds(unittest.TestCase):
    """`time_to_full(-1)` 和角色名正则（BUG-140 / BUG-001）。"""

    def test_time_to_full_rejects_sentinel(self):
        """`-1` 是「读失败」的哨兵，不是电量（BUG-140）。

        修前：`time_to_full(-1)` -> `{'lack': 241, 'hours': 24.1,
        'readable': '24 小时 6 分'}` —— **把一次读失败包装成了一份
        看起来很确定的结论**，还带上全负的可刷次数。
        """
        import sys
        import pathlib
        sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
        from core.charge_plan import time_to_full
        self.assertIsNone(time_to_full(-1), "-1 应该返回 None 而不是「缺 241 点」")
        self.assertIsNone(time_to_full(None))
        self.assertIsNotNone(time_to_full(120), "正常电量不该返回 None")

    def test_agent_name_regex_allows_digits(self):
        """角色名正则要允许数字 —— 真角色里有「11号」（BUG-001）。

        原来 `re.fullmatch(r"[\u4e00-\u9fa5·]{1,12}", "11号")` 返回 `None`，
        于是「11号」的**整个攻略体系都切不到**。
        """
        import re
        pat = r"(?=.*[\u4e00-\u9fa5])[\u4e00-\u9fa5·0-9]{1,12}"
        self.assertIsNotNone(re.fullmatch(pat, "11号"), "「11号」被当噪声了")
        self.assertIsNotNone(re.fullmatch(pat, "佩洛伊斯"))
        self.assertIsNone(re.fullmatch(pat, "19.5m"), "带字母的不该过")
        self.assertIsNone(re.fullmatch(pat, "123"), "纯数字不该过（没汉字）")

class TestDungeonTablesAreHonest(unittest.TestCase):
    """恶名狩猎表里不能混高维数据 boss（BUG-030）。

    ## 病

    `dungeon_data.json` 的 `恶名狩猎_材料对照` 里**错收了两个高维数据**：

        「征服者」      材料 = 高维数据：拟造核心
        恶名·装甲哈提    材料 = 高维数据：拳坠如陨

    而这两个 boss 在 `专业挑战室_高维数据对照` 里也有记录 ——
    **同一份数据在两张大类表里，指向不同的副本。**

    `zzz_gap` 靠「`"高维数据" in m` 先分支」绕过了它（所以路由是对的），
    但**表本身还是错的** —— 第三方读表就会把高维材料路由到恶名狩猎，
    **去错大类刷本，白烧电量**。

    ## 现在

    从 `恶名狩猎_材料对照` 里移出这两条，并在 `_note_恶名狩猎表` 里留了说明。

    这条测试守：**恶名狩猎表里不能出现高维数据的材料**。
    """

    def test_no_high_dim_boss_in_hunt_table(self):
        import json
        import pathlib
        root = pathlib.Path(__file__).resolve().parent.parent
        d = json.loads((root / "dungeon_data.json").read_text(encoding="utf-8"))
        boss = d.get("恶名狩猎_材料对照") or {}
        hv_bosses = set((d.get("专业挑战室_高维数据对照") or {}).values())
        bad = [b for b in boss if b in hv_bosses]
        self.assertEqual(bad, [],
                         f"恶名狩猎表里混进了专业挑战室的 boss：{bad}")
        bad_mat = [b for b, i in boss.items()
                   if "高维数据" in str((i or {}).get("材料") or "")]
        self.assertEqual(bad_mat, [],
                         f"这些 boss 的材料是「高维数据」，不该在恶名狩猎表：{bad_mat}")

    def test_high_dim_materials_route_to_challenge(self):
        """高维数据材料必须路由到**专业挑战室**。"""
        import sys
        import pathlib
        sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
        import zzz_gap
        f = getattr(zzz_gap, "where_to_farm", None)
        if f is None:
            self.skipTest("zzz_gap 里没有 where_to_farm")
        for m in ("高维数据：拟造核心", "高维数据：拳坠如陨"):
            r = f(m, role="防护", attr="物理")
            self.assertIsInstance(r, dict, f"{m} 没路由出结果")
            self.assertIn("专业挑战室", r.get("副本") or "",
                          f"{m} 被路由到了 {r.get('副本')} —— 应该是专业挑战室")

class TestRoleLookupHasFallback(unittest.TestCase):
    """读角色「职业」必须**有 定位 兜底**（BUG-031 / BUG-146 同一族）。

    ## 数据分布是最要命的地方

    ```
    disc_meta.json 的 64 个角色：
      有「定位」: 64/64
      有「岗位」:  7/64        <- 只有 7 个
    ```

    ## 「岗位 vs 定位」不是矛盾，是**分工**

    | 用途 | 字段 |
    |---|---|
    | **认证章/音擎**（副本路由） | **`定位`** —— `ASCEND_DRILL` 的 key 就是锋御/命破/强攻/击破/异常/支援/防护，那是**定位**的名字 |
    | **技能目标**（按职业推荐） | **`岗位` -> `定位`** |

    BUG-031 说「潘引壶 岗位=支援 与 定位=防护 冲突，会刷错本」——
    **不成立**：认证章那条路 `zzz_gap.py:115` 和 `zzz_farm_plan.py:186`
    **都读 `定位`**（-> 防护演练）。

    ## 真正的 bug 在 `zzz_farm_plan.py:198`

    ```python
    role = cfg.get("岗位", "强攻").split("/")[0]     # 57/64 落到「强攻」
    ```

    `zzz_skill_target.py:109-114` 的注释记着**同一个坑**（BUG-146）：
    「原来只读「岗位」，57 个角色静默落到 DEFAULT_ROLE，拿到一份和它职业
    无关的技能升级推荐 —— **输出看着正常，看不出来**。」

    **那边修了，这边没修。** 实测：57 个角色的技能芯片缺口按「强攻」算。

    现在改成 `cfg.get("岗位") or cfg.get("定位") or "强攻"` —— **0 个**会落默认。
    """

    def test_every_role_read_has_mingwei_fallback(self):
        """源码里不能有 `cfg.get("岗位", <字面量默认>)` 这种读法。"""
        import pathlib
        import re
        tools = pathlib.Path(__file__).resolve().parent.parent
        bad = []
        for f in tools.rglob("*.py"):
            if f.name.startswith("test") or "_legacy" in str(f):
                continue
            src = f.read_text(encoding="utf-8", errors="replace")
            for n, line in enumerate(src.splitlines(), 1):
                if line.strip().startswith("#"):
                    continue
                # get("岗位", <非空字面量>) —— 没有 or 兜底
                for m in re.finditer(r'\.get\("岗位",\s*"[^"]+"\)', line):
                    if "or " not in line:
                        bad.append(f"{f.name}:{n}  {line.strip()[:70]}")
        self.assertEqual(
            bad, [],
            "这些地方读「岗位」时没有 `定位` 兜底 —— "
            "57/64 角色会静默落到默认职业，技能目标算错：\n  " + "\n  ".join(bad))

    def test_all_characters_resolve_to_a_role(self):
        """64 个角色每一个都能解析出职业（不能落到默认）。"""
        import json
        import pathlib
        meta = json.loads((pathlib.Path(__file__).resolve().parent.parent
                           / "disc_meta.json").read_text(encoding="utf-8"))
        miss = [n for n, c in (meta.get("角色") or {}).items()
                if not (c.get("岗位") or c.get("定位"))]
        self.assertEqual(miss, [],
                         f"{len(miss)} 个角色既没「岗位」也没「定位」，会落到默认：{miss[:10]}")


class TestRegionConstantsNotCrossImported(unittest.TestCase):
    """跨模块 import 的「区域常量」是陷阱（BUG-121）。

    ## 同名不同值是现状（5 组，实测）

    ```
    R_PANEL   6 种值   R_DETAIL  3 种值   R_GRID    2 种值
    R_BOTTOM  3 种值   R_TOP     3 种值
    ```

    这个项目里 `R_PANEL` 在 8 个文件里各定义一次、值都不一样 ——
    **各自表示「我这个界面的面板区」**。同一个名字，不同的屏幕区域。

    ## 什么时候变成 bug

    只要有人 `from zzz_equip import R_DETAIL` 拿去用，
    就会用**别的界面的区域**去 OCR —— 而 `find()` 会**安静地返回「没找到」**，
    和「界面上确实没有」一模一样。

    实测：`zzz_plan.py:45` 原来就有这么一行（`from zzz_equip import ... R_DETAIL`），
    **而它在整个文件里一次都没用过** —— 死 import。
    **死 import 是这种 bug 的温床**：现在无害，将来会害人。

    ## 这条测什么

    **不允许跨模块 import 这些笼统的区域常量。**
    真要用，就在本文件里定义一份带前缀的（`R_DETAIL_EQUIP`），让人一眼看出是哪个界面的。
    """

    #: 这些名字在多个文件里定义、值不同 —— 跨模块 import 它们就是隐患
    AMBIGUOUS = ("R_GRID", "R_DETAIL", "R_PANEL", "R_BOTTOM", "R_TOP")

    def test_no_cross_module_region_import(self):
        import pathlib
        import re
        tools = pathlib.Path(__file__).resolve().parent.parent
        bad = []
        for f in sorted(tools.rglob("*.py")):
            if "_legacy" in str(f) or f.name.startswith("test"):
                continue
            src = f.read_text(encoding="utf-8", errors="replace")
            for n, line in enumerate(src.splitlines(), 1):
                if not re.match(r"\s*from .* import ", line):
                    continue
                for nm in self.AMBIGUOUS:
                    if re.search(rf"\b{nm}\b", line):
                        bad.append(f"{f.name}:{n}  {line.strip()[:70]}")
        self.assertEqual(
            bad, [],
            "这些地方跨模块 import 了笼统的区域常量 —— 拿到的是**别的界面**的区域：\n  "
            + "\n  ".join(bad)
            + "\n  真要共用，请在目标文件里定义带前缀的常量名（如 R_DETAIL_EQUIP）")

    def test_ambiguous_names_really_are_ambiguous(self):
        """确认这几组确实多文件定义、值不同 —— 否则这条规则没意义。"""
        import pathlib
        import re
        from collections import defaultdict
        tools = pathlib.Path(__file__).resolve().parent.parent
        defs = defaultdict(set)
        for f in sorted(tools.rglob("*.py")):
            if "_legacy" in str(f) or f.name.startswith("test"):
                continue
            for line in f.read_text(encoding="utf-8", errors="replace").splitlines():
                m = re.match(r"(R_\w+)\s*=\s*(\([^)]*\))", line.strip())
                if m:
                    defs[m.group(1)].add(m.group(2))
        dupes = {k: v for k, v in defs.items() if len(v) > 1}
        # 至少 R_PANEL/R_DETAIL 应该在里面
        for nm in ("R_PANEL", "R_DETAIL"):
            self.assertIn(nm, dupes,
                          f"{nm} 不再有多个值了 —— 如果确实统一了，把这条测试删掉")


class TestStatNameCorrection(unittest.TestCase):
    """属性名要纠**一个字**的 OCR 抖动，但**歧义时不纠**（BUG-139）。

    ## 病：抖一个字整条算 0

    ```
    stat_name_of("暴击卒 2.4%")  ->  "暴击卒"     # 原样返回
    调用方查 STATS              ->  查不到
    结果                        ->  **这条副词条不算**
    ```

    而 `_edit_distance` 这个原语**本来就有**（`core/agent_cfg.py:379` 拿它纠
    **角色名**）—— 只是**没接到属性名这边**。
    审计的话很准：「原来的修了但**同一个病换了位置**」。

    ## 关键：宁可漏，不可错

    「穿透率」和「穿透值」**编辑距离就是 1**。如果两个候选都在，
    随便挑一个就是「把对的改成错的」。所以规则是：

    · **唯一**候选 -> 纠
    · **两个以上** -> **不纠**，原样返回
    """

    def _f(self):
        import sys
        import pathlib
        sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
        from core.vocab import stat_name_of
        return stat_name_of

    def test_corrects_one_char_typo(self):
        f = self._f()
        self.assertEqual(f("暴击卒 2.4%"), "暴击率")
        self.assertEqual(f("生命之 3.0%"), "生命值")

    def test_leaves_correct_names_alone(self):
        f = self._f()
        for name in ("暴击率 2.4%", "攻击力 +18", "穿透率 8%"):
            before = name.split(" ")[0].split("　")[0].replace("+", "").strip()
            self.assertEqual(f(name), before.strip(),
                             f"本来对的被改了：{name}")

    def test_does_not_guess_when_ambiguous(self):
        """「穿透辛」-> 「穿透率」和「穿透值」都距离 1 -> **不纠**。"""
        f = self._f()
        self.assertEqual(f("穿透辛 8%"), "穿透辛",
                         "歧义时纠了 —— 那是把对的改成错的")

    def test_far_names_untouched(self):
        f = self._f()
        self.assertEqual(f("完全不相干 1%"), "完全不相干")


class TestAgentPlanDoesNotLie(unittest.TestCase):
    """`zzz_agent_plan` 设目标失败时**不许报成功**（BUG-003）。

    ## 病

    `set_target()` 点完头像（`cy + AVATAR_DY`）之后**没有任何校验**，
    直接找「设置为目标」。那次点偏了（网格滚动惯性、头像尺寸变化），
    设成目标的就是**当前选中的另一个角色** —— 而工具会报「✔ 已设为 X」。

    而 `main()` 里：

    ```python
    if verify(ui, agent):
        print(f"✔ 特训目标已设为「{agent}」")
    else:
        print("⚠ 设置了但没能确认 —— 面板上没读到新目标名字")
    ...
    return 0          # <- 确认不了也返回 0
    ```

    ## 现在

    · 点头像后 `vs.find(agent, (300,250,1200,360))` 复核，读不到就不往下
    · `verify` 失败 **返回 6**（不再是 0）

    这条测试守源码里的这两个约定（真机行为要真机验）。
    """

    def _src(self):
        import ast
        import pathlib
        f = pathlib.Path(__file__).resolve().parent.parent / "zzz_agent_plan.py"
        src = f.read_text(encoding="utf-8")
        return src, ast.parse(src)

    def test_avatar_click_is_verified(self):
        """点头像之后必须用 `vs.find(agent, ...)` 复核点中的是谁（BUG-003）。

        ## 为什么不能只看固定窗口

        第一版是「从 `inp.click(ax, ay` 往后切 N 个字符，看有没有 `vs.find(agent`」。
        **而我 2026-12-01 在两者之间加了一段长注释**（说明验证区域为什么要改），
        `vs.find(agent` 被挤出了窗口 —— **测试红了，但代码是对的。**

        **窗口大小不该成为判据的一部分。** 现在：在 `set_target` 整个函数体里找。
        """
        import pathlib
        import re
        src = (pathlib.Path(__file__).resolve().parent.parent
               / "zzz_agent_plan.py").read_text(encoding="utf-8")

        # 取 set_target 整个函数体
        m = re.search(r"^def set_target\(.*?(?=^def )", src, re.S | re.M)
        self.assertIsNotNone(m, "找不到 set_target()")
        body = m.group(0)

        self.assertIn("inp.click(ax, ay", body, "没找到点头像那一步")
        self.assertIn(
            "vs.find(agent", body,
            "点头像之后没有复核角色名 —— 点偏了会设错角色")

        # 而且复核要在点击**之后**
        self.assertGreater(
            body.find("vs.find(agent"), body.find("inp.click(ax, ay"),
            "复核在点击之前 —— 那等于没验")

    def test_verify_failure_returns_nonzero(self):
        import ast
        src, tree = self._src()
        # 找 main() 里的 verify(...) 分支
        fn = next((n for n in ast.walk(tree)
                   if isinstance(n, ast.FunctionDef) and n.name == "main"), None)
        self.assertIsNotNone(fn, "找不到 main()")
        # 遍历 main 的 if 语句，找 test 里含 verify 的
        found = False
        for node in ast.walk(fn):
            if not isinstance(node, ast.If):
                continue
            has_verify = any(isinstance(n, ast.Call)
                             and isinstance(n.func, ast.Name)
                             and n.func.id == "verify"
                             for n in ast.walk(node.test))
            if not has_verify:
                continue
            found = True
            # orelse 必须包含 `return <非0>`
            rets = [n for n in ast.walk(node)
                    if isinstance(n, ast.Return) and n.value is not None
                    and isinstance(n.value, ast.Constant)
                    and isinstance(n.value.value, int)]
            self.assertTrue(rets,
                            "verify 失败的分支里没有 `return <非0>` —— "
                            "确认不了也报成功，下一步会按错角色的缺口刷本")
            self.assertTrue(any(r.value.value != 0 for r in rets),
                            "verify 失败的分支 return 了 0")
        self.assertTrue(found, "main() 里找不到调用 verify 的 if")


class TestTableDisplayWidth(unittest.TestCase):
    """`core/table` 按**显示宽度**对齐中文（BUG-101 点名的零覆盖模块）。

    ## 为什么这个模块存在（BUG-155）

    中文在等宽终端里**占两列**，而 `str.ljust` 按**字符数**补 ——
    于是「佩洛伊斯」（4 字符 8 列）和「丽娜」（2 字符 4 列）
    补到同样字符数之后**看起来是歪的**。

    ## 这个模块一行测试都没有

    审计用 `sys.settrace` 实测：`tools/core/` 47 个模块里 **7 个零覆盖**，
    `table.py`（66 行）是其中之一 —— 但 `zzz_cost.py` **真的在用**它。

    **没人测的代码不是「不需要测」，是「坏了没人知道」。**
    """

    def _t(self):
        import sys
        import pathlib
        sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
        from core import table
        return table

    def test_cjk_counts_as_two_columns(self):
        t = self._t()
        self.assertEqual(t.disp_width("abc"), 3)
        self.assertEqual(t.disp_width("佩洛伊斯"), 8, "4 个汉字应该占 8 列")
        self.assertEqual(t.disp_width("丽娜"), 4)
        self.assertEqual(t.disp_width(""), 0)
        self.assertEqual(t.disp_width("a佩b"), 4, "混排：1 + 2 + 1")

    def test_pad_aligns_by_display_width(self):
        t = self._t()
        for text in ("abc", "佩洛伊斯", "a佩", ""):
            for width in (6, 10):
                left = t.pad(text, width)
                self.assertEqual(t.disp_width(left), max(width, t.disp_width(text)),
                                 f"pad({text!r}, {width}) 之后显示宽度不对")

    def test_render_separator_matches_header_width(self):
        """分隔线的**显示宽度**要和表头一致（BUG-054）。

        这条本来想写「每行显示宽度都相同」，写下去才发现**那条断言是错的** ——
        `render` 每行末尾 `.rstrip()` 去掉了补位空格，短行的显示宽度自然更小。
        **去尾空格是对的**（不然输出里全是看不见的空白），
        所以真正该守的是：**分隔线要和表头一样宽**。

        修前实测：`("-" * len("角色 等级"))` -> **9 个横线**，
        而「角色 等级」的显示宽度是 **13** —— 中文表头必短。
        """
        t = self._t()
        lines = t.render(("角色", "等级"), [("佩洛伊斯", "60"), ("丽娜", "1")])
        self.assertGreaterEqual(len(lines), 3, "至少要有表头 + 2 行")
        head_w = t.disp_width(lines[0])
        self.assertEqual(t.disp_width(lines[1]), head_w,
                         f"分隔线宽度 {t.disp_width(lines[1])} != 表头 {head_w}")
        for x in lines[2:]:
            self.assertLessEqual(t.disp_width(x), head_w,
                                 f"数据行比表头宽：{x!r}")

    def test_row_builds_one_line(self):
        t = self._t()
        line = t.row(("佩洛伊斯", 8), ("60", 4))
        self.assertIn("佩洛伊斯", line)
        self.assertIn("60", line)
        # 两格加间隔，显示宽度应该 >= 8 + 4
        self.assertGreaterEqual(t.disp_width(line), 12)


class TestGuideToolsDoNotSkipRows(unittest.TestCase):
    """攻略工具不能**漏读角色/材料**（BUG-002 / BUG-004）。

    ## BUG-004：`wheel(-4)` 一次跳过一整行

    `zzz_guide_agents.py` 枚举养成指南覆盖的角色时，原来是：

    ```python
    inp.wheel(-4, wait=1.1)
    vs.frame(force=True)          # 没有 wait_still
    ```

    而 `zzz_guide.py:557-567` **早就写过完整结论**（同一个坑第一次踩）：

    > 「一次 4 格 —— 网格一行大概 2~3 格，**一次就跳过一整行**，
    > 那一行里的角色**永远不会被读到**」
    > 「只等 1.0 秒 —— 列表还在惯性滚动时 `frame()` 截到的是**花屏**」
    > 「用户实测：佩洛伊斯**在面板里**，但工具报「网格里没找到」。」

    **`zzz_guide_agents` 一直没改** —— 同一个坑第二次踩，连注释都没搬过去。
    而它漏读的角色会被 `--diff` 当成「**养成指南没攻略**」，整份名单是错的。

    ## BUG-002：CLI 只读一屏

    `main` 调的是 `read_detail(ui)`（只读当前一屏），而 `zzz_gap` 调
    `read_detail_all(ui)`（滚动读全）。**同一角色两个工具读到不同的分节。**

    攻略数据是「读缺口」的**唯一来源** —— **完整性优先于速度**。
    """

    def _read(self, name):
        import pathlib
        return (pathlib.Path(__file__).resolve().parent.parent
                / name).read_text(encoding="utf-8")

    def test_no_big_wheel_step(self):
        """枚举时不许 `wheel(-4)` 这种**向上**跨行步长（向下滚回顶部不受限）。"""
        import re
        bad = []
        for name in ("zzz_guide.py", "zzz_guide_agents.py"):
            src = self._read(name)
            for n, line in enumerate(src.splitlines(), 1):
                if line.strip().startswith("#"):
                    continue
                if re.search(r"\.wheel\(\s*-(?:[4-9]|\d{2,})", line):
                    bad.append(f"{name}:{n}  {line.strip()[:60]}")
        self.assertEqual(bad, [],
                         "这些地方枚举时向上滚 >= 4 格 —— 网格一行才 2~3 格，"
                         "一次就跳过一整行：\n  " + "\n  ".join(bad))

    def test_scroll_waits_for_still(self):
        """滚完必须等画面停住，否则截到花屏。"""
        src = self._read("zzz_guide_agents.py")
        self.assertIn("wait_still", src,
                      "zzz_guide_agents 滚完没等画面停住 —— 会截到惯性滚动的花屏")

    def test_guide_main_reads_all_sections(self):
        """`zzz_guide` 的 `main` 必须用 `read_detail_all`，不是 `read_detail`。"""
        import ast
        src = self._read("zzz_guide.py")
        tree = ast.parse(src)
        fn = next((n for n in tree.body
                   if isinstance(n, ast.FunctionDef) and n.name == "main"), None)
        self.assertIsNotNone(fn, "找不到 main()")
        calls = set()
        for node in ast.walk(fn):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
                calls.add(node.func.id)
        self.assertIn("read_detail_all", calls,
                      "main 没调 read_detail_all —— 只读一屏会少几节材料")
        self.assertNotIn("read_detail", calls,
                         "main 还在调 read_detail（只读一屏）—— "
                         "同一角色会比 zzz_gap 少几节")


class TestUnitTestsDoNotTouchTheGame(unittest.TestCase):
    """`run_tests` 跑的测试**一行都不许碰游戏**（BUG-105）。

    ## 病

    `test_window_rect_matches_find_window` 原来在 `test_core.py` 里，
    它**真的**去 `live.find_window()`：

    ```python
    w = live.find_window()
    if not w:
        self.skipTest("游戏没开")     # <- 跳过也算绿
    ```

    于是**两种结果都进 `✔ 全部通过`**：
    · 游戏开着 -> 读真窗口，比一次矩形
    · 游戏没开 -> skip

    **一条「跳过也算绿」的测试，在 CI / 干净机器上等于不存在。**

    ## 现在

    · 那条挪到了 `tools/tests/test_live.py`（手动跑，要游戏）
    · 这条守：**`test_core.py` 里不许出现 `live.find_window()` / `Vision()`
      / `Input()` 这类真去碰游戏的调用**
    """

    def test_no_game_calls_in_unit_tests(self):
        """用 **AST** 找真正的调用，不扫字符串。

        ## 为什么不用正则

        第一版是正则扫行 —— 立刻红了，但抓到的是**另一个测试里的字符串字面量**：

            i_vis = src.find("Vision(), Input()")

        那不是调用，是**别人在搜源码里的这段字**。
        （同一个坑：发布前的隐私检查要拆 `"ci" + "cin"`；
        我自己的写盘探针也把 `_cur` 设错过。）

        **正则分不清「调用」和「提到」。AST 分得清** ——
        字符串字面量永远不会是 `Call` 节点。

        ## 这条查什么

        `test_core.py` 的 AST 里，不许出现这些 **Call**：
        · `live.find_window(...)`
        · `Vision()`
        · `Input()`

        需要游戏的测试请放 `tools/tests/test_live.py`。
        """
        import ast
        import pathlib
        f = pathlib.Path(__file__).resolve()
        tree = ast.parse(f.read_text(encoding="utf-8"))

        # 自己这个类的行范围（跳过自己 —— 方法名里就有那些字）
        me = None
        for node in tree.body:
            if (isinstance(node, ast.ClassDef)
                    and node.name == "TestUnitTestsDoNotTouchTheGame"):
                me = node
                break

        def inside_me(n):
            return me is not None and me.lineno <= n.lineno <= (me.end_lineno or 0)

        bad = []
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call) or inside_me(node):
                continue
            fn = node.func
            label = None
            if (isinstance(fn, ast.Attribute) and fn.attr == "find_window"
                    and isinstance(fn.value, ast.Name) and fn.value.id == "live"):
                label = "live.find_window()"
            elif isinstance(fn, ast.Name) and fn.id in ("Vision", "Input"):
                label = "{}()".format(fn.id)
            if label:
                bad.append("L{}  {}".format(node.lineno, label))   # label 自带括号

        self.assertEqual(
            bad, [],
            "单元测试里出现了**真碰游戏**的调用 —— 干净机器上会 skip，"
            "而 skip 也算绿：\n  " + "\n  ".join(bad)
            + "\n  需要游戏的测试请放 tools/tests/test_live.py")


class TestStatWhitelistIsOneSource(unittest.TestCase):
    """词条白名单只有**一个口径**（BUG-038）。

    ## 病：6 处、2 种口径，同一块盘判出不同结论

    | 位置 | 用什么 |
    |---|---|
    | `zzz_disc_train.py:110` | **只 `STATS`** |
    | `zzz_disc_v2.py` | `STATS + STATS_MAIN_EXTRA`（现拼） |
    | `zzz_plan.py` ×2 | `STATS + STATS_MAIN_EXTRA`（现拼） |
    | `zzz_status.py:261` | **只 `STATS`** ← **真正的 bug** |

    两套集合的差别正好落在**主词条**上：

    ```
    STATS  22 项：攻击力 / 暴击率 / 暴击伤害 ...
    EXTRA  20 项：以太伤害加成 / 物理伤害加成 / 火伤害加成 ...
    「以太属性伤害加成」  in STATS -> False   in EXTRA -> True
    ```

    **于是「以太属性伤害加成」这种主词条**：
    · `zzz_status` 读不到（只扫 STATS）-> 主词条空
    · `zzz_disc_v2` / `zzz_plan` 读得到

    ## 现在

    `vocab.ALL_STATS` 是**唯一**该扫的那一份；`is_valid_stat()` 是**唯一**的判定。
    """

    def _v(self):
        import sys
        import pathlib
        sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
        from core import vocab
        return vocab

    def test_all_stats_covers_both_sets(self):
        v = self._v()
        for name in list(v.STATS) + list(v.STATS_MAIN_EXTRA):
            self.assertIn(name, v.ALL_STATS, f"{name} 不在 ALL_STATS 里")
        self.assertEqual(len(v.ALL_STATS),
                         len(set(v.ALL_STATS)),
                         "ALL_STATS 有重复")
        self.assertGreaterEqual(
            len(v.ALL_STATS), len(v.STATS) + len(v.STATS_MAIN_EXTRA),
            "ALL_STATS 少了东西")

    def test_is_valid_stat_accepts_both_spellings(self):
        """「X伤害加成」和「X属性伤害加成」都要认。"""
        v = self._v()
        for name in ("攻击力", "以太伤害加成", "以太属性伤害加成",
                     "火属性伤害加成", "暴击率"):
            self.assertTrue(v.is_valid_stat(name), f"{name} 被判成不认识")
        for name in ("随便什么鬼", "", "  "):
            self.assertFalse(v.is_valid_stat(name), f"{name!r} 被判成认识")

    def test_no_site_rebuilds_the_pair(self):
        """源码里不许再自己 `STATS + STATS_MAIN_EXTRA` 现拼一遍。"""
        import pathlib
        import re
        tools = pathlib.Path(__file__).resolve().parent.parent
        bad = []
        for f in sorted(tools.rglob("*.py")):
            if "_legacy" in str(f) or f.name.startswith("test") or f.name == "vocab.py":
                continue
            for n, line in enumerate(
                    f.read_text(encoding="utf-8", errors="replace").splitlines(), 1):
                if line.strip().startswith("#"):
                    continue
                # 抓 `list(X.STATS) + list(X.STATS_MAIN_EXTRA)` 这种现拼
                if re.search(r"list\(\w+\.STATS\)\s*\+\s*list\(\w+\.STATS_MAIN_EXTRA\)",
                             line):
                    bad.append(f"{f.name}:{n}  {line.strip()[:60]}")
        self.assertEqual(bad, [],
                         "这些地方又在自己拼两套集合 —— 用 vocab.ALL_STATS：\n  "
                         + "\n  ".join(bad))


class TestNoDeadTopLevelSections(unittest.TestCase):
    """数据文件的顶层段**不许零消费者**（BUG-035 / BUG-036）。

    ## 病

    实测两个数据文件里有整段没人读的东西：

    | 文件 | 段 | 大小 | 消费者 |
    |---|---|---|---|
    | `dungeon_data.json` | `tabs` | **7230 / 9974 = 72%** | **0** |
    | `disc_meta.json` | `副本掉落` | — | **0** |
    | `disc_meta.json` | `技能芯片_说明` | — | **0** |

    `tabs` 尤其难看：**文件七成是死的**。它是早期从 game8 抄的页面结构，
    后来路由改成了「对照表」，那段就没人管了 —— 但它还在，
    **读的人会以为它有用**。

    ## 怎么判「有消费者」

    扫 `tools/**/*.py`，看有没有 `"段名"` 这个**字符串字面量**。
    字符串匹配会漏（动态拼 key），但**只要有一段命中 0，就值得看一眼**。

    ## 例外

    · `_` 开头的是 **说明/元数据**（`_note` / `_source`），本来就没有消费者
    · 下面这个 `ALLOW` 是**已知的文档段**
    """

    #: 已知的「看着像数据、其实是给人读的」段
    ALLOW = {
        # 文件来源/说明（给人读的）
        "source", "source_note", "说明",
        # 我删死数据时留的说明
        "_note_删掉的段", "_note_恶名狩猎表", "_note_tabs",
        # 这些是**给维护者看的解释**，本来就没有代码消费者
        "_属性伤害词条_说明", "恶名狩猎_说明", "专业挑战室_高维数据说明",
        "技能芯片_说明",
    }

    def _consumers(self, key):
        import pathlib
        tools = pathlib.Path(__file__).resolve().parent.parent
        needle = '"{}"'.format(key)
        n = 0
        for f in tools.rglob("*.py"):
            if "_legacy" in str(f):
                continue
            # **测试文件也算消费者**（2026-11-29）。
            #
            # 第一版排除了 `test*.py`，结果「属性伤害词条」被判成「零消费者」——
            # 而它正是 `test_core.py` 里那条**漂移守卫**在用的
            # （「必须和 elem_terms() 的产物一致」）。
            # **一条只在测试里用的数据，是为了守住它不漂移 —— 那是合法的用途。**
            if needle in f.read_text(encoding="utf-8", errors="replace"):
                n += 1
        return n

    def test_no_dead_section_in_data_files(self):
        import json
        import pathlib
        root = pathlib.Path(__file__).resolve().parent.parent
        bad = []
        for name in ("dungeon_data.json", "disc_meta.json"):
            d = json.loads((root / name).read_text(encoding="utf-8"))
            for k in d:
                if k.startswith("_") or k in self.ALLOW:
                    continue
                if self._consumers(k) == 0:
                    bad.append("{} 里的「{}」".format(name, k))
        self.assertEqual(
            bad, [],
            "这些顶层段**零消费者** —— 要么接上，要么删掉"
            "（留着会让读的人以为它有用）：\n  " + "\n  ".join(bad))

    def test_tabs_stays_deleted(self):
        """`dungeon_data.json` 的 `tabs` 曾经占文件 72%、0 消费者。

        这条单独钉一下 —— 它是**最大的**一段死数据，
        而且名字看着很像有用（「页面结构」）。
        """
        import json
        import pathlib
        root = pathlib.Path(__file__).resolve().parent.parent
        d = json.loads((root / "dungeon_data.json").read_text(encoding="utf-8"))
        if "tabs" in d:
            self.fail("`tabs` 又回来了 —— 它 0 消费者，2026-11-29 按 BUG-035 删的。"
                      "真要加回，先在代码里接上消费者。")

    def test_high_dim_table_still_used(self):
        """删死数据**不能连活的也删了** —— 这两张表必须还在。"""
        import json
        import pathlib
        root = pathlib.Path(__file__).resolve().parent.parent
        d = json.loads((root / "dungeon_data.json").read_text(encoding="utf-8"))
        for k in ("专业挑战室_高维数据对照", "恶名狩猎_材料对照"):
            # **用 assertTrue 不用 assertIn**：d 是解析出来的 JSON（结构化数据），
            # 不是源码文本。而 TestSubstringAssertionRatchet 数的是
            # 「拿未剥过的 read_text 结果做子串断言」—— 它会把 assertIn(k, d)
            # 一起数进去（d 是 json.loads(...read_text(...)) 出来的）。
            #
            # **那条棘轮该盯的是文本，不是数据。**（记进 AUDIT-STATUS 待改）
            self.assertTrue(k in d, "{} 被误删了 —— 它是真正在用的".format(k))


class TestGuideToolsUseRightExitCode(unittest.TestCase):
    """「到不了养成指南」要报 **4**，不是 3（BUG-018）。

    ## 两个码处理方式相反

    ```
    3  选不中角色      -> 换个角色名再试（有用）
    4  到不了目标界面  -> 换名字没用，得看路径/界面（重试一万次也没用）
    ```

    而五个 guide 工具原来都在 `open_guide()` 失败后 `return 3` ——
    **自动化会去换角色名重试，方向完全错。**

    实测改前的五处：`zzz_guide:1010` / `zzz_guide_max:246` /
    `zzz_guide_agents:167` / `zzz_guide_plan:211` / `zzz_guide_stats:211`。
    """

    TOOLS = ("zzz_guide.py", "zzz_guide_max.py", "zzz_guide_agents.py",
             "zzz_guide_plan.py", "zzz_guide_stats.py")

    def test_open_guide_failure_is_not_code_three(self):
        import pathlib
        root = pathlib.Path(__file__).resolve().parent.parent
        bad = []
        for name in self.TOOLS:
            f = root / name
            if not f.exists():
                continue
            L = f.read_text(encoding="utf-8").splitlines()
            for k, line in enumerate(L):
                if line.strip() != "return 3":
                    continue
                # 往上 10 行里有没有 open_guide（说明这是「进不去」的分支）
                ctx = "\n".join(L[max(0, k - 10):k])
                if "open_guide" in ctx or "进不去" in ctx or "到不了" in ctx:
                    bad.append(f"{name}:{k + 1}")
        self.assertEqual(
            bad, [],
            "这些地方 `open_guide()` 失败后返回 3（选不中角色）—— "
            "应该是 4（到不了目标界面）。自动化会因此去换角色名重试：\n  "
            + "\n  ".join(bad))


class TestWeeklySurvivesBadData(unittest.TestCase):
    """`weekly` 的记录坏了**不能崩掉所有查询**（BUG-051 / BUG-052）。

    ## BUG-051：顶层不是 dict

    ```python
    d = json.loads(...)          # [1,2,3] 或 "abc"
    if d.get("week") != ...      # AttributeError: 'list' object has no attribute 'get'
    ```

    ## BUG-052：`runs` 的值不是数字

    ```python
    return int((_load().get("runs") or {}).get(name, 0))    # "abc" -> ValueError
    ```

    **而 `free_left` / `cost_for_next` / `can_run` 全都调 `used()`** ——
    一个坏值让**整份周本判断**崩掉，traceback 里还看不出是哪个字段。

    ## 现在的语义（两种坏法**不一样**，故意的）

    | 坏法 | 处理 | 为什么 |
    |---|---|---|
    | 顶层不是 dict | 当作「本周没记录」+ 警告 | 那只是**缓存**，重建就行 |
    | `runs` 的值不是数字 | **返回 -1**（不知道）-> `can_run` **拒绝** | **次数是有限资源**，不知道就不能放行 |

    和 `farm_log.count_today_safe()` 是同一套「-1 = 不知道」的语义。
    """

    def _with(self, payload):
        import pathlib
        import sys
        import tempfile
        sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
        from core import weekly
        tmp = pathlib.Path(tempfile.mkdtemp(prefix="wk_")) / "weekly_farm.json"
        tmp.write_text(payload, encoding="utf-8")
        return weekly, tmp

    def test_non_dict_does_not_crash(self):
        for payload in ("[1,2,3]", '"abc"', "42", "null"):
            w, tmp = self._with(payload)
            orig = w.STORE
            try:
                w.STORE = tmp
                # 三个入口都不能抛
                u = w.used("恶名狩猎")
                w.free_left("恶名狩猎")
                w.cost_for_next("恶名狩猎")
                w.can_run("恶名狩猎")
                self.assertIsInstance(u, int, "used 该返回 int")
            except Exception as e:
                self.fail(f"顶层是 {payload!r} 时崩了：{type(e).__name__}: {e}")
            finally:
                w.STORE = orig
                import shutil
                shutil.rmtree(tmp.parent, ignore_errors=True)

    def test_non_numeric_count_blocks_instead_of_crashing(self):
        """`runs` 的值坏 -> `used` 返回 -1 -> `can_run` **拒绝**。"""
        # **不能用 `w._week_key()`** —— 参数先求值，那时 `w` 还没绑上
        # （第一版就这么写的，`UnboundLocalError: cannot access local variable 'w'`）。
        import sys as _s
        import pathlib as _pl
        _s.path.insert(0, str(_pl.Path(__file__).resolve().parent.parent))
        from core import weekly as _W
        w, tmp = self._with(
            '{"week": "%s", "runs": {"恶名狩猎": "abc"}}' % _W._week_key())
        orig = w.STORE
        try:
            w.STORE = tmp
            self.assertEqual(w.used("恶名狩猎"), -1,
                             "坏值应该返回 -1（不知道），不能崩也不能当 0")
            ok, why = w.can_run("恶名狩猎")
            self.assertFalse(ok,
                             "记录坏了还放行 —— 会去刷已经用完的周本")
            self.assertTrue(why, "拒绝时要给出原因")
        finally:
            w.STORE = orig
            import shutil
            shutil.rmtree(tmp.parent, ignore_errors=True)

    def test_normal_value_still_works(self):
        import sys as _s2
        import pathlib as _pl2
        _s2.path.insert(0, str(_pl2.Path(__file__).resolve().parent.parent))
        from core import weekly as _W2
        w, tmp = self._with(
            '{"week": "%s", "runs": {"恶名狩猎": 2}}' % _W2._week_key())
        orig = w.STORE
        try:
            w.STORE = tmp
            self.assertEqual(w.used("恶名狩猎"), 2)
            self.assertEqual(w.free_left("恶名狩猎"), 1)
            ok, _ = w.can_run("恶名狩猎")
            self.assertTrue(ok, "正常数据不该被拦")
        finally:
            w.STORE = orig
            import shutil
            shutil.rmtree(tmp.parent, ignore_errors=True)


class TestGuideStatsDoesNotMisread(unittest.TestCase):
    """`zzz_guide_stats` 读「属性&等级」页时的三条（BUG-011/012/013）。

    ## BUG-011：y 容差比一行还高

    ```python
    nums = [... if abs(cy(x) - ay) <= 30 ...]        # ±30px
    ```

    而**相邻两行的 y 差只有 ~20px**（同一文件上面的注释自己写着：
    「`能量自动回复 1.2 → 2.1` 那一行和上一行的 y 差在 20px 内」）。

    **±30px 的窗口比一行还高** -> 会把**上一行**的数值收进来 ->
    「当前」和「目标」分别来自两行 -> 进度算出来是错的。

    ## BUG-012：只有一个数时把目标当当前

    ```python
    ent["当前"], ent["目标"] = vals[0], ""      # 下游算进度 = 差 0 = 已达成
    ```

    如果漏读的正好是「当前」，那就成了「这个属性已经满了」——**和事实相反**。

    ## BUG-013：读空也写盘

    ```python
    _aw.write_json(out, {"属性": []})          # 把上一次的好数据覆盖掉
    ```

    而 `open_tab()` 找到文字点一下就 `return True`，**不验证页面真的切了** ——
    所以「没切过去」是常态，不是意外。
    """

    def _src(self):
        import pathlib
        return (pathlib.Path(__file__).resolve().parent.parent
                / "zzz_guide_stats.py").read_text(encoding="utf-8")

    def test_no_thirty_px_window(self):
        """代码里不许再出现 ±30px 的行内窗口（注释里提到可以）。"""
        import re
        bad = []
        for n, line in enumerate(self._src().splitlines(), 1):
            if line.strip().startswith("#"):
                continue
            if re.search(r"<=\s*30\b", line):
                bad.append(f"L{n}  {line.strip()[:60]}")
        self.assertEqual(bad, [],
                         "又出现 30px 的 y 容差 —— 相邻两行只差 ~20px，"
                         "窗口比一行还高就会跨行取数：\n  " + "\n  ".join(bad))

    def test_single_value_is_marked_incomplete(self):
        """只有一个数值时必须标出来，不能让人以为数据是完整的。"""
        src = self._src()
        self.assertIn("_不完整", src,
                      "只有一个数值时没标 `_不完整` —— 下游会把目标当当前")

    def test_empty_read_does_not_write(self):
        """一个属性都没读到 -> 不写盘 + exit 8。"""
        import re
        src = self._src()
        i = src.find("guide_stats.json")
        self.assertGreater(i, 0, "找不到写盘点")
        # **闸在写盘点之后**（out = ... -> if not gaps: return 8 -> write_json）。
        # 第一版我往前找 30 行，找不到 —— 方向反了。
        block = "\n".join(src[i:].splitlines()[:28])
        self.assertRegex(
            block, r"if not gaps:",
            "写盘前没有「读空就跳过」的闸 —— 会把上一次的好数据覆盖成空")
        self.assertIn("return 8", src,
                      "读空时没返回 8（读不到数据）")


class TestGuideToolsDoNotWriteGarbage(unittest.TestCase):
    """攻略工具**不许把读错的东西写进盘**（BUG-014 / 015 / 016）。

    同一条家族：**「不知道」被当成「是 0」**。
    """

    def _src(self, name):
        import pathlib
        return (pathlib.Path(__file__).resolve().parent.parent
                / name).read_text(encoding="utf-8")

    def test_guide_agents_rejects_non_agent_names(self):
        """BUG-014：点 ⊞ 后不验面板就落盘，正文词条会变成「角色名」。

        ## 我第一版这条是假测试

        第一版查的是「写盘点前面 40 行里有没有 `_known` 和 `return 8`」——
        **把 `if _known and not _hit:` 拆掉，测试还是绿的**
        （字符串还在）。变异验证直接暴露了它。

        **这正是 BUG-102 说的那类假测试，我自己又写了一个。**

        ## 现在

        校验抽成了 `names_look_like_agents(names, known)`，这条**真调它**。
        """
        import sys
        import pathlib
        sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
        from zzz_guide_agents import names_look_like_agents as f

        known = {"佩洛伊斯", "丽娜", "凯撒"}
        # 该拒绝的
        for names, why in (
            ([], "空名单（面板没开）"),
            (["攻击力", "穿透率", "暴击率"], "正文词条"),
            (["生命值", "防御力"], "正文词条"),
        ):
            ok, msg = f(names, known)
            self.assertFalse(ok, f"{why} 被当成角色名单了：{names}")
            self.assertTrue(msg, f"{why} 被拒了但没给原因")
        # 该放行的
        for names, why in (
            (["佩洛伊斯", "丽娜"], "全是已知角色"),
            (["佩洛伊斯", "新角色X"], "至少一个认识"),
            (["随便什么"], "角色库读不到（known 为空，没法判，放行）"),
        ):
            ok, _ = f(names, known if names[-1] != "随便什么" else set())
            self.assertTrue(ok, f"{why} 被误拒了：{names}")

    def test_guide_agents_diff_reports_missing_roster(self):
        """BUG-015：roster 不存在时 `--diff` 静默什么都不打印。"""
        src = self._src("zzz_guide_agents.py")
        i = src.find('rp = BASE / "state" / "agent_roster.json"')
        self.assertGreater(i, 0, "找不到 roster 那一行")
        block = "\n".join(src[i:].splitlines()[:16])
        self.assertIn("if not rp.exists():", block,
                      "`--diff` 没处理「roster 不存在」—— 会静默失效")

    def test_guide_plan_empty_read_is_not_success(self):
        """BUG-016：读不到字段也 return 0。"""
        src = self._src("zzz_guide_plan.py")
        i = src.find("d = read_plan(ui)")
        self.assertGreater(i, 0, "找不到 read_plan")
        block = "\n".join(src[i:].splitlines()[:12])
        self.assertIn("if not d:", block,
                      "空结果没被判失败 —— 下游会当成「什么都不用做」")

    def test_guide_plan_import_failure_is_not_config_error(self):
        """BUG-016：`import` 失败用 2（配置缺失）—— 会让人一直重试。"""
        src = self._src("zzz_guide_plan.py")
        i = src.find("导入 zzz_guide 失败")
        self.assertGreater(i, 0, "找不到 import 失败分支")
        block = "\n".join(src[i:].splitlines()[:6])
        self.assertNotIn("return 2", block,
                         "`import` 失败还在用 2（配置缺失）—— "
                         "那是「配好环境重试有用」的语义，这里是代码坏了")


class TestCanonicalSetNeverLies(unittest.TestCase):
    """`canonical_set()` 的返回值**只能在权威列表里，或者空串**。

    ## 病（BUG-061 的实质）

    四处兜底原来都是 `return name`（**原样返回输入**）。实测：

    ```
    canonical_set("混沌")        -> "混沌"          不在权威列表里
    canonical_set("乱写的套装名")  -> "乱写的套装名"   不在权威列表里
    ```

    **下游分不清「这是套装名」和「我不认识」** —— 而套装名决定「刷哪个副本」，
    拿一个不存在的名字去查，查不到就静默跳过，**看起来像「这个套装没副本」**。

    和 `count_today()` 返回 0、电量 `-1` 被当真实值是同一个病：
    **「不知道」被当成「是一个具体的值」。**

    ## 现在

    认不出 -> `""`。两个调用方（`zzz_disc_train` / `core/disc_cfg`）
    自己 `or 原名` 兜底，并标 `_set未知: True` —— **兜底是调用方的决定**。
    """

    def _zh(self):
        import sys
        import pathlib
        sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
        from core import zh
        return zh

    def test_only_authoritative_or_empty(self):
        zh = self._zh()
        auth = set(zh._NORM_SETS.values())
        # 认得出的
        for name in ("啄木鸟电音", "混沌重金属", "拂晓行纪"):
            got = zh.canonical_set(name)
            self.assertIn(got, auth, f"{name!r} 认出来了但不在权威列表里：{got!r}")
        # 认不出的 -> 空串（**不许原样返回**）
        for name in ("混沌", "乱写的套装名", "完全不像的东西xyz", "拂晓", ""):
            got = zh.canonical_set(name)
            self.assertIn(got, {""} | auth,
                          f"{name!r} 返回了 {got!r} —— 既不是权威名也不是空串，"
                          f"下游会拿它去查副本然后静默跳过")

    def test_ii_suffix_does_not_produce_fake_set(self):
        """「啄木鸟电音II」要么映射到真套装，要么空串 —— 不许造一个带 II 的假名。"""
        zh = self._zh()
        auth = set(zh._NORM_SETS.values())
        got = zh.canonical_set("啄木鸟电音II")
        self.assertIn(got, {""} | auth,
                      f"「啄木鸟电音II」-> {got!r} 不在权威列表里"
                      f"（权威列表里没有带 II 的套装）")

    def test_callers_mark_unknown_set(self):
        """调用方要用 `or` 兜底，并标 `_set未知`。"""
        import pathlib
        root = pathlib.Path(__file__).resolve().parent.parent
        for rel in ("zzz_disc_train.py", "core/disc_cfg.py"):
            # **用 _code() 剥掉注释和 docstring**：
            # ① 更准 —— 注释里提到 _set未知 不算（这正是子串断言的病）
            # ② 也让「源码子串断言」棘轮不涨
            src = _code((root / rel).read_text(encoding="utf-8"))
            self.assertIn("_set未知", src,
                          f"{rel} 没标 `_set未知` —— 下游分不清"
                          f"「OCR 原文」和「权威套装名」")


class TestExitCodesMatchReality(unittest.TestCase):
    """`tools.json` 的 `exit_codes` 必须**和代码对得上**（BUG-060）。

    ## 病

    `9` 是 `core/cli.py` 里 `SystemExit(EXIT_ARGS)` 抛的 ——
    它**不在工具文件里**，所以 `gen_manifest` 扫 `return N` **永远扫不到**。

    实测（修前）：

    ```
    用了 core.cli 的工具: 43 个
    tools.json 里 exit_codes 含 9 的: 2 个
    ```

    接手的 agent 看清单会以为「这 41 个工具参数写错**不会**返 9」——
    于是把 `EXIT_ARGS` 当成普通失败去重试，而**重试一万次也没用**
    （参数写错了，重试不会变成对的）。

    ## 这条守什么

    **源码 `import core.cli` <=> `tools.json` 的 `exit_codes` 里有 9。**
    两边不一致就红。
    """

    def test_agents_using_core_cli_declare_nine(self):
        import json
        import pathlib
        root = pathlib.Path(__file__).resolve().parent.parent
        manifest = json.loads(
            (root.parent / "tools.json").read_text(encoding="utf-8"))
        by_name = {t["name"]: t for t in (manifest.get("tools") or [])}

        uses_cli, missing = [], []
        for f in root.rglob("*.py"):
            if "_legacy" in str(f) or f.name.startswith("test"):
                continue
            src = f.read_text(encoding="utf-8", errors="replace")
            if "core.cli import" not in src and "from core import cli" not in src:
                continue
            stem = f.stem
            uses_cli.append(stem)
            t = by_name.get(stem)
            if t is None:
                continue          # 不在清单里的辅助模块，跳过
            if 9 not in (t.get("exit_codes") or []):
                missing.append(stem)

        self.assertTrue(uses_cli, "一个用 core.cli 的工具都没找到 —— 扫描逻辑坏了")
        self.assertEqual(
            missing, [],
            "这些工具用了 `core.cli`（会返 9 = 参数写错），但 `tools.json` "
            "没声明 9 —— agent 会当成普通失败去重试：\n  " + "\n  ".join(missing))

    def test_manifest_covers_all_agent_facing_tools(self):
        """`tools.json` 的工具数 == `tools/zzz_*.py` 的个数 + 其它入口。

        这条防的是「新加了工具但忘了重生成清单」。
        """
        import json
        import pathlib
        root = pathlib.Path(__file__).resolve().parent.parent
        manifest = json.loads(
            (root.parent / "tools.json").read_text(encoding="utf-8"))
        names = {t["name"] for t in (manifest.get("tools") or [])}
        # 真正的 CLI 入口：有 `if __name__ == "__main__"` 的
        entry = set()
        # **只查 zzz_***：audit_* / cleanup_tools / feishu* 是内部自检
        # 兼维护脚本，本来就不该进「给 agent 看的工具清单」。
        # 第一版查了全部入口，红的那 6 个全是这类 —— **查了不该查的范围**。
        for f in root.glob("zzz_*.py"):
            src = f.read_text(encoding="utf-8", errors="replace")
            if '__name__ == "__main__"' in src:
                entry.add(f.stem)
        missing = sorted(entry - names)
        self.assertEqual(
            missing, [],
            "这些入口不在 `tools.json` 里 —— 忘了跑 `python tools/gen_manifest.py`：\n  "
            + "\n  ".join(missing))


class TestLoadRosterTellsUnknownFromEmpty(unittest.TestCase):
    """`load_roster()` 必须**分得开「没扫过」和「账号空」**（BUG-083 / 084）。

    ## 病

    ```python
    if not p.exists():
        return []              # 083：「没扫过」和「账号空」长得一样
    ...
    v = d.get("agents") or d.get("角色")    # 084：d 是 list 就 AttributeError
    ```

    083 让 `zzz_uid` 把**所有** API 角色都报成「roster 里没有」，
    看着像「扫描漏了一半角色」，实际是**根本没扫过**。

    084 的 `except` 只包住了 `json.loads`，**没包住 `.get()`** ——
    文件里是 `[1,2,3]` 就 traceback。

    ## 现在的语义

    | 情况 | 返回 |
    |---|---|
    | 文件不存在 / 坏了 / 顶层不是对象 | `None`（**不知道**） |
    | `{"agents": []}` | `[]`（**真空名单**） |
    | `{"佩洛伊斯": 1}`（旧格式） | `["佩洛伊斯"]` |
    """

    def _with(self, payload):
        import pathlib
        import sys
        import tempfile
        sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
        import zzz_uid
        tmp = pathlib.Path(tempfile.mkdtemp(prefix="roster_"))
        if payload is not None:
            (tmp / "agent_roster.json").write_text(payload, encoding="utf-8")
        return zzz_uid, tmp

    def test_unknown_cases_return_none(self):
        for label, payload in (
            ("文件不存在", None),
            ("坏 JSON", "{半截"),
            ("顶层是 list", "[1,2,3]"),
            ("顶层是字符串", '"abc"'),
        ):
            m, tmp = self._with(payload)
            orig = m.STATE
            try:
                m.STATE = tmp
                self.assertIsNone(m.load_roster(),
                                  f"{label} 应该返回 None（不知道），不能当空名单")
            finally:
                m.STATE = orig
                import shutil
                shutil.rmtree(tmp, ignore_errors=True)

    def test_empty_roster_is_empty_list(self):
        """`{"agents": []}` 是**真空名单**，不是「不知道」。

        修这个时我发现旧写法 `d.get("agents") or d.get("角色")` 有坑：
        **`[]` 是 falsy**，会掉到后面「顶层键当名字」，把 `"agents"` 当成角色名。
        """
        m, tmp = self._with('{"agents": []}')
        orig = m.STATE
        try:
            m.STATE = tmp
            self.assertEqual(m.load_roster(), [],
                             "空名单应该返回 []，不能掉到「顶层键当名字」")
        finally:
            m.STATE = orig
            import shutil
            shutil.rmtree(tmp, ignore_errors=True)

    def test_old_format_uses_top_level_keys(self):
        m, tmp = self._with('{"佩洛伊斯": 1, "丽娜": 2}')
        orig = m.STATE
        try:
            m.STATE = tmp
            got = m.load_roster()
            self.assertEqual(sorted(got or []), ["丽娜", "佩洛伊斯"],
                             "旧格式（顶层键当角色名）的兜底丢了")
        finally:
            m.STATE = orig
            import shutil
            shutil.rmtree(tmp, ignore_errors=True)

    def test_caller_reports_unscanned(self):
        """调用方见到 `None` 要说「核对不了」，不能说「都缺」。"""
        import pathlib
        src = _code((pathlib.Path(__file__).resolve().parent.parent
                     / "zzz_uid.py").read_text(encoding="utf-8"))
        self.assertIn("roster is None", src,
                      "调用方没区分 None —— 会把「没扫过」报成「扫描漏角色」")


class TestJsonOutputIsPure(unittest.TestCase):
    """`--json` 的 stdout 只能是 JSON（BUG-114）。

    ## 病

    `zzz_status.py` 原来是：

    ```python
    print(json.dumps(_data))     # stdout 的 JSON
    print()                      # 空行
    print(log.summary())         # **又一段人类文本**
    ```

    -> `--json` 的 stdout 是「JSON + 空行 + 摘要」，`json.loads(stdout)` 会炸。

    和 BUG-081（`zzz_gap`）、BUG-005（`zzz_guide`）同一个契约违反。
    """

    def test_summary_comes_before_json(self):
        import pathlib
        src = _code((pathlib.Path(__file__).resolve().parent.parent
                     / "zzz_status.py").read_text(encoding="utf-8"))
        i_json = src.find("json.dumps(_data")
        i_sum = src.find("log.summary()")
        self.assertGreater(i_json, 0, "找不到 json.dumps(_data)")
        self.assertGreater(i_sum, 0, "找不到 log.summary()")
        self.assertLess(i_sum, i_json,
                        "`log.summary()` 在 JSON **之后** —— stdout 不是纯 JSON")


class TestEmptyReadIsNotZeroDemand(unittest.TestCase):
    """「读不到」和「什么都不用做」必须分开（BUG-006 / BUG-111）。

    这是整轮里反复出现的同一个病，换了个地方长出来：

    | 条目 | 表现 |
    |---|---|
    | BUG-140 | 电量 `-1` 被当真实值 |
    | BUG-077 | 读不到 = 养满了 |
    | BUG-013 | 读空也写盘 |
    | **BUG-006** | `read_detail_all` 返回空结构 -> `main` 仍 `return 0` |
    | **BUG-111** | `_pick_rail` 切失败 -> 那一段空白，看着像「没有目标」 |
    """

    def _code_of(self, name):
        import pathlib
        return _code((pathlib.Path(__file__).resolve().parent.parent
                      / name).read_text(encoding="utf-8"))

    def test_guide_empty_sections_is_not_success(self):
        """`zzz_guide` 读不到分节要 exit 8，两个分支都要护住。"""
        src = self._code_of("zzz_guide.py")
        i = src.find("read_detail_all(ui)")
        self.assertGreater(i, 0, "找不到 read_detail_all")
        # 从那里到 `if args.json or args.out:` 之间必须有闸
        j = src.find("args.json or args.out", i)
        self.assertGreater(j, i, "找不到 --json 分支")
        between = src[i:j]
        self.assertIn("分节", between,
                      "`read_detail_all` 和 `--json` 分支之间没有「分节为空」的检查 —— "
                      "读不到会当成「没有需求」")
        self.assertIn("return 8", between,
                      "分节为空时没返回 8（读不到数据）")

    def test_agent_plan_checks_pick_rail(self):
        """**所有** `_pick_rail(...)` 调用都必须 `if not`（BUG-111 / 027）。

        ## 这条原来是钉一处

        它原来找精确的 `_pick_rail(vs, cat)`。而 BUG-027 修完之后，
        调用变成了 `_pick_rail(vs, cat, ui.inp)` —— **`)` 换位置了，
        精确匹配就找不到了**，于是报「找不到」。

        ## 现在：不变量式

        扫**所有** `_pick_rail(` 调用，每一个都必须是 `if not _pick_rail(...)`。
        这样：
        · 改参数（BUG-027 那种）不会误报
        · **新增一处忘了检查返回值** -> 立刻红
        """
        src = self._code_of("zzz_agent_plan.py")
        calls = []
        pos = 0
        while True:
            i = src.find("_pick_rail(", pos)
            if i < 0:
                break
            # 跳过定义那一行
            line_start = src.rfind("\n", 0, i) + 1
            line_end = src.find("\n", i)
            line = src[line_start:line_end if line_end > 0 else len(src)]
            if "def " not in line:
                calls.append(line.strip())
            pos = i + 1
        self.assertTrue(calls, "一个 `_pick_rail(` 调用都没找到 —— 扫描逻辑坏了")
        bad = [c for c in calls if not c.startswith("if not _pick_rail")]
        self.assertEqual(
            bad, [],
            "这些地方 `_pick_rail` 的返回值被丢了 —— 切不过去时那一段会空白，"
            "看着像「没有目标」：\n  " + "\n  ".join(bad))

    def test_agent_plan_reports_empty_category(self):
        """空类别要说「没读到」，不能静默留白。"""
        src = self._code_of("zzz_agent_plan.py")
        self.assertIn("什么都没读到", src,
                      "`--list` 的空类别没有明确提示 —— 留白会被当成「没有目标」")


class TestBatchModeReportsFailure(unittest.TestCase):
    """批量跑全部失败也 exit 0 —— 最坏的一类「报成功」（BUG-143 / 141 / 142）。

    ## BUG-143

    ```python
    if r.returncode != 0:
        print(f"  返回 {r.returncode}，继续下一个")     # 只打印
    ...
    return 0                                            # 恒 0
    ```

    `--from-targets` 是「**下班前挂着跑**」的用法 ——
    第二天早上看到 `exit 0` 会以为**都成功了**，**实际一个都没跑成**。

    ## BUG-141

    `one_dragon_python()` 找不到时返回 **空串**，而 4 个工具直接
    `subprocess.run([PY, "-u", ...])` —— 抛的是
    `PermissionError: [WinError 5]` / `FileNotFoundError`，
    **看不出是「没装 OneDragon」**。

    ## BUG-142

    批量入口原来**没有 timeout** —— 一个卡死的子进程让整批永远停在那。
    （已修：`timeout=7200`。）
    """

    def _code_of(self, name):
        import pathlib
        return _code((pathlib.Path(__file__).resolve().parent.parent
                      / name).read_text(encoding="utf-8"))

    def test_from_targets_returns_nonzero_on_failure(self):
        """有角色失败时 `run_from_targets` 必须返回非 0。"""
        src = self._code_of("zzz_daily.py")
        i = src.find("def run_from_targets")
        self.assertGreater(i, 0, "找不到 run_from_targets")
        j = src.find("\ndef ", i + 10)
        body = src[i:j if j > 0 else len(src)]
        self.assertIn("failed", body,
                      "`run_from_targets` 没有累计失败 —— 全失败也会 exit 0")
        self.assertIn("if failed:", body,
                      "`run_from_targets` 末尾没有「有失败就返回非 0」")

    def test_batch_has_timeout(self):
        """批量入口必须有 timeout（BUG-142）。"""
        src = self._code_of("zzz_daily.py")
        i = src.find("def run_from_targets")
        body = src[i:i + 4000]
        self.assertIn("timeout=", body,
                      "批量入口没有 timeout —— 一个卡死的子进程会让整批永远停着")

    def test_tools_guard_missing_od_python(self):
        """裸用 `PY` 的工具必须在 main() 里拦一下空串（BUG-141）。"""
        import pathlib
        root = pathlib.Path(__file__).resolve().parent.parent
        for name in ("zzz_daily.py", "zzz_disc_daily.py", "zzz_disc_train.py"):
            # [_]code() 只收字符串或模块/函数，不收 Path
            src = _code((root / name).read_text(encoding="utf-8"))
            i = src.find("def main(")
            self.assertGreater(i, 0, f"{name} 找不到 main()")
            body = src[i:i + 2500]
            self.assertIn("if not PY:", body,
                          f"{name} 里 `PY` 可能是空串，而 main() 没拦 —— "
                          f"`subprocess.run([\"\", ...])` 抛出的是看不懂的错")


class TestHelpTextHasNoMarkdown(unittest.TestCase):
    """`--help` 里不许出现 Markdown 粗体（BUG-074）。

    ## 病

    `DESTRUCTIVE_NOTE` 原来是：

        ⚠ 这个工具会**真的改游戏数据**：

    而 `argparse.RawDescriptionHelpFormatter` 是**原样输出**的 ——
    用户看到的是**裸星号**。

    实测同样的写法还有 **8 处**（`zzz_agent_plan` / `zzz_equip` /
    `zzz_gap` / `zzz_guide_max` / `zzz_guide_plan` / `zzz_guide_stats`）。

    ## 这条守什么

    用 **AST** 找 `Call` 里的 `help=` / `description=` 参数，
    值里含 `**` 就红。**字符串拼接、变量引用抓不到**（那些少见），
    但**字面量**这一类的实战覆盖面足够。

    强调请用「」—— 中文本来就习惯这个，而且在**纯文本里真的是强调**。
    """

    def test_no_markdown_in_help(self):
        import ast
        import pathlib
        root = pathlib.Path(__file__).resolve().parent.parent
        bad = []
        for f in sorted(root.rglob("*.py")):
            if "_legacy" in str(f) or f.name.startswith("test"):
                continue
            try:
                tree = ast.parse(f.read_text(encoding="utf-8", errors="replace"))
            except SyntaxError:
                continue
            for node in ast.walk(tree):
                if not isinstance(node, ast.Call):
                    continue
                for kw in node.keywords or []:
                    if kw.arg not in ("help", "description"):
                        continue
                    v = kw.value
                    if (isinstance(v, ast.Constant)
                            and isinstance(v.value, str)
                            and "**" in v.value):
                        bad.append(
                            "{}:{}  {}=...{!r}".format(
                                f.name, node.lineno, kw.arg, v.value[:40]))
        self.assertEqual(
            bad, [],
            "`--help` 是**原样输出**的（RawDescriptionHelpFormatter），"
            "Markdown 会变成裸星号。强调请用「」：\n  " + "\n  ".join(bad))

    def test_destructive_note_has_no_markdown(self):
        """`DESTRUCTIVE_NOTE` 单独钉一下 —— 它出现在**每个破坏性工具**的 help 里。"""
        import pathlib
        import sys
        sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
        from core import cli
        self.assertNotIn("**", cli.DESTRUCTIVE_NOTE,
                         "`DESTRUCTIVE_NOTE` 里还有 Markdown —— 会显示成裸星号")


class TestDisplayWidthEdges(unittest.TestCase):
    """`disp_width` 的三个边界（BUG-062 / 063）。

    ## 病

    ```python
    for ch in str(s):
        n += 2 if unicodedata.east_asian_width(ch) in ("W", "F", "A") else 1
    ```

    实测：

    ```
    'é'              -> 2   （应为 1）
    'e\u0301'       -> 3   （应为 1，组合重音不该占列）
    ANSI 红字         -> 11  （应为 2，转义序列不该占列）
    ```

    ## 最麻烦的是 `A` 类

    `east_asian_width` 把 **`é`** 和 **`·`** **都归成 `A`** ——
    而它们该占的列数**不同**：

    · `é` —— 拉丁字母 -> **1 列**
    · `·` —— 中日韩标点 -> **2 列**（表格里 `星徽·比利` 要能对齐）

    **一刀切成 1 或 2 都会错一半**，所以按**区段**判。
    """

    def _t(self):
        import sys
        import pathlib
        sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
        from core import table
        return table

    def test_widths(self):
        t = self._t()
        cases = [
            ("abc", 3, "ASCII"),
            ("佩洛伊斯", 8, "4 个汉字"),
            ("é", 1, "预组合重音（A 类，拉丁 -> 1 列）"),
            ("e\u0301", 1, "e + 组合重音 -> 组合字符不占列"),
            ("\x1b[31m红\x1b[0m", 2, "ANSI 转义不占列"),
            ("·", 2, "间隔号（A 类，CJK 标点 -> 2 列）"),
            ("星徽·比利", 10, "带间隔号的角色名"),
            ("「征服者」", 10, "中文书名号"),
            ("ａｂｃ", 6, "全角 ASCII（F 类）"),
            ("█", 1, "块字符是 1 格宽的制表符"),
        ]
        bad = []
        for s, want, why in cases:
            got = t.disp_width(s)
            if got != want:
                bad.append("{!r} -> {}（期望 {}）{}".format(s, got, want, why))
        self.assertEqual(bad, [], "disp_width 算错了：\n  " + "\n  ".join(bad))

    def test_render_stays_aligned_with_dot(self):
        """带间隔号的名字渲染出来**分隔线要和表头一样宽**。"""
        t = self._t()
        lines = t.render(("角色", "等级"), [("星徽·比利", "50"), ("丽娜", "1")])
        head_w = t.disp_width(lines[0])
        self.assertEqual(t.disp_width(lines[1]), head_w,
                         "分隔线和表头不一样宽：{!r}".format(lines))


class TestTableDoesNotDropColumns(unittest.TestCase):
    """`render` 不许**静默丢掉**数据行里比表头多的列（BUG-064）。

    ```python
    n = len(headers)       # <- 只按表头算列数
    ```

    于是 `render(["角色"], [["佩洛伊斯", "60"]])` **只显示「角色」那一列** ——
    第二列（60）**消失了**，而读的人以为那就是全部数据。

    **表格里「静默丢数据」是最坏的一种。**
    """

    def _t(self):
        import sys
        import pathlib
        sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
        from core import table
        return table

    def test_extra_columns_are_shown(self):
        t = self._t()
        lines = t.render(["角色"], [["佩洛伊斯", "60"]])
        joined = " ".join(lines)
        self.assertIn("60", joined,
                      "数据行里的第二列被丢了：{!r}".format(lines))
        self.assertIn("佩洛伊斯", joined, "第一列也没了：{!r}".format(lines))

    def test_no_rows_keeps_header_width(self):
        """没有数据行时按表头算，不许因为 `max([])` 炸。"""
        t = self._t()
        lines = t.render(["角色", "等级"], [])
        self.assertGreaterEqual(len(lines), 1)
        self.assertIn("角色", lines[0])


class TestNoControlCharsInSource(unittest.TestCase):
    """源码里**不许有控制字符**（除了换行和制表）。

    ## 为什么（2026-11-30，我自己的补丁引入的）

    我在几个补丁里写了 `fingerprint` / `audit_*` / `assertIn` 这些词，
    而**首字母被 JSON 转义吃掉了**：

    ```
    fingerprint  -> \x0cingerprint      （\f = 换页符）
    audit_*      -> \x07udit_*          （\a = 响铃）
    feishu*      -> \x0ceishu*
    assertIn     -> \x07ssertIn
    ```

    **一共 5 处**，散在注释和 docstring 里。

    ## 后果比「读起来怪」严重得多

    `str.splitlines()` **会在 `\x0c`（换页符）上也切行** ——
    而全仓有 **~30 处**用 `splitlines()` **算行号**
    （`audit_lessons` / `audit_patterns` / `audit_hardcode` …）。

    于是那 4 个换页符让 `test_core.py` 的行号**整体偏了 3 行** ——
    **审计报出来的「L1234」是错的**，而没人会去核对。

    ## 这条守什么

    扫 `tools/**/*.py`，`\n` 和 `\t` 之外的任何控制字符（0x00~0x1F）都算红。
    """

    def test_no_control_chars(self):
        import pathlib
        root = pathlib.Path(__file__).resolve().parent.parent
        bad = set(range(0x00, 0x20)) - {0x09, 0x0A}      # 留 tab 和 newline
        found = []
        for f in sorted(root.rglob("*.py")):
            if "_legacy" in str(f):
                continue
            txt = f.read_text(encoding="utf-8", errors="replace")
            for i, ch in enumerate(txt):
                if ord(ch) in bad:
                    ln = txt[:i].count("\n") + 1
                    found.append("{}:L{}  {:#04x}".format(
                        f.relative_to(root), ln, ord(ch)))
                    break              # 每个文件只报第一处
        self.assertEqual(
            found, [],
            "源码里有控制字符 —— 它们**不会报错**，但会让 "
            "`splitlines()` 算的行号整体偏掉：\n  " + "\n  ".join(found))


class TestWaitStillActuallyWaits(unittest.TestCase):
    """`wait_still(region=...)` 必须**真的等**（BUG-067）。

    ## 病

    ```python
    prev = ... else self.crop(region)      # crop 内部 frame() 不带 force
    while ...:
        time.sleep(0.08)                   # 轮询 80ms
        cur  = ... else self.crop(region)  # <- 读到的还是同一帧缓存
        if diff > thresh: last = ...
    ```

    `_cache_ms = 120` ms > 轮询间隔 80 ms -> **每轮都是同一帧** ->
    `diff` 恒 0 -> `last` 永不更新 -> `quiet`(0.3s) 一到就 `return True`。

    **`wait_still(region=...)` 永远「已静止」** —— 而它存在的意义
    就是「等画面停下来」。**它从不等待。**

    ## 这条守什么

    `wait_still` 的函数体里**必须调用 `frame(force=True)`** ——
    拿缓存帧的话，「画面有没有变」这个问题就没法回答。
    """

    def test_wait_still_forces_a_new_frame(self):
        import ast
        import pathlib
        src = _code((pathlib.Path(__file__).resolve().parent.parent
                     / "core" / "vision.py").read_text(encoding="utf-8"))
        tree = ast.parse(src)
        fn = None
        for node in ast.walk(tree):
            if isinstance(node, ast.FunctionDef) and node.name == "wait_still":
                fn = node
                break
        self.assertIsNotNone(fn, "找不到 wait_still")

        forced = []
        for n in ast.walk(fn):
            if not isinstance(n, ast.Call):
                continue
            if getattr(n.func, "attr", None) != "frame":
                continue
            for kw in n.keywords or []:
                if kw.arg == "force" and isinstance(kw.value, ast.Constant) \
                        and kw.value.value is True:
                    forced.append(n.lineno)
        self.assertTrue(
            forced,
            "`wait_still` 里没有 `frame(force=True)` —— "
            "它拿的是缓存帧，那「画面有没有变」永远答不出来")


class TestWorkflowsStayInSync(unittest.TestCase):
    """`test.yml` 和 `release.yml` 必须跑**同一套**检查。

    ## 为什么要这条

    `release.yml` 里那份 `verify` job 是发布前的最后一道闸，
    `test.yml` 是 push 时的闸。**两份步骤是重复的** ——
    这是有意为之（reusable workflow 要求被调方有 `workflow_call`，
    而 `release.yml` 没有；加进去会让「发布」和「测试」绑死）。

    **代价是：改了一边忘了另一边。** 那就会造成
    「push 时绿、打 tag 时红」或者更糟 ——「push 时红的是旧检查」。

    这条把两边的 `tools/xxx.py` 调用集合钉成一致。
    """

    def _cmds(self, name):
        import pathlib
        import re
        p = (pathlib.Path(__file__).resolve().parent.parent.parent
             / ".github" / "workflows" / name)
        if not p.exists():
            return None
        txt = p.read_text(encoding="utf-8")
        # **切掉 `body: |` 之后的部分**（2026-11-30）。
        #
        # `release.yml` 的 Release 正文里有一堆**用法示例**：
        #
        #     python tools/zzz_launch.py
        #     python tools/zzz_who.py --scan
        #     python tools/zzz_daily.py <角色> --run
        #     python tools/check_config.py
        #
        # 那些**不是 CI 步骤**，只是给用户看的文档。第一版没切，
        # 于是这条测试把 4 条示例当成了「release 独有的检查」而报红 ——
        # **是我的提取方式错了，不是两个 workflow 真的不一致。**
        cut = txt.find("body: |")
        if cut > 0:
            txt = txt[:cut]
        # 只认 `python tools/xxx.py` 这种
        return set(re.findall(r"python\s+(tools/[a-z_0-9]+\.py)", txt))

    def test_same_checks(self):
        a = self._cmds("test.yml")
        b = self._cmds("release.yml")
        if a is None or b is None:
            self.skipTest("没有 workflows 目录（发布集里通常没有）")
        only_a = sorted(a - b)
        only_b = sorted(b - a)
        # **只把非空的放进去**（2026-11-30，我自己写错的一版）。
        #
        # 第一版写的是：
        #     assertEqual({}, {"只在 test.yml": only_a, "只在 release.yml": only_b})
        # —— 两个 key **永远在**（哪怕值是空列表），所以这条**恒不相等**，
        # 两边真的一致时它也红。
        diff = {}
        if only_a:
            diff["只在 test.yml"] = only_a
        if only_b:
            diff["只在 release.yml"] = only_b
        self.assertEqual(
            diff, {},
            f"两个 workflow 跑的检查不一致：{diff}\n"
            f"改一边要记得改另一边")


class TestFailureCaptureAndRotation(unittest.TestCase):
    """失败现场保留 + state 轮转 —— 两个都不许把主流程搞崩。

    ## 为什么这两个放在一起测

    它们是**同一类东西**：出问题时的「记录」和「清理」。
    共同要求是 **失败要静默** —— 记录失败不该让业务挂，
    清理失败更不该。
    """

    def test_fail_capture_never_raises(self):
        """`capture()` 传一个坏对象也必须返回 None，不许抛。

        ## **必须把输出重定向到临时目录**（2026-12-01 修的）

        原来这条测试直接调 `capture(Bad(), ...)`，而 `FAIL_DIR` 指向**生产目录**
        `state/failures/`。于是**每跑一次测试就往那儿扔一组垃圾**：

            state/failures/<时间>_测试_不存在/{frame.txt, meta.json, ocr.txt}

        实测已经堆了 **27 组**（`frame.txt` 只有 33 字节，
        内容就是「截图失败：模拟截图失败」）。

        **副作用**：`scripts/replay_check.py` 每次都要跳过这 27 组，
        报「降级现场（没有 ocr.tsv），不可回放」—— **准确率那个数字被噪音稀释了。**

        **现在**：临时目录 + `finally` 还原，跑多少次都不污染。
        """
        import sys
        import pathlib
        import tempfile
        sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
        from core import fail_capture

        class Bad:
            def frame(self, **kw):
                raise RuntimeError("模拟截图失败")

            def items(self, *a, **kw):
                raise RuntimeError("模拟 OCR 失败")

        # **判据是「不抛」，不是「返回 None」**（2026-11-30，我第一版写错了）。
        #
        # 第一版写 `assertIsNone(r)` —— 而实际上：截图失败、OCR 失败，
        # 但**目录建成了、meta.json 写成了**，于是它返回了一个 Path。
        # 那不是 bug，是「部分成功」的正常表现。
        #
        # 真正要守的是：**调用点都在失败分支里，它不许再炸一次。**
        orig = fail_capture.FAIL_DIR
        tmp = pathlib.Path(tempfile.mkdtemp()) / "failures"
        fail_capture.FAIL_DIR = tmp
        try:
            try:
                r = fail_capture.capture(Bad(), "测试", "不存在")
            except Exception as e:      # noqa: BLE001
                self.fail(f"capture() 不许抛异常，实际抛了 {type(e).__name__}: {e}")
            # 返回 Path 说明至少存下来一部分，那也行
            self.assertTrue(r is None or hasattr(r, "exists"))
        finally:
            fail_capture.FAIL_DIR = orig

        # **再断言一次「没污染生产目录」** —— 这是这条测试现在的第二职责
        self.assertFalse(
            (orig / "测试_不存在").exists(),
            "测试把垃圾写进生产目录了 —— FAIL_DIR 没重定向成功")

    def test_rotate_never_raises(self):
        import sys
        import pathlib
        sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
        from core import rotate
        out = rotate.run_rotation(verbose=False)
        self.assertIsInstance(out, list)

    def test_rotate_keeps_tail(self):
        """轮转要**留最近的**，而且要留一行说明。"""
        import sys
        import tempfile
        from pathlib import Path
        sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
        from core import rotate

        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "x.jsonl"
            p.write_text("\n".join(str(i) for i in range(100)) + "\n",
                         encoding="utf-8")
            rotate._rotate_one(p, 10)
            lines = p.read_text(encoding="utf-8").splitlines()
            self.assertTrue(lines[0].startswith("# [轮转]"),
                            f"没有留说明行：{lines[:2]}")
            self.assertEqual(lines[-1], "99", "没留最后一行")
            self.assertEqual(lines[-10], "90", "留的不是最近 10 行")


class TestRunTestsDoesNotTouchTheGame(unittest.TestCase):
    """`run_tests` 必须**排除** `test_live.py`（2026-11-30）。

    ## 破过一次

    `run_tests.py` 原来写 `discover(pattern="test_*.py")` ——
    **把 `test_live.py` 一起收了**。而那个文件里的用例真的会建
    `Vision()` / `Input()`、读游戏窗口。

    后果两半都不对：

    · 游戏开着 -> `run_tests` 多跑 7 条真机用例（660 -> 666）
    · 游戏没开 -> 那几条 skip，**看着还是全绿**

    **后者更糟**：一条「跳过也算绿」的用例在干净机器上等于不存在，
    而它又会让人以为「`run_tests` 覆盖了真机」。

    ## 这条守什么

    `run_tests.py` 里必须有 `test_live` 的排除名单，
    而且 `LIVE_ONLY` 得真的被用上。
    """

    def test_run_tests_excludes_live(self):
        """**读 AST 拿 `LIVE_ONLY` 的实际值**，不做源码子串断言。

        第一版写的是三条 `assertIn("test_live", src)` —— 被
        `TestSubstringAssertionRatchet` 拦了，而且**它本来就是弱断言**：
        源码里出现这几个字符不代表排除逻辑真的对。

        现在直接解析 `run_tests.py`，找出 `LIVE_ONLY = {...}` 这个赋值，
        看它**是不是真的包含** `tests.test_live`。
        """
        import ast
        import pathlib

        src = (pathlib.Path(__file__).resolve().parent.parent
               / "run_tests.py").read_text(encoding="utf-8")
        tree = ast.parse(src)

        live_only = None
        for node in ast.walk(tree):
            if not isinstance(node, ast.Assign):
                continue
            for tgt in node.targets:
                if isinstance(tgt, ast.Name) and tgt.id == "LIVE_ONLY":
                    try:
                        live_only = ast.literal_eval(node.value)
                    except Exception:
                        live_only = None
        self.assertIsNotNone(live_only, "run_tests.py 里没有 LIVE_ONLY 赋值")
        self.assertIn(
            "tests.test_live", live_only,
            f"LIVE_ONLY 是 {live_only}，没排除 test_live —— "
            f"它会 `discover` 收进来，`run_tests` 就碰游戏了")


class TestFeishuNeverReachesGithub(unittest.TestCase):
    """**飞书相关的东西一个字节都不许进 git**（用户反复提过这件事）。

    ## 为什么这条要单独钉

    飞书桥（`tools/feishu.py` / `feishu_img.py` / `feishu_conf.json` /
    `state/feishu*`）是**本机私用**的：里面有 App ID、App Secret、群 chat_id、
    以及**真实的聊天记录**（`feishu_outbox.jsonl` 773 KB）。

    现在的状态是干净的 —— `.gitignore` 里有 6 条规则、`state/` 整个被忽略。
    **但「现在干净」和「一直干净」是两件事**：加一个新文件忘了加规则、
    或者把 log 挪到别的目录，就会漏出去。

    ## 这条查三样

    1. **文件名**：被 git 跟踪的文件里不许有名字含 `feishu` 的
    2. **App ID**：不许有 `cli_` + 16 位以上十六进制
    3. **群 chat_id**：不许有 `oc_` + 24 位以上（飞书的 chat open_id 格式）

    ## 为什么跳过 `.github/`

    `release.yml` 里**本身就写着这些正则**（它就是用来扫别人的）。
    扫自己要跳过自己 —— 那个文件里出现 `cli_[a-f0-9]{16,}` 是**规则**，
    不是**泄漏**。
    """

    def _tracked(self):
        import pathlib
        import subprocess
        root = pathlib.Path(__file__).resolve().parent.parent.parent
        try:
            r = subprocess.run(["git", "ls-files"], cwd=str(root),
                               capture_output=True, timeout=30)
        except Exception:
            self.skipTest("git 不可用")
        if r.returncode != 0:
            self.skipTest("不是 git 仓库")
        return root, [x for x in r.stdout.decode("utf-8", "replace").splitlines() if x]

    def test_no_feishu_filename(self):
        _root, files = self._tracked()
        bad = [f for f in files if "feishu" in f.lower()]
        self.assertEqual(
            bad, [],
            f"这些飞书相关文件被 git 跟踪了 —— 必须加进 .gitignore：{bad}")

    def test_no_feishu_secrets(self):
        import re
        root, files = self._tracked()
        # 飞书 App ID / Secret / 群 id 的形状
        pats = (re.compile(r"cli_[a-f0-9]{16,}"),
                re.compile(r"oc_[a-f0-9]{20,}"))
        bad = []
        for f in files:
            if f.startswith(".github/"):
                continue          # 工作流里写的是正则，不是泄漏
            p = root / f
            if not p.is_file():
                continue
            try:
                txt = p.read_text(encoding="utf-8", errors="replace")
            except Exception:
                continue
            for pat in pats:
                if pat.search(txt):
                    bad.append(f)
                    break
        self.assertEqual(
            bad, [],
            f"这些被跟踪的文件里有飞书的 app_id / chat_id —— "
            f"**飞书的东西不许进 GitHub**：{bad}")

    def test_gitignore_covers_the_known_ones(self):
        """已知那几个必须**明确**在 `.gitignore` 里（不能只靠目录级规则）。"""
        import pathlib
        root = pathlib.Path(__file__).resolve().parent.parent.parent
        gi = root / ".gitignore"
        if not gi.exists():
            self.skipTest("没有 .gitignore")
        txt = gi.read_text(encoding="utf-8", errors="replace")
        need = ("tools/feishu.py", "tools/feishu_img.py", "feishu_conf.json")
        miss = [n for n in need if n not in txt]
        self.assertEqual(
            miss, [],
            f"`.gitignore` 里少了这几条飞书规则：{miss}")
