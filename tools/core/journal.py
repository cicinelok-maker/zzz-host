"""结构化日志 + 截图留证：出问题能复盘。

每步记录：时间、模块、动作、耗时、结果、附带截图文件名。
日志是 JSONL，方便直接过滤统计；截图进 od_test/journal/日期/ 下。
"""
from __future__ import annotations

import json
import re
import time
from datetime import datetime
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent.parent
LOG_DIR = BASE / "od_test" / "journal"


class Journal:
    def __init__(self, task: str = "general", keep_shots: bool = True):
        self.task = task
        self.keep_shots = keep_shots
        day = datetime.now().strftime("%Y%m%d")
        self.dir = LOG_DIR / day
        self.dir.mkdir(parents=True, exist_ok=True)
        safe = re.sub(r"[^\w\-]+", "_", task)[:40]
        self.path = self.dir / f"{safe}.jsonl"
        self.t0 = time.time()
        self.records: list[dict] = []
        self._shot_n = 0        # 截图序号（同一秒里防覆盖，BUG-248）

    # ---------- 记录 ----------
    def log(self, step: str, action: str, *, ok: bool = True,
            ms: float | None = None, detail: str = "", shot=None) -> dict:
        """记一条。`ms` 不传就**自动按「距上一条的间隔」算**（BUG-102）。

        ## 病

        `ms` 原来默认 0.0，而**全仓没有任何调用者传它**（实测两处
        `ms =` 都是同名局部变量，和这里无关）。于是 `summary()` 的
        「最慢 5 步」永远是 0ms —— 那一节**看起来有内容，实际全是零**。

        ## 现在

        不传就取 `now - 上一条的 now`：那正是「这一步花了多久」。
        调用方一行都不用改，而「最慢 5 步」真的能指出慢在哪。

        想精确计时可以显式传 `ms=`（比如包了 `time.perf_counter()` 的地方）。
        """
        _now = time.time()
        if ms is None:
            _prev = getattr(self, "_last_t", None)
            ms = 0.0 if _prev is None else (_now - _prev) * 1000.0
        self._last_t = _now
        rec = {
            # **带上时区**（BUG-248）：只写时分秒的话，
            # 跨时区/跨机器对比日志时没法对齐；夏令时切换那天歧义更大。
            # 用 `astimezone()` 拿本机当前 offset，`%z` 形如 `+0800`。
            # **记录带 schema 版本**（BUG-108）。
            #
            # 不带版本的话，以后加/改字段时读端分不出
            # 「这是旧格式」还是「这个字段缺失」——
            # 而 `disc_progress.json` 早就带 `_schema: 2` 了，这里一直没跟。
            "_schema": 1,
            "ts": datetime.now().strftime("%H:%M:%S.%f")[:-3],
            "tz": datetime.now().astimezone().strftime("%z"),
            "t": round(time.time() - self.t0, 2),
            "task": self.task,
            "step": step,
            "action": action,
            "ok": ok,
            "ms": round(ms, 1),
            "detail": detail[:300],
        }
        if shot is not None and self.keep_shots:
            rec["shot"] = self.shot(step, shot)
        self.records.append(rec)
        with self.path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
        flag = "OK" if ok else "--"
        print(f"  [{flag}] {step:<10} {action:<22} {ms:6.0f}ms  {detail[:60]}")
        return rec

    def shot(self, step: str, img) -> str:
        """保存一帧到日志目录，返回文件名"""
        try:
            from PIL import Image
            safe = re.sub(r"[^\w-]+", "_", step)
            # **同一秒里的同名截图不能互相覆盖**（BUG-248）。
            #
            # 原来只有 `%H%M%S` —— 循环里连着截同一 `step` 的图时
            # （`for _ in range(3): log.log(..., shot=vs.grab())`）
            # 文件名一模一样，**只剩最后一张**。
            # 而这正是「出问题时想回看前几次长什么样」的时候。
            self._shot_n += 1
            stamp = datetime.now().strftime("%H%M%S")
            name = f"{stamp}_{self._shot_n:03d}_{safe}.png"
            Image.fromarray(img[:, :, ::-1]).save(self.dir / name)
            return name
        except Exception:
            return ""

    # ---------- 统计 ----------
    def summary(self) -> str:
        total = len(self.records)
        bad = [r for r in self.records if not r["ok"]]
        slow = sorted(self.records, key=lambda r: -r["ms"])[:5]
        lines = [f"任务 {self.task}：{total} 步，失败 {len(bad)} 步，"
                 f"总耗时 {time.time() - self.t0:.1f}s",
                 f"  日志：{self.path}"]
        if bad:
            lines.append("  失败步骤：")
            for r in bad[:10]:
                lines.append(f"    {r['step']}/{r['action']}  {r['detail'][:60]}")
        if slow:
            lines.append("  最慢 5 步：")
            for r in slow:
                lines.append(f"    {r['step']:<10} {r['ms']:.0f}ms")
        return "\n".join(lines)


# 全局默认实例，方便随时记录
GLOBAL = Journal("global")
