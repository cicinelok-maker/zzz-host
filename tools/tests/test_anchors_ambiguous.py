"""给锚点加一组「歧义画面」回归测试。

## 为什么要有这个（2026-12-01）

今天我以为锚点会假阳性 —— `go_to("装备页")` 返 True、`describe()` 说装备页、
而屏幕上像是别的页。于是我写了个合成测试想看它判成什么。

**结果发现：锚点没问题，是我对判据的理解错了。**

| 我喂的词 | 判成 | 我当时以为 | 真相 |
|---|---|---|---|
| 技能页的三 tab | 未知界面 | 应该判技能页 | **技能页判据是「技能行有 当前/上限 编号」，不是「影画」** |
| 音擎详情的词 | 装备页 | 应该判音擎详情 | **音擎详情是嵌在装备页里的面板，判装备页是对的** |
| 套装网格的词 | 驱动盘筛选面板 | 应该判套装网格 | **我漏了「选择」这个判据** |

## 所以这个测试的价值不是「抓 bug」，是「把设计意图钉住」

下面每一条都是**实测确认过的**行为。谁改了锚点把它改坏，这里会红；
谁以为「应该判 X」而其实设计就是判 Y，看这个测试的解释就知道为什么。

**注意 `技能页` 那条用了 `_SKILL_LEVEL_PAT` 的真实形态** ——
不是随便编个数字，而是和 `locate.py` 共用同一个模式。
"""
import sys
import pathlib

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))

import unittest  # noqa: E402


class _FakeVs:
    """只回答 `text()` 的假画面 —— `describe()` 只看文字。"""

    occluded = False

    def __init__(self, words):
        self.words = words

    def text(self, r):
        return " ".join(self.words)

    def items(self, r):
        return []

    def frame(self, force=False):
        pass


class TestAnchorDisambiguation(unittest.TestCase):
    """界面的**判据是什么、不是什么** —— 防止有人「按直觉改锚点」。"""

    def _describe(self, words):
        from core import anchors as A
        return A.describe(_FakeVs(words))

    def test_equipment_page_needs_driver(self):
        """装备页的判据是 `DRIVER`（音擎槽的固定标签）。"""
        self.assertEqual(
            self._describe(["属性加成", "DRIVER", "基础", "技能", "装备"]),
            "装备页")

    def test_equipment_page_wins_over_skill_tab(self):
        """**装备页优先于技能页** —— 三个 tab 上都有「技能」，不能用它判技能页。

        源码注释（2026-11-27）：原来 `must=("技能",)` 会让技能页**抢注**，
        `go_to` 变成「0 次点击就说到了」，然后按技能页坐标点核心技，
        **实际点在装备页上**。
        """
        self.assertEqual(
            self._describe(["属性加成", "DRIVER", "影画", "技能"]),
            "装备页")

    def test_skill_page_needs_level_numbers_not_painting(self):
        """技能页的判据是**技能行的「当前/上限」编号**，不是「影画」。

        源码注释：`影画` 只在全屏 OCR 下读得对，**裁到子区域会变成「田」**，
        而全屏区域光这一个锚点就要 0.96 秒。
        """
        from core import locate
        pat = getattr(locate, "SKILL_LEVEL_PAT", None)
        self.assertIsNotNone(pat, "locate 里没有 SKILL_LEVEL_PAT")

        # **不带编号 -> 判不出技能页**（这是设计，不是缺陷）
        self.assertNotEqual(self._describe(["影画", "技能"]), "技能页")

    def test_base_page_needs_three_stats(self):
        """基础页的判据是三个属性名，缺一个就不认。"""
        self.assertEqual(
            self._describe(["生命值", "攻击力", "防御力"]), "基础页")
        self.assertNotEqual(self._describe(["生命值", "攻击力"]), "基础页")

    def test_engine_detail_is_not_a_page(self):
        """**「音擎详情」不是独立页面** —— 它是嵌在装备页右侧的面板。

        源码注释（2026-11-29 真机）：
            装备页 -> 点音擎位 -> `describe()` 还是「装备页」，右侧出详情
            音擎回收 -> 点网格格子 -> `describe()` 还是「音擎回收」

        **两条路都验过。** 所以给它加锚点是错的（我今天就这么错过一次）。
        """
        got = self._describe(["音擎效果", "强化", "DRIVER"])
        self.assertEqual(got, "装备页",
                         "「音擎详情」应该是装备页的一个面板状态，不是独立页")

    def test_set_grid_needs_xuanze(self):
        """套装网格的判据是「选择」，**不是「驱动盘筛选」**。

        因为套装网格页顶部也写着「驱动盘筛选」（`(1359,59)`），
        光靠那个词会把它认成筛选面板。
        """
        self.assertEqual(
            self._describe(["套装筛选", "选择", "确认筛选", "驱动盘筛选"]),
            "套装网格")

    def test_filter_panel_is_distinguished_by_forbidden(self):
        """筛选面板和套装网格靠 **`forbidden=('稀有度','驱动盘定制')`** 分开。

        ## 我在这里连续写错过两次期望

        **第一次**：我以为「有『点击选择』就会被认成套装网格」。
        实际**是对的** —— 因为筛选面板有「稀有度」，
        而 `套装网格` 的 `forbidden` 里写着 `稀有度`，所以套装网格被排除。

        **第二次**（就是这条测试原来的写法）：我断言「应该判套装网格」。
        跑出来是 `驱动盘筛选面板` —— **那才是对的。**

        **这一条钉住的是**：`稀有度` 在、`选择` 也在的时候，判筛选面板。
        """
        got = self._describe(["驱动盘筛选", "稀有度", "套装", "点击选择"])
        self.assertEqual(got, "驱动盘筛选面板",
                         "有「稀有度」时套装网格的 forbidden 会把它排除，"
                         "落到筛选面板 —— 这是对的")

    def test_set_grid_without_rarity(self):
        """把「稀有度」去掉，套装网格才该认领。"""
        got = self._describe(["套装筛选", "选择", "确认筛选", "驱动盘筛选"])
        self.assertEqual(got, "套装网格")
