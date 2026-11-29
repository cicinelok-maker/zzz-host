"""审计：这套东西作为「别人的 agent 的工具集」够不够用。

## 一个外部 agent 接入需要什么

1. **能力清单** —— 有哪些工具、每个干什么、参数是什么（机器可读）
2. **稳定输出** —— 结构化结果（JSON），不是只有给人看的 print
3. **退出码约定** —— 成功/失败/配置缺失要能区分
4. **状态契约** —— 中间产物（status_*.json / discs_v2.json）的字段定义
5. **前置条件自检** —— 一条命令确认环境能用
6. **幂等性** —— 重复跑不会搞坏
"""
import json
import pathlib
import re
import enc  # noqa: E402,F401  —— 修控制台编码（BUG-111）

BASE = pathlib.Path(__file__).resolve().parent.parent
T = BASE / "tools"

# **①②共用一个跳过集**（BUG-133，2026-11-30）。
#
# 原来 ① 跳过 5 个前缀（audit_/selftest_/_/check_/gen_），
# ② 只跳过 3 个（audit_/selftest_/_）——
# **`check_config.py` / `gen_manifest.py` 在 ② 里被当成「工具」统计**，
# 于是退出码表里混进了自检脚本的码，读的人会以为那是工具约定。
SKIP_PREFIX = ("audit_", "selftest_", "_", "check_", "gen_")

print("=" * 78)
print("① 哪些工具有 --json（结构化输出）")
print("=" * 78)
with_json = []
without = []
for f in sorted(T.glob("*.py")):
    if f.name.startswith(SKIP_PREFIX):
        continue
    s = f.read_text(encoding="utf-8", errors="replace")
    if '"--json"' in s or "'--json'" in s:
        with_json.append(f.name)
    else:
        without.append(f.name)
print(f"  有 --json：{len(with_json)} 个")
for n in with_json[:12]:
    print(f"    {n}")
print(f"  没有 --json：{len(without)} 个")
for n in without[:12]:
    print(f"    {n}")

print()
print("=" * 78)
print("② 退出码约定")
print("=" * 78)


def _exit_codes(src: str) -> list:
    """这个工具**真的会返回**哪些退出码。

    ## 为什么不用正则（BUG-133，2026-11-30）

    原来是 `re.findall(r"return (\\d)\\b", s)` —— 三个漏洞：

    | 写法 | 正则抓到吗 |
    |---|---|
    | `return 5` | ✔ |
    | `return 10` | ✘（`\\d` 只吃一位，`0` 不算 `\\b` 边界） |
    | `sys.exit(2)` | ✘ |
    | `raise SystemExit(9)` | ✘ |

    而全仓 **`sys.exit(N)` 和 `return N` 数量级差不多** ——
    用正则统计出来的「退出码约定」是**残缺的**。

    ## 现在：AST

    抓三类：`Return` 的整数字面量、`sys.exit(...)`、`raise SystemExit(...)`。
    非字面量（变量/表达式）记成 `"?"`，**说明算不出来**，不要假装没看见。
    """
    import ast as _ast
    try:
        tree = _ast.parse(src)
    except SyntaxError:
        return []
    out = set()

    def _const(node):
        if isinstance(node, _ast.Constant) and isinstance(node.value, int):
            return node.value
        return None

    for node in _ast.walk(tree):
        # return N
        if isinstance(node, _ast.Return) and node.value is not None:
            v = _const(node.value)
            out.add(v if v is not None else "?")
        # sys.exit(N) / raise SystemExit(N)
        if isinstance(node, _ast.Call):
            fn = _ast.unparse(node.func)
            if fn in ("sys.exit", "exit", "quit") and node.args:
                v = _const(node.args[0])
                out.add(v if v is not None else "?")
        if isinstance(node, _ast.Raise) and node.exc is not None:
            if isinstance(node.exc, _ast.Call) and "SystemExit" in _ast.unparse(node.exc.func):
                if node.exc.args:
                    v = _const(node.exc.args[0])
                    out.add(v if v is not None else "?")
    # 数字排在前面，`?` 排最后
    return sorted(out, key=lambda x: (x == "?", x if x != "?" else 0))


codes = {}
for f in sorted(T.glob("*.py")):
    if f.name.startswith(SKIP_PREFIX):
        continue
    s = f.read_text(encoding="utf-8", errors="replace")
    found = _exit_codes(s)
    if found:
        codes[f.name] = found
# **不能直接 `sorted`** —— 里面有 `"?"`（算不出字面量的）和整数，
# Python 3 里 `"?" < 5` 会抛 TypeError（2026-11-30 实测 exit 1）。
all_codes = sorted({c for v in codes.values() for c in v},
                   key=lambda x: (x == "?", x if x != "?" else 0))
print(f"  用到的退出码：{all_codes}")
print(f"  有 return 数字的工具：{len(codes)} 个")

print()
print("=" * 78)
print("③ 中间产物（状态契约）")
print("=" * 78)
STATE = BASE / "state"
if STATE.exists():
    for f in sorted(STATE.glob("*.json")):
        try:
            d = json.loads(f.read_text(encoding="utf-8"))
            if isinstance(d, dict):
                print(f"  {f.name:<28} dict  keys={list(d.keys())[:5]}")
            elif isinstance(d, list):
                k = list(d[0].keys())[:6] if d and isinstance(d[0], dict) else "?"
                print(f"  {f.name:<28} list[{len(d)}] 项字段={k}")
        except Exception:
            print(f"  {f.name:<28} 读不了")

print()
print("=" * 78)
print("④ 有没有机器可读的能力清单")
print("=" * 78)
for name in ["tools.json", "manifest.json", "capabilities.json",
             "capabilities.md", "AGENTS.md", "agent.md"]:
    p = BASE / name
    print(f"  {'✔' if p.exists() else '✘'} {name}")

print()
print("=" * 78)
print("⑤ 给人看的文档有多大（agent 读不读得动）")
print("=" * 78)
for name in ["README.md", "INSTALL.md", "TOOLS.md", "MAINTENANCE.md"]:
    p = BASE / name
    if p.exists():
        n = len(p.read_text(encoding="utf-8", errors="replace").splitlines())
        print(f"  {name:<20} {n:>5} 行")