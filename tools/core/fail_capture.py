"""失败现场保留。

## 为什么需要（2026-11-30）

查「奥菲丝&鬼火」那个 bug 时，日志只有：

```
第 10 屏找到「奥菲丝&鬼火」名字 @(608,705)，点卡片 @(608,645)
点 @(608,645) 后网格关了 ✔
点了但读到的是「空」
```

**关键信息缺了一半：「点完之后画面上到底是什么」。**

我为了看清它，单独写了两次诊断脚本去 dump 顶部区域 ——
**而那是每次出问题都要重做一遍的事。**

这个模块把这件事变成默认行为：**出问题时把当时的画面和 OCR 一起存下来。**

## 存什么

```
state/failures/20261130_134512_选不中_奥菲丝&鬼火/
    frame.png     当前截图
    ocr.tsv       所有 OCR 框（x, y, 文本）
    meta.json     当时的状态（工具、参数、锚点判定）
```

**只留最近 50 组**，别把 state/ 撑爆。

## 怎么用

```python
from core import fail_capture

if not select_agent(ui, name):
    fail_capture.capture(vs, "选不中", name)
```

**它自己不会抛异常** —— 存不下来就当没存过，绝不因为「存证据」把主流程搞崩。
"""
from __future__ import annotations

import json
import shutil
import time
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent.parent
FAIL_DIR = BASE / "state" / "failures"

#: 最多留几组。超了从最旧的开始删。
KEEP = 50


def _safe(name: str) -> str:
    """目录名里不能有的字符换掉（角色名里有 `&` `·`）。"""
    bad = '<>:"/\\|?*'
    out = "".join("_" if c in bad else c for c in str(name))
    return out[:40] or "unknown"


def capture(vs, tag: str, subject: str = "", extra: dict | None = None) -> Path | None:
    """存一组失败现场。返回目录，失败返回 None。

    ## 这个函数**不许抛**

    调用点都在失败分支里 —— 那时主流程已经出问题了，
    **再因为「存证据」炸一次，就完全不知道发生了什么。**
    所以整个函数体包在 `try` 里，出错就静默返回 None。
    """
    try:
        stamp = time.strftime("%Y%m%d_%H%M%S")
        d = FAIL_DIR / f"{stamp}_{_safe(tag)}_{_safe(subject)}"
        d.mkdir(parents=True, exist_ok=True)

        # ---- 截图 ----
        try:
            img = vs.frame(force=True)
            import cv2
            # **不能用 `cv2.imwrite(str(path))`**（2026-11-30 实测）：
            # OpenCV 在 Windows 上走的是窄字符 API，**路径里有中文就静默失败**
            # —— 不抛异常、返回 False，于是 frame.png 根本没生成。
            #
            # 而我们的目录名必然带中文（`state/failures/<时间>_选不中_奥菲丝&鬼火`）
            # —— 这是「截图这条路第一次跑就废」的经典场景。
            #
            # 改成 `imencode` + 自己写字节，绕开 OpenCV 的文件名处理。
            ok, buf = cv2.imencode(".png", img)
            if not ok:
                raise RuntimeError("cv2.imencode 失败")
            (d / "frame.png").write_bytes(buf.tobytes())
        except Exception as e:
            (d / "frame.txt").write_text(f"截图失败：{e}", encoding="utf-8")

        # ---- 所有 OCR 框 ----
        try:
            lines = ["x\ty\ttext"]
            for it in vs.items((0, 0, 1920, 1080)):
                t = (it.get("text") or "").replace("\t", " ").replace("\n", " ")
                if t.strip():
                    lines.append(f"{int(it.get('cx') or 0)}\t"
                                 f"{int(it.get('cy') or 0)}\t{t}")
            (d / "ocr.tsv").write_text("\n".join(lines), encoding="utf-8")
        except Exception as e:
            (d / "ocr.txt").write_text(f"OCR dump 失败：{e}", encoding="utf-8")

        # ---- 元信息 ----
        meta = {"时间": stamp, "标签": tag, "对象": subject,
                "调用栈": _who(), "额外": extra or {}}
        try:
            from core import anchors
            meta["锚点判定"] = anchors.describe(vs)
        except Exception:
            pass
        # **走原子写**（E6）—— 裸 `write_text(json.dumps(...))` 写到一半被杀
        # 就是半截 JSON，而读侧 `except: return {}` 会让整份记录消失。
        from core import atomic as _aw
        _aw.write_json(d / "meta.json", meta)

        _prune()
        print(f"  已存失败现场：{d.relative_to(BASE)}")
        return d
    except Exception:
        return None


def _who() -> str:
    """谁调用的 —— 出问题时一眼看出是哪个工具。"""
    try:
        import traceback
        frames = traceback.extract_stack()
        for fr in reversed(frames[:-2]):
            p = str(fr.filename)
            if "fail_capture" in p:
                continue
            name = Path(p).name
            if name.startswith("zzz_") or name in ("pick_agent.py", "live.py"):
                return f"{name}:{fr.lineno} {fr.name}()"
        return ""
    except Exception:
        return ""


def _prune() -> None:
    """只留最近 KEEP 组。"""
    try:
        if not FAIL_DIR.exists():
            return
        dirs = sorted((p for p in FAIL_DIR.iterdir() if p.is_dir()),
                      key=lambda p: p.name)
        for old in dirs[:-KEEP]:
            shutil.rmtree(old, ignore_errors=True)
    except Exception:
        pass
