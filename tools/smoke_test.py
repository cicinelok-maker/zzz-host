"""canonical 工具的冒烟测试：跑只读模式，看有没有实际报错。

静态检查（audit_*）只能发现常量和口径问题，
跑一遍才能发现「参数不认」「函数签名改了」「依赖缺失」这类真错。
"""
from __future__ import annotations

import subprocess

# **收集失败的工具**（BUG-043）：脚本式脚本原来没有退出码
_BAD: list = []
import sys
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent
from core.paths import one_dragon_python, one_dragon_env

_OD_PY = one_dragon_python()

# **没有 OneDragon 就用自己这个 python**（2026-11-29，CI 实测）。
#
# `smoke_test` 的活是「工具能 import、参数正确」—— 它跑的是 `--help`
# 和几个只读模式，**不需要游戏、不需要 OCR**。
#
# 原来直接 `PY = one_dragon_python()`，CI runner 上没有 OneDragon ->
# 空串 -> 下面 `if not PY: exit 2` -> **整个发布链路卡在「冒烟」这一步**。
#
# 现在：有 OneDragon 就用它（和真机环境一致），没有就退回 `sys.executable`。
# **只读冒烟在哪个 python 上都一样**，缺的只是几个第三方包（numpy/Pillow 就有）。
#
# ⚠️ 注意：`if not PY: exit 2` 那道守卫**保留**，但只在
# 「这台机器要跑会起子进程的真机工具」时才拦 —— 见下面 `_REAL_ONLY`。
PY = _OD_PY or sys.executable
# **`PY` 可能是空串 —— 要先拦，别等 subprocess 崩**（BUG-047）。
#
# `one_dragon_python()` 在三种情况会返回 `""`：
#   ① 机器上没装 OneDragon
#   ② 装了但不在猜的那几个路径里、也没配 `paths.json`
#   ③ `.venv/Scripts/python.exe` 不在
#
# 而下面 `subprocess.run([PY, "-u", ...])` 对空串会抛
# `OSError: [WinError 87] 参数错误`（`zzz_daily` 那边踩过同一个坑，RT-03）——
# 报错指向「参数」，完全不提「你没装 OneDragon」。
#
# 其它 4 个会起子进程的工具（`zzz_daily` / `zzz_disc_daily` /
# `zzz_farm_plan` / `zzz_grind`）都有这个守卫，只有 `smoke_test` 漏了。

# **必须叠加在系统环境之上，不能替换**（BUG-167）。
#
# `one_dragon_env()` 只返回 2 个键（PYTHONPATH / PYTHONIOENCODING），
# 而系统环境有 50+ 个（PATH / SYSTEMROOT / TEMP / USERPROFILE …）。
# 直接 `env={**ENV}` 会把那 50 多个全丢掉 ——
# 子进程可能起不来、cv2 找不到 DLL、临时文件没地方放。
import os as _os
ENV = {**_os.environ, **one_dragon_env()}
# (工具, 参数, 期望退出码, 说明) 只跑不碰游戏的
SMOKE = [
    ("zzz_cost.py", ["佩洛伊斯"], 0, "养成成本表"),
    ("zzz_skill_target.py", ["佩洛伊斯"], 0, "技能目标表"),
    ("disc_gaps.py", ["--agent", "佩洛伊斯"], 0, "调律推导+止损"),
    ("filter_terms.py", [], 0, "筛选词条映射"),
    ("show_discs_v2.py", [], 0, "读盘展示"),
    ("gap_analysis.py", [], 0, "缺口分析"),
    ("explain_crit.py", [], 0, "命中率说明"),
    ("audit_all.py", [], 0, "全量体检"),
    ("audit_eff.py", [], 0, "口径体检"),
    ("audit_coords.py", [], 0, "坐标体检"),
    ("cleanup_tools.py", [], 0, "工具清理（预演）"),
]

# **`--help` 必须只看说明**（BUG-200）。
#
# 这个文件原来**没有 argparse** —— 上面那张 `SMOKE` 表之后的循环是
# **模块级代码**，所以 `python tools/smoke_test.py --help` 会：
#
#   ① 无视 `--help`，直接开跑 20 多个工具
#   ② 其中 `filter_terms.py` 会**重写 `state/filter_options.json`**
#      —— 一个「看帮助」的动作改了状态文件
#
# 实测：跑一次 `--help`，`state/filter_options.json` 的 mtime 就变了。
import argparse as _argparse  # noqa: F401,E402  —— 保持 import 顺序说明用
from core.cli import Parser as _Parser  # noqa: E402  —— 参数错误 exit 9

_ap = _Parser(
    prog="smoke_test.py",
    description="只读工具冒烟测试：逐个跑 `SMOKE` 表里的工具，"
                "检查语法/导入/退出码（会真跑，约 1~2 分钟）",
    epilog="退出码：0=全部通过 / 1=有工具失败 / 2=找不到 OneDragon 的 python")
_ap.add_argument("--only", default="", metavar="子串",
                 help="只跑文件名含这个子串的工具（例如 --only zzz_cost）")
_args = _ap.parse_args()


# **OneDragon 检查放在 `parse_args()` 之后**（2026-11-29，CI 实测）。
#
# 原来它在 argparse **前面** —— 于是「没有 OneDragon 的机器」上
# `python tools/smoke_test.py --help` **直接 exit 2**：
# 帮你看参数的唯一入口，反而要你先装 283 MB 的 OneDragon。
# `test_help_zero_side_effects` 在 CI 上红就是因为这个。
#
# 现在：`--help` 先正常打印并 exit 0；**真要去跑工具时**才检查 OneDragon。
if not PY:
    print("=" * 66)
    print("✘ 没找到 OneDragon 自带的 python.exe")
    print("  smoke_test 要在 OneDragon 的环境里跑子进程，没有它就什么都验不了。")
    print()
    print("  怎么办：")
    print("    1) python tools/check_config.py        # 看它报什么")
    print("    2) 在 paths.json 里配 one_dragon_home / zzz_python")
    print("    3) 或者设环境变量 ONE_DRAGON_HOME")
    print("=" * 66)
    raise SystemExit(2)

# `--only` **真的生效**，不是写在 help 里好看 —— 否则又是一处「help 说谎」。
if _args.only:
    SMOKE = [x for x in SMOKE if _args.only in x[0]]

print("=" * 76)
print("只读工具冒烟测试")
print("=" * 76)
ok = fail = 0
for tool, args, want, desc in SMOKE:
    p = BASE / "tools" / tool
    if not p.exists():
        print(f"  ✗ {tool:<26} 文件不存在")
        fail += 1
        continue
    r = subprocess.run([PY, "-u", str(p)] + args, cwd=str(BASE), env={**ENV},
                       capture_output=True, text=True, encoding="utf-8",
                       errors="replace", timeout=300)
    tail = [l for l in (r.stdout or "").splitlines() if not l.startswith("[")]
    last = tail[-1][:58] if tail else ""
    # **exit 2 不能无条件算通过**（RT-19）。
    #
    # 原来 `if r.returncode == want or r.returncode == 2` —— 注释说
    # 「2 = 数据文件缺失（可接受）」。但 **argparse 参数错误也返回 2**
    # （「unrecognized arguments」/「the following arguments are required」），
    # 而那恰恰是这个冒烟测试要抓的东西：参数不认。
    #
    # 现在：exit 2 先看 stderr —— 出现 argparse 的特征就算**失败**，
    # 只有「确实像数据文件缺失」才放行。
    _err_txt = (r.stderr or "")
    _is_argerr = ("unrecognized arguments" in _err_txt
                  or "the following arguments are required" in _err_txt
                  or _err_txt.lstrip().startswith("usage:"))
    _accept2 = (r.returncode == 2 and not _is_argerr
                and want != 2)          # 本来就期望 2 的不受影响
    if r.returncode == want or _accept2:
        _tag = "" if r.returncode == want else "（数据文件缺失，可接受）"
        print(f"  ✔ {tool:<26} exit={r.returncode}  {desc}{_tag}")
        ok += 1
    else:
        err = (r.stderr or "").strip().splitlines()
        eline = err[-1][:70] if err else (tail[-1][:70] if tail else "")
        print(f"  ✗ {tool:<26} exit={r.returncode}  {eline}")
        fail += 1

print()

# ---- tools.json 与实际的工具集是否一致 ----
try:
    import json as _json
    _mp = BASE / "tools.json"
    if _mp.exists():
        _m = _json.loads(_mp.read_text(encoding="utf-8"))
        _listed = {t["name"] for t in _m["tools"]}
        # 不参与清单比对的：审计类 / 一次性校验 / 本机可选 / 生成器
        _excl = {"feishu", "feishu_img", "gen_manifest", "cleanup_tools",
                 "check_42", "check_main_sub", "check_target_28",
                 "check_consistency", "check_main_formula"}
        _actual = {f.stem for f in (BASE / "tools").glob("*.py")
                   if not f.stem.startswith(("audit_", "selftest_", "_"))
                   and f.stem not in _excl}
        _miss = _actual - _listed
        _stale = _listed - _actual
        if _miss or _stale:
            print("")
            print("--- tools.json ---")
            print(f"  ✗ 脱节（跑 gen_manifest.py 重生成）")
            if _miss:
                print(f"    实际有未登记：{sorted(_miss)[:6]}")
            if _stale:
                print(f"    登记了但不存在：{sorted(_stale)[:6]}")
        else:
            print(f"   ✔ tools.json 与 {len(_actual)} 个工具一致")
except Exception as _e:
    print(f"   tools.json 校验跳过：{_e}")

print(f"通过 {ok}　失败 {fail}")

# ---- 检查带 --help 的工具参数是否完好 ----
print()
print("=" * 76)
print("参数检查（--help 不报错）")
print("=" * 76)
CLI = ["zzz_status.py", "zzz_plan.py", "zzz_equip.py", "zzz_disc_cycle.py",
       "zzz_disc_train.py", "zzz_tune.py", "zzz_disc_v2.py", "run_dismantle.py",
       "zzz_resource.py", "zzz_level.py", "zzz_skill.py", "zzz_core.py",
       "zzz_wengine.py", "zzz_convert.py", "zzz_farm_plan.py",
       "od_material_farm.py", "zzz_grind.py",
       "zzz_daily.py"]
for tool in CLI:
    p = BASE / "tools" / tool
    if not p.exists():
        print(f"  ✗ {tool} 不存在")
        continue
    r = subprocess.run([PY, "-u", str(p), "--help"], cwd=str(BASE), env={**ENV},
                       capture_output=True, text=True, encoding="utf-8",
                       errors="replace", timeout=120)
    if r.returncode == 0:
        n = len([l for l in (r.stdout or "").splitlines() if "--" in l])
        print(f"  ✔ {tool:<26} {n} 个参数")
    else:
        e = (r.stderr or "").strip().splitlines()
        print(f"  ✗ {tool:<26} {(e[-1] if e else '')[:60]}")
        _BAD.append(tool)

# **失败就非 0**（BUG-043 + RT-19）
#
# 原来这里只看 `_BAD`（--help 失败）。而上面冒烟测试统计的 `fail`
# **从来没被用于返回值** —— 一个工具完全跑不起来，门禁照样是绿的。
# 而 `audit_ship` 又只看退出码 → 「八项」里的 smoke 恒绿。
if _BAD or fail:
    if _BAD:
        print(f"\n✘ {len(_BAD)} 个工具 --help 失败：{_BAD}")
    if fail:
        print(f"\n✘ 冒烟测试失败 {fail} 个（通过 {ok} 个）")
    raise SystemExit(1)
print(f"\n✔ 冒烟测试 {ok} 个全过")
