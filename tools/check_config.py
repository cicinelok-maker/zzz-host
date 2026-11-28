"""检查配置是否齐全（第一次用先跑这个）。"""
from __future__ import annotations

import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
BASE = HERE.parent
sys.path.insert(0, str(HERE))

from core.paths import (summary, check, one_dragon_python, one_dragon_env)  # noqa: E402
import os


def main() -> int:
    print("=" * 64)
    print("配置检查")
    print("=" * 64)

    s = summary()
    for k, v in s.items():
        print(f"  {k:<18} {v}")

    missing = check()
    print()
    if missing:
        print("✘ 配置不完整：")
        for m in missing:
            print(f"    {m}")
        print()
        print("  做法（二选一）：")
        # **文件名别指错**（BUG-136）：要复制的是 `paths.example.json`
        # -> `paths.json`。原来写「复制 config.example.json 成 config.json」——
        # 而 `.gitignore` 里是 `paths.json` / `config.local.json`，
        # **没有 `config.json`**（那个是发布包里的成本/权重配置）。
        # 照原来那句话做会**覆盖掉真实的 config.json**。
        print("    1 复制 paths.example.json 成 paths.json，改成本机路径")
        print("    2 设环境变量 ONE_DRAGON_HOME / GAME_EXE")
        return 1

    print("✔ 路径配置齐全")

    # 检查 OneDragon 的 OCR 模块（核心依赖）
    print()
    import subprocess as _sp
    _py = one_dragon_python()
    if not _py:
        print("✘ 找不到 OneDragon 的 python.exe")
        return 1
    _code = "import one_dragon.base.matcher.ocr.onnx_ocr_matcher as m; print('ok')"
    # **字面量 dict 会把整个系统环境替换掉**（BUG-169）。
    #
    # 原来只传 2 个键，子进程丢了 PATH / SYSTEMROOT / TEMP 等 50 多个 ——
    # Windows 上少 SYSTEMROOT 会导致 Python 找不到系统 DLL，直接起不来。
    #
    # 而且 `PYTHONPATH: ""` 是**空字符串**，Python 会把它当成
    # 「把当前工作目录加入 sys.path」—— 于是子进程能 import 到 CWD 里的模块，
    # 产生这里根本不该有的依赖。
    _env = {**os.environ, "PYTHONIOENCODING": "utf-8"}
    _pp = one_dragon_env().get("PYTHONPATH", "")
    if _pp:
        _env["PYTHONPATH"] = _pp
    else:
        _env.pop("PYTHONPATH", None)      # 空值不要留，否则 CWD 进 sys.path
    _r = _sp.run([_py, "-c", _code], capture_output=True, text=True,
                 encoding="utf-8", errors="replace", env=_env, timeout=120)
    if _r.returncode == 0:
        print("✔ OneDragon OCR 模块可用")

        # **模型文件在不在**（E24）。
        #
        # 上面那句只证明「能 import」—— 而**源码包安装**（不是完整包）里
        # `assets/models/onnx_ocr` 是空的或缺失，import 照样成功。
        # 然后工具在**第一次读画面**时才去下载 100MB+，
        # 或者直接崩在 ONNXRuntimeError 上。
        #
        # 用户在这里看到「✔ 可用」，就再也不会怀疑这一步了。
        # **`OnnxOcrMatcher` 是懒加载的** —— 构造时只有一个 `_model` 占位，
        # `det_model_dir` 那些要到 `init_model()` 之后才有。
        # 所以不能靠构造对象来查路径，直接用模块级的 `get_ocr_model_dir()`。
        _chk = (
            "import os\n"
            "import one_dragon.base.matcher.ocr.onnx_ocr_matcher as m\n"
            "d = m.get_ocr_model_dir(m.DEFAULT_OCR_MODEL_NAME)\n"
            "print('DIR:' + str(d))\n"
            "if not os.path.isdir(d):\n"
            "    print('MISSING:' + d)\n"
            "else:\n"
            "    fs = [f for f in os.listdir(d) if f.endswith('.onnx')]\n"
            "    need = ['det.onnx', 'rec.onnx']\n"
            "    miss = [n for n in need if n not in fs]\n"
            "    print('MISSING:' + ','.join(miss) if miss else 'OK:' + ','.join(fs))\n"
        )
        _r2 = _sp.run([_py, "-c", _chk], capture_output=True, text=True,
                      encoding="utf-8", errors="replace", env=_env, timeout=120)
        _out2 = (_r2.stdout or "") + (_r2.stderr or "")
        if "OK:" in _out2:
            _fs = next((ln.split("OK:", 1)[1].strip()
                        for ln in _out2.splitlines() if "OK:" in ln), "")
            print(f"✔ OCR 模型文件齐全（{_fs}）")
        elif "MISSING:" in _out2:
            _miss = next((ln.split("MISSING:", 1)[1].strip()
                          for ln in _out2.splitlines() if "MISSING:" in ln), "")
            _dir = next((ln.split("DIR:", 1)[1].strip()
                         for ln in _out2.splitlines() if "DIR:" in ln), "")
            print("✘ OCR 模型文件**缺失**：")
            for _m in _miss.split(","):
                if _m.strip():
                    print(f"     {_m.strip()}")
            if _dir:
                print(f"   模型目录：{_dir}")
            print("   → 你装的可能是「源码包」不是「完整包」。")
            print("     完整包带 assets/models/onnx_ocr（约 100MB+）。")
            print("     缺了它，工具会在**第一次读画面**时才去下载，或者直接崩。")
            return 1
        else:
            print("⚠ OCR 模型文件检查没跑成（不影响 import，但不确定模型齐不齐）")
            print("   ", _out2.strip()[:160])
    else:
        print("✘ OneDragon OCR 模块加载失败：")
        print("   ", ("".join((_r.stdout or "", _r.stderr or "")))[:200])
        print("  → OneDragon 可能版本太旧，或不是完整包")
        return 1

    # **致命项计数**（BUG-110）。
    #
    # 原来「缺 disc_meta.json」「角色连定位都没有」这两项只打 ✘，
    # 末尾照样 `return 0` —— RT 实测：「25 行全 ⚠，却 exit=0」。
    # 于是 `python tools/check_config.py; echo $?` 永远看不出环境有问题。
    fatal = 0

    # ---------- 游戏窗口 + 分辨率 ----------
    #
    # 这两个是**新用户最常见的第一次失败原因**，而原来 `check_config`
    # 一个都不查（只查路径/OCR/角色配置）。
    # 用户看到「环境 OK」然后每个点击都偏，很难自己想到是分辨率的问题。
    print()
    try:
        import live as _live
        _w = _live.find_window()
    except Exception as _e:
        _w = None
    if _w:
        _ww, _wh = int(_w.get("w") or 0), int(_w.get("h") or 0)
        if (_ww, _wh) == (1920, 1080):
            print(f"✔ 游戏窗口：{_ww}x{_wh}（本工具的标定分辨率）")
        else:
            print(f"✘ 游戏窗口是 {_ww}x{_wh}，本工具按 **1920x1080** 标定")
            print(f"    → 所有点击都会偏。改：游戏内设置 → 画面 → 分辨率 1920x1080")
            print(f"      （用「窗口化」或「全屏窗口化」，独占全屏抓不到画面）")
            fatal += 1
    else:
        # **不算致命** —— 可以先配好环境再开游戏。
        print("· 游戏没在运行（不影响本检查，但跑工具前要先开）")
        print("    启动：python tools/zzz_launch.py")

    # 检查 disc_meta 和角色
    meta_p = HERE / "disc_meta.json"
    print()
    if meta_p.exists():
        # **坏 JSON 不能把环境检查本身弄崩**（BUG-240）。
        #
        # 原来这里裸 `json.loads(read_text())` —— 而 `check_config` 的职责
        # 正是「环境有问题时告诉用户怎么修」。它自己崩了，用户看到的是
        # 30 行 traceback，最后那句「先跑 check_config 看看」也没用了。
        try:
            meta = json.loads(meta_p.read_text(encoding="utf-8"))
        except Exception as e:
            print(f"✘ disc_meta.json 读不了：{type(e).__name__}: {e}")
            print("   这个文件是发布集的一部分，正常不会坏 —— 重新 pull 一次。")
            meta = None
            fatal += 1        # 这个文件用计数器记致命项（不是函数）
        roles = ((meta or {}).get("角色") or {})
        # **读不了就别再说「✔ ... 0 个角色」**（BUG-240）——
        # 上面刚打了 ✘ 读不了，紧接着一个 ✔ 0 个角色，
        # 读的人会以为「文件是好的，只是没配角色」，方向完全反了。
        if meta is not None:
            print(f"✔ disc_meta.json：{len(roles)} 个角色")
        # 分三级：
        #   完整（有专门配装）→ 精确判定
        #   只有定位（靠职业模板）→ 能跑，精度略低
        #   连定位都没有 → 真有问题
        full, tpl_only, broken = [], [], []
        for n, c in roles.items():
            has_cfg = bool(c.get("四件套") and c.get("主词条")
                           and c.get("有效副词条"))
            has_role = bool(c.get("定位") or c.get("岗位"))
            if has_cfg:
                full.append(n)
            elif has_role:
                tpl_only.append(n)
            else:
                broken.append(n)

        print(f"  ✔ 完整配装 {len(full)} 个")
        if tpl_only:
            print(f"  · 靠职业模板 {len(tpl_only)} 个（能跑，精度略低）")
            print(f"      {tpl_only}")
            print(f"      要精确的话在 disc_meta.json 补「四件套/主词条/有效副词条」")
        if broken:
            print(f"  ✘ 连定位都没有 {len(broken)} 个：{broken}")
            print(f"      → 这些角色会被当成强攻处理，**可能判错、刷错本**")
            fatal += 1
    else:
        print("✘ 缺 tools/disc_meta.json —— 没有任何角色配置，工具全跑不了")
        fatal += 1

    # 检查飞书（本机可选，发布版不含）
    print()
    if not (HERE / "feishu.py").exists():
        print("· 没装飞书通知（可选功能，不影响主流程）")
        fc = None
    else:
        fc = HERE / "feishu_conf.json"
    if fc is not None and fc.exists():
        try:
            d = json.loads(fc.read_text(encoding="utf-8"))
            ok = bool(d.get("app_id") and d.get("app_secret"))
            print(f"{'✔' if ok else '⚠'} 飞书凭证：{'已配' if ok else '不完整'}"
                  f"（可选功能）")
        except Exception:
            print("⚠ 飞书凭证文件读不了（可选功能）")
    elif fc is not None:
        print("· 没配飞书凭证（可选功能，不影响主流程）")

    print()
    print("下一步：")
    print("  python tools/zzz_launch.py --check   # 检查游戏")
    print("  python tools/smoke_test.py           # 跑自检")
    print()

    # 管理员权限：非管理员时按键注入会被 Windows UIPI 静默丢弃，
    # 表现为「工具白等到超时」而不是报错（朋友实测 254 秒才发现）。
    try:
        if str(Path(__file__).resolve().parent) not in sys.path:
            sys.path.insert(0, str(Path(__file__).resolve().parent))
        from core.input import is_admin
        if is_admin():
            print("✔ 管理员权限：有（按键注入正常）")
        else:
            # **计入致命项**：没有管理员，所有会动游戏的工具全部跑不了
            # （`ui.start()` 会直接 `SystemExit(2)`）。
            # 原来这里只是 ⚠ —— `check_config` 照样 exit 0，
            # 于是「环境检查通过」这句话是假的。
            print("✘ 管理员权限：没有")
            print("   按键/点击会被 Windows UIPI 静默丢弃 ——")
            print("   工具不会报错，而是白等到超时（实测 150~254 秒）")
            print("   正确用法：右键终端 → 以管理员身份运行")
            print("   或跑项目根的：.\\admin.ps1（自动提权）")
            fatal += 1
    except Exception as e:
        print(f"· 管理员权限：查不到（{type(e).__name__}）")

    if fatal:
        print()
        print(f"✘ 有 {fatal} 个致命问题 —— 上面的 ✘ 行必须处理才能正常跑")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())