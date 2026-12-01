
# ---------------------------------------------------------------- 控制台编码
# **中文 Windows 默认控制台是 cp936（GBK），编不了 `✔ ✘ ⚠ ✗` 这些符号。**
#
# 全项目用了 4 个这样的字符，而它们恰好是「对不对/成没成」的主要标记 ——
# 在没设 `PYTHONIOENCODING=utf-8` 的机器上，**任何工具一打印就
# UnicodeEncodeError 崩掉，exit 1**，而且往往崩在写文件之后
# （BUG-111 / BUG-170）。
#
# 这里在 import core 的第一时间把 stdout/stderr 改成 utf-8 + errors="replace"：
# · 正常情况下和以前完全一样（终端能显示就显示）
# · 编不了的字符变成 '?' 而不是抛异常
# · 用户不需要任何环境变量
#
# `errors="replace"` 是关键 —— 即使某些老终端只认 GBK，
# 顶多显示成问号，**不会让整个工具崩掉**。
def _fix_console_encoding() -> None:
    import sys as _sys
    for name in ("stdout", "stderr"):
        stream = getattr(_sys, name, None)
        reconf = getattr(stream, "reconfigure", None)
        if reconf is None:
            continue
        try:
            enc = (getattr(stream, "encoding", "") or "").lower()
            if enc.startswith("utf"):
                continue                    # 已经是 utf-8，不动
            reconf(encoding="utf-8", errors="replace")
        except Exception:
            # 改不了就退一步：至少别因为编码崩
            try:
                reconf(errors="replace")
            except Exception:
                pass


_fix_console_encoding()
"""绝区零托管系统的底层操作层。

## 模块

    vision.py     Vision：区域 OCR、模板匹配、颜色判定、缓存、并行、多帧投票
    input.py      Input ：鼠标/键盘/虚拟手柄，自动处理输入模式，带节流抖动
    ui.py         Ui    ：语义化动作（click_text / scroll_to / back_until …）
    vocab.py      词表纠错 + 值域校验（属性名/套装名/角色名是封闭集合）
    anchors.py    界面锚点：必须有这些文字才算处于某界面
    journal.py    结构化日志 + 截图留证
    progress.py   断点续跑
    recovery.py   看门狗 + 全局复位 + 资源门控
    flows.py      决策表：界面流程集中管理
    machine.py    状态机：显式状态 + 合法转移 + 路径规划
    template_lib  模板库（tools/template_lib.py 管理）

## 性能事实（1920x1080，实测）

    ┌─────────────────┬──────────┐
    │ 全屏 OCR        │  992 ms  │  ← 禁止
    │ 详情面板 OCR    │  250 ms  │
    │ 小区域 OCR      │   50 ms  │
    │ 模板匹配        │  1~5 ms  │
    │ 颜色采样        │  <1 ms   │
    └─────────────────┴──────────┘

## 两条硬规则

1. **任何 OCR 都必须给区域**；固定按钮用模板或颜色，不要用 OCR。
2. **任何写操作后必须校验**；读操作可以用缓存和单次读取。

## 用法

    from core import Vision, Input, Ui, anchors, Journal, Progress

    vs, inp = Vision(), Input()
    ui, log = Ui(vs, inp), Journal("我的任务")
    ui.start()

    print(anchors.describe(vs))          # 当前在哪个界面
    if anchors.is_(vs, "驱动仓库"):
        txt = vs.text((1400, 180, 1910, 960))
"""
# **懒加载**（BUG-105）。
#
# 原来这七行是**顶层 import** —— 于是 `import core` 会立刻拉进
# PIL / numpy / onnxruntime，实测 **359 ms**（基线 `import sys` 才 34 ms）。
#
# 更糟的是**连累子模块**：`import core.anchors` 要先跑完这个 `__init__`，
# 所以它也是 **348 ms** —— 明明 `anchors` 自己只需要 OCR 的**文字**接口。
#
# 用 PEP 562 的模块级 `__getattr__` 改成按需：
#   · `from core import Vision`   仍然可用（第一次访问时才 import）
#   · `import core; core.Ui`       仍然可用
#   · `from core import *`         仍然可用（靠 `__all__`）
#
# **只留两件事在 import 时做**：控制台编码修正、建运行时目录 ——
# 它们是「无论如何都该生效」的，而且很便宜。
_LAZY = {
    "Vision": (".vision", "Vision"),
    "Region": (".vision", "Region"),
    "Screen": (".vision", "Vision"),   # 兼容旧名字
    "Input": (".input", "Input"),
    "Ui": (".ui", "Ui"),
    "Journal": (".journal", "Journal"),
    # **`Progress` 在 2026-12-01 重组时删掉了** —— `core/progress.py` 是唯一
    # 一个「0 处 import」的模块（86 行）。**删模块必须同时删这张表**，
    # 否则 `test_lazy_names_are_reachable` 会 `ModuleNotFoundError`。
    "Machine": (".machine", "Machine"),
    "TRANSITIONS": (".machine", "TRANSITIONS"),
    "anchors": (".anchors", None),
    "vocab": (".vocab", None),
    "flows": (".flows", None),
    "recovery": (".recovery", None),
}

__all__ = sorted(_LAZY)


def __getattr__(name):
    """PEP 562：`core.X` 第一次被访问时才真的 import。（BUG-105）"""
    import importlib as _il
    ent = _LAZY.get(name)
    if ent is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    mod_name, attr = ent
    mod = _il.import_module(mod_name, __name__)
    val = mod if attr is None else getattr(mod, attr)
    globals()[name] = val          # 缓存：下次直接命中，不走这里
    return val


def __dir__():
    return sorted(list(globals()) + list(_LAZY))


# ===== 运行时目录 =====
# 工具会往这两个目录写文件。新用户 clone 下来没有它们，
# 不建会导致 FileNotFoundError（实测：filter_terms 首次跑就崩）。
# 放在 __init__ 里是因为每个工具都会 `from core import ...`。
def _ensure_runtime_dirs() -> None:
    try:
        from pathlib import Path as _P
        _root = _P(__file__).resolve().parent.parent.parent
        # **`od_test/shots` 也要建**（RT-09）。
        # 原来只建 `state` 和 `od_test`，而 `run_dismantle` 往
        # `od_test/shots/` 存截图 —— 干净机器上目录不存在，
        # `Image.save` 直接 FileNotFoundError，且发生在 --run 闸门之前。
        for _d in ("state", "od_test", "od_test/shots"):
            (_root / _d).mkdir(parents=True, exist_ok=True)
    except Exception:
        pass


_ensure_runtime_dirs()

# `Screen` 是 `Vision` 的旧名字 —— 它现在在 `_LAZY` 里，
# `core.Screen` 和 `core.Vision` 指向同一个类，且都按需加载。
# （原来是模块级一句 `Screen = Vision`，`Vision` 不 eager 之后直接 `NameError`。）

__all__ = [
    "Vision", "Input", "Ui", "Region", "Screen",
    "Journal", "Progress", "anchors", "vocab", "flows", "recovery",
    "Machine", "TRANSITIONS",
]
