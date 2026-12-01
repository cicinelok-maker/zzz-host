"""把「真机现场」变成可回放的帧 —— 改观测层不用开游戏。

## 为什么要有这个（2026-12-01）

这个仓最贵的成本不是代码，是**验证**：

    改一个锚点 -> 打开游戏 -> 走到那一页 -> 截图 -> 看对不对

一次 10~20 分钟，而且必须有人盯着。于是观测层的改动全都堆到「下次有人开游戏时」，
`state/failures/` 里躺着 **46 组现场**、`od_test/` 里躺着 **83 张截图**，**一条没被用过**。

`fail_capture.capture()` 每次失败都会存三件东西：

    state/failures/<时间>_<标签>_<对象>/
        frame.png     当时的截图
        ocr.tsv       当时**全部** OCR 框（x / y / 文本）
        meta.json     当时的状态，其中 `锚点判定` = `anchors.describe(vs)` 的结果

**`ocr.tsv` 已经足够让 `anchors.describe()` 重新跑一遍。** 那些框是整屏的，
而锚点判据全部是「某个矩形里有没有这几个词」—— 只需要「按区域筛框」这一件事。

所以这个模块只做一件事：**把 `ocr.tsv` 包成 `Vision` 的样子**，
让 `anchors` / 任何只读文字的判断逻辑在**没有游戏、没有 OCR 引擎**的环境里跑。

## 用法

    from core.replay import ReplayVision, iter_captures
    from core import anchors

    for cap in iter_captures():
        rv = ReplayVision.from_dir(cap)
        print(cap.name, anchors.describe(rv), cap.expected())

`scripts/replay_check.py` 就是这么用的，它把结果对拍成一张准确率表。

## 边界（别指望它做它做不到的事）

| 要判的东西 | 回放能不能 | 为什么 |
|---|---|---|
| 文字锚点（`Anchor.match`） | ✅ 能 | 纯靠 `text(region)` |
| 指纹判定（`fingerprint.detect`） | ❌ 不能 | 要像素和颜色，`ocr.tsv` 里没有 |
| 点击落点 / 滚动 / 等待 | ❌ 不能 | 要真输入 |
| 模板匹配 | ❌ 不能 | 要图像 |

指纹那条**不会静默降级成「猜对了」**：`describe()` 里 `detect_by_fingerprint`
自己包了 `try/except`，回放对象没有像素时它会抛、被吞掉、返回 `None` ——
也就是「文字没认出就是没认出」，**不会伪装成指纹认出**。

## 它现在能证明什么、不能证明什么

能证明：**锚点顺序和判据在真实画面上成立或不成立**（同一批 OCR 框，改锚点前后对拍）。

不能证明：**OCR 本身读得对不对**。`ocr.tsv` 是当时那一次读数，如果要验证
「换个 OCR 参数能不能读到」，那得回放 `frame.png`，不在这个模块范围内。
"""
from __future__ import annotations

import json
import pathlib
from typing import Iterable

BASE = pathlib.Path(__file__).resolve().parent.parent.parent
FAIL_DIR = BASE / "state" / "failures"

#: 屏幕尺寸。`ocr.tsv` 的坐标是按这个标定的（`fail_capture` 固定全屏 dump）。
SCREEN = (1920, 1080)


def _region_hits(x: int, y: int, region) -> bool:
    """文本框中心是否落在 `region` 里（和真 `Vision.items` 的口径一致）。

    真 `Vision.items()` 是把区域裁出来再 OCR —— 只有**中心落在区域内**
    的文字才会出现在结果里。所以这里按中心判，不按外接框。
    """
    x0, y0, x1, y1 = region
    return x0 <= x < x1 and y0 <= y < y1


class ReplayVision:
    """只读文字的假 `Vision`。接口对得上真 `Vision` 的子集。

    故意**不**实现 `frame()` / `crop()`：谁要是拿回放对象去要像素，
    应该**当场炸**，而不是拿到 `None` 然后在别的地方表现成「界面认不出」。
    """

    #: 类级序号，保证每个实例的 `_uid` 不同（`describe` 的缓存键要用）。
    _seq = 0

    def __init__(self, boxes: Iterable[tuple[int, int, str]], *,
                 source: pathlib.Path | None = None,
                 occluded: bool = False):
        #: `[(x, y, text), ...]` —— 整屏 OCR 框，坐标是屏幕坐标
        self.boxes: list[tuple[int, int, str]] = list(boxes)
        #: 这帧来自哪（报错和表格里要显示）
        self.source = source
        #: 和真 `Vision` 同名：遮挡时 `describe()` 会直接返回「被遮挡」
        self.occluded = occluded

        ReplayVision._seq += 1
        self._uid = ReplayVision._seq
        self._frame_id = 0

    # ---------------- 构造 ----------------
    @classmethod
    def from_dir(cls, d: pathlib.Path, *, occluded: bool = False) -> "ReplayVision":
        """从一组失败现场目录读 `ocr.tsv`。

        `frame.txt` / `ocr.txt` 是 `fail_capture` 的**降级产物**
        （截不到图 / dump 不出 OCR 时写的一行错误说明）。
        遇到这种目录抛 `FileNotFoundError` —— 调用方要跳过它们，
        不能当成「一帧空画面」去判，否则「认不出」会被误记成锚点的问题。
        """
        d = pathlib.Path(d)
        tsv = d / "ocr.tsv"
        if not tsv.exists():
            err = d / "ocr.txt"
            why = err.read_text(encoding="utf-8", errors="replace").strip() if err.exists() else "没有 ocr.tsv"
            raise FileNotFoundError(f"{d.name}: 没有可回放的 OCR dump（{why}）")
        return cls(_parse_tsv(tsv), source=d, occluded=occluded)

    # ---------------- 和真 Vision 对齐的接口 ----------------
    def _frame_key(self) -> int:
        return self._frame_id

    def items(self, region, *, scale: float = 1.0, **_kw) -> list[dict]:
        """区域内 OCR。**和真 Vision 返回同一个形状**：`text/cx/cy`。"""
        # `ocr.tsv` 是 scale=1 那次 dump 的坐标 —— 真 Vision 在 scale>1 时
        # 会把 center 除回去，所以这里的坐标本来就等价于「已除回」。
        out = []
        for x, y, text in self.boxes:
            if _region_hits(x, y, region):
                out.append({"text": text, "cx": x, "cy": y})
        return out

    def text(self, region, **kw) -> str:
        # 分隔符必须和真 `Vision.text()` 一致（`" | "`）：
        # 锚点判的是子串，分隔符不同就可能造出/切断跨词的匹配。
        return " | ".join(i["text"] for i in self.items(region, **kw))

    def find(self, keyword: str, region, exact: bool = False, **kw) -> dict | None:
        for it in self.items(region, **kw):
            if (it["text"] == keyword) if exact else (keyword in it["text"]):
                return it
        return None

    def find_all(self, keyword: str, region) -> list[dict]:
        return [i for i in self.items(region) if keyword in i["text"]]

    def has(self, region, *keywords: str) -> bool:
        t = self.text(region)
        return all(k in t for k in keywords)

    # ---------------- 明确不支持 ----------------
    def frame(self, force: bool = False):
        raise NotImplementedError(
            "回放对象只有 OCR 框，没有像素 —— 要图像的东西（模板/指纹/颜色）"
            "必须用 frame.png 另做一条路"
        )

    def crop(self, region):
        raise NotImplementedError("回放对象没有像素，见 frame() 的说明")


def _parse_tsv(p: pathlib.Path) -> list[tuple[int, int, str]]:
    """读 `fail_capture` 写的 `ocr.tsv`。

    格式（`\\t` 分隔，第一行是表头）：

        x       y       text
        1359    59      驱动盘筛选

    文本里可能含**空格**，但不会有 `\\t`（`fail_capture` 落盘前替换掉了），
    所以 `split("\\t", 2)` 是安全的。
    """
    boxes: list[tuple[int, int, str]] = []
    for i, line in enumerate(p.read_text(encoding="utf-8", errors="replace").splitlines()):
        if i == 0 and line.strip().lower().startswith("x"):
            continue
        parts = line.split("\t", 2)
        if len(parts) != 3:
            continue
        xs, ys, text = parts[0].strip(), parts[1].strip(), parts[2].strip()
        if not text:
            continue
        try:
            boxes.append((int(xs), int(ys), text))
        except ValueError:
            continue
    return boxes


class Capture:
    """一组失败现场。`expected()` 是当时 `describe()` 的结论 —— 这就是基准答案。"""

    def __init__(self, d: pathlib.Path):
        self.dir = pathlib.Path(d)
        self.meta = _read_json(self.dir / "meta.json")

    @property
    def name(self) -> str:
        return self.dir.name

    @property
    def tag(self) -> str:
        """`<时间>_<标签>_<对象>` 里的中间那段。"""
        parts = self.name.split("_", 2)
        return parts[2].rsplit("_", 1)[0] if len(parts) == 3 else self.name

    def expected(self) -> str | None:
        """存证时 `describe()` 算出来的界面名。没有就是「当时没取到基准」。"""
        v = self.meta.get("锚点判定")
        return str(v) if v else None

    def has_ocr(self) -> bool:
        return (self.dir / "ocr.tsv").exists()

    def has_frame(self) -> bool:
        return (self.dir / "frame.png").exists()

    def __repr__(self) -> str:
        return f"<Capture {self.name}>"


def _read_json(p: pathlib.Path) -> dict:
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return {}


def iter_captures(root: pathlib.Path | None = None) -> list[Capture]:
    """列出所有现场（按目录名=时间排序，早的在前）。"""
    root = pathlib.Path(root) if root else FAIL_DIR
    if not root.exists():
        return []
    return [Capture(p) for p in sorted(root.iterdir()) if p.is_dir()]
