"""生成 tools.json —— 机器可读的能力清单。

## 为什么（用户问「别人的 agent 接进去就能跑吗」）

一个外部 agent 要接入，需要知道：
1. 有哪些工具（不用读 7000 行文档）
2. 每个怎么调（命令 + 参数）
3. 输出是什么（文件路径 + 字段）
4. 需要什么前置（游戏开着？先跑 status？）
5. 退出码什么意思

现在什么都没有，所以「接进去就能跑」不成立。

## 做法

**扫描实际代码生成**，不是手写 —— 手写的会和代码脱节。
从这个脚本能跑出真实的东西：argparse 的定义、--json 有没有、
return 的数字、写的文件。
"""
from __future__ import annotations
from core import atomic as _aw

import ast
import json
import pathlib
import re

BASE = pathlib.Path(__file__).resolve().parent.parent
T = BASE / "tools"

# 手写的元信息（这些代码里看不出来，只能人写）
META = {
    "zzz_status.py": {
        "purpose": "读角色当前状态：6 个位号的主词条/副词条/有效值 + 等级 + 技能",
        "outputs": ["state/status_<agent>.json"],
        "requires": ["game_running"],
        "idempotent": True,
        "produces_for": ["zzz_plan", "zzz_daily", "farm_gap"],
    },
    "zzz_plan.py": {
        "purpose": "算 4+2 最优换装方案（主词条错的盘会被排除）",
        "outputs": ["state/plan.json"],
        "requires": ["game_running", "status_<agent>.json"],
        "idempotent": True,
    },
    "zzz_daily.py": {
        "purpose": "角色养成一轮：盘点→缺口→电量→刷本→养成→记账→汇报",
        "outputs": ["state/disc_progress.json"],
        "requires": ["game_running"],
        "idempotent": False,
        "destructive": True,
        "note": "会真的花电量和材料",
    },
    "zzz_disc_daily.py": {
        "purpose": "只管驱动盘的每日养成（带电量规划和趋势）",
        "outputs": ["state/disc_progress.json"],
        "requires": ["game_running"],
        "idempotent": False,
        "destructive": True,
    },
    "zzz_grind.py": {
        "purpose": "多轮收敛：一直跑到目标条数或资源耗尽",
        "outputs": ["state/disc_progress.json"],
        "requires": ["game_running"],
        "idempotent": False,
        "destructive": True,
    },
    "zzz_launch.py": {
        # 7 是 _map_enter 映射出来的（enter_game 超时 → 等进入游戏超时），
        # 正则扫不到字面量 return 7，所以显式声明。
        "exit_codes": [0, 1, 2, 3, 5, 6, 7],
        "purpose": "启动游戏 + 等窗口 + 点「进入游戏」到世界；已在运行时也会确认可操作",
        "outputs": [],
        "requires": ["game_exe"],
        "idempotent": True,
    },
    "zzz_mcp.py": {
        # **MCP 入口不是只读的**（BUG-165）。
        #
        # 它自己不起游戏，但它暴露的 `zzz_daily_run` **会真跑** ——
        # 原来标成 `destructive=False, idempotent=True`，
        # 于是任何按 manifest 判断「这个工具安不安全」的调用方
        # 都会以为它无害。
        "destructive": True,
        "idempotent": False,
        "purpose": "MCP 服务器（stdio）：暴露 9 个高层工具给外部 agent —— "
                   "**其中 zzz_daily_run 会真跑，和直接调 CLI 等价**",
        "outputs": [],
        "requires": [],
    },
    "zzz_equip.py": {
        "purpose": "给某个位号装指定的盘",
        "outputs": [],
        "requires": ["game_running"],
        "idempotent": True,
        "destructive": True,
    },
    "od_material_farm.py": {
        "purpose": "刷本（区域巡防/专业挑战室/实战模拟室）",
        "outputs": [],
        "requires": ["game_running", "one_dragon"],
        "idempotent": False,
        "destructive": True,
        "note": "消耗电量",
    },
    "zzz_disc_v2.py": {
        "purpose": "读仓库里所有盘（逐位号 + 滚动采集）",
        "outputs": ["od_test/discs_v2.json"],
        "requires": ["game_running"],
        "idempotent": True,
        "slow": "5-40 分钟",
    },
    # **三个真破坏性工具**（BUG-009）
    #
    # 它们原来走默认值 `destructive=False, idempotent=True`，
    # 而实际都会不可逆地改游戏数据（拆解 / 升级消耗 / 标记弃置）。
    # AGENTS.md 的 destructive 清单当时也漏了它们。
    "run_dismantle.py": {
        "desc": "拆解已弃置驱动盘（不可逆）。不加 --run 只统计数量",
        "destructive": True,
        "idempotent": False,
    },
    "zzz_disc_cycle.py": {
        "desc": "驱动盘一轮：升级 + 判定 + 标记弃置 + 拆解（-recycle 时不可逆）",
        "destructive": True,
        "idempotent": False,
    },
    "zzz_disc_train.py": {
        "desc": "驱动盘训练：真花材料升级（不可逆）",
        "destructive": True,
        "idempotent": False,
    },
    "check_config.py": {
        "purpose": "检查路径/OneDragon OCR/角色配置/飞书",
        "outputs": [],
        "requires": [],
        "idempotent": True,
    },
    "smoke_test.py": {
        "purpose": "全部工具的语法和导入自检",
        "outputs": [],
        "requires": [],
        "idempotent": True,
    },
}

# 输出文件的字段说明（从实际 JSON 读）
SCHEMA = {
    "state/status_<agent>.json": {
        "agent": "str 角色名",
        "main_set": "str 四件套",
        "total": "float 质量分（口径B：存在1+升级N）",
        "blue_total": "int 有效副词条个数（游戏标蓝的数量）",
        "slots": "[{slot:int, set:str, level:int, main:str, "
                 "eff:float, blue:int, main_verdict:good|weak|bad|unknown, "
                 "detail:[str]}]",
    },
    "state/plan.json": {
        "agent": "str",
        "main_set": "str",
        "sec_set": "str",
        "main_count": "int",
        "plan": "[{slot:int, from:str, to:str, eff:float, reason:str}]",
    },
    "state/disc_progress.json": {
        "_type": "list[记录]",
        "记录": "{ts:str, agent:str, 蓝条:int, 质量分:float, "
                "动作:[str], 位号:[{slot,set,eff,blue}]}",
    },
    # ---- 2026-11-29 补（BUG-140）：原来只声明 3 个，代码实际引用 21 种 ----
    "state/agent_elements.json": {"_writer": "zzz_status.py",
                                "<角色名>": "{属性, 等级}"},
    "state/agent_positions.json": {"_writer": "pick_agent.py",
                                  "<角色名>": "int 列表下标"},
    "state/agent_roster.json": {"_writer": "zzz_who.py --scan",
                               "agents": "[str]"},
    "state/characters.local.json": {"_writer": "**人手写**（本地覆盖层，不发布）"},
    "state/core_status_<agent>.json": {"_writer": "zzz_core.py",
                                      "A~F": "str 核心技等级"},
    "state/farm_log.json": {"_writer": "core/farm_log.py", "_schema": 2,
                           "records": "[{date, dungeon, times, ok, source}]"},
    "state/filter_options.json": {"_writer": "filter_terms.py"},
    "state/fingerprints.json": {"_writer": "core/fingerprint.py"},
    "state/guide_agents.json": {"_writer": "zzz_guide_agents.py"},
    "state/guide_stats.json": {"_writer": "zzz_guide_stats.py"},
    "state/inventory.json": {"_writer": "core/inventory.py"},
    "state/material_boss_map.json": {"_writer": "zzz_core.py"},
    "state/material_sources.json": {"_writer": "zzz_gap.py",
        "_note": "farm 那边**判存在再读**（BUG-079）"},
    "state/resource_cache.json": {"_writer": "zzz_resource.py check",
        "_note": "2 小时过期（RESOURCE_CACHE_MAX_AGE）",
        "battery": "int", "mother_discs": "int"},
    "state/run_checkpoint.json": {"_writer": "core/pause.py"},
    "state/skill_status.json": {"_writer": "zzz_skill.py"},
    "state/weekly_farm.json": {"_writer": "core/weekly.py"},
    "state/wengine_<agent>.json": {"_writer": "zzz_wengine.py"},
}

SKIP = {"audit_", "selftest_", "_", "gen_manifest", "cleanup_tools",
        "feishu", "feishu_img",
        "check_42", "check_main_sub", "check_target_28",
        "check_consistency", "check_main_formula"}



def _has_json_arg(src: str) -> bool:
    """源码里有没有真正的 `add_argument("--json"...)` 调用。

    只看 AST —— 注释、docstring、字符串常量里的 `--json` 都不算。
    """
    import ast as _ast
    try:
        tree = _ast.parse(src)
    except SyntaxError:
        return False
    for node in _ast.walk(tree):
        if not isinstance(node, _ast.Call):
            continue
        fn = node.func
        name = getattr(fn, "attr", None) or getattr(fn, "id", None)
        if name != "add_argument":
            continue
        for a in node.args:
            if isinstance(a, _ast.Constant) and a.value == "--json":
                return True
    return False


def scan_tool(p: pathlib.Path) -> dict | None:
    s = p.read_text(encoding="utf-8", errors="replace")
    name = p.stem

    # 从 docstring 拿第一行当说明
    first = ""
    m = re.match(r'"""(.*?)(?:\n|""")', s, re.S)
    if m:
        first = m.group(1).strip().split("。")[0][:80]

    # argparse 参数
    args = []
    for am in re.finditer(r'add_argument\(\s*"([^"]+)"', s):
        flag = am.group(1)
        if not flag.startswith("-"):
            args.append({"pos": flag})
        else:
            args.append({"flag": flag})

    # 有没有 --json
    # **用 AST 找 `add_argument("--json")`，不是搜字符串**（BUG-052）。
    #
    # 原来 `has_json = '"--json"' in s or "'--json'" in s` ——
    # 工具里只要**提到** `--json`（比如注释、docstring、错误提示）
    # 就会被标成「支持 JSON 输出」。
    #
    # 实测后果：`tools.json` 的 `json_output` 字段不可信，
    # 而 AGENTS.md 里那份「只有这 6 个有 --json」的清单**就是手抄的**，
    # 6 个里 5 个是错的 —— 照着调用直接 exit 2。
    #
    # 现在解析 AST，只认真正的 `add_argument("--json"...)`。
    has_json = _has_json_arg(s)

    meta = META.get(p.name, {})

    # 退出码。
    # 默认靠正则扫 `return N`，但间接返回（比如 _map_enter(rc) 映射表里的 7）
    # 扫不出来。所以 META 可以显式覆盖。
    codes = meta.get("exit_codes")
    if not codes:
        # **`return A if ... else B` 里的 B 也要算**（BUG-201）。
        #
        # 原来只有 `re.findall(r"return (\d)\b", s)` ——
        # `zzz_tune.py` 那行 `return 0 if ok else 7` 只抓到 `0`，
        # 于是 `tools.json` 声明 `[0,4,5,6]` 而代码**真的会返 7**。
        #
        # 顺手把 `\d` 改成 `\d+`：`124`（超时）这种多位数原来只取第一位。
        _codes = set()
        for _line in s.splitlines():
            _line = _line.split("#")[0]
            for _m in re.finditer(r"\breturn\s+(\d+)\b", _line):
                _codes.add(int(_m.group(1)))
            # 三元式：`return A if ... else B`
            if " if " in _line and " else " in _line:
                for _m in re.finditer(r"\belse\s+(\d+)\b", _line):
                    _codes.add(int(_m.group(1)))
        codes = sorted(_codes)
    else:
        codes = sorted(set(codes))

    # **用了 `core.cli` 的工具要能返 9**（BUG-060，2026-11-29）。
    #
    # 9 是 `core/cli.py` 里 `SystemExit(EXIT_ARGS)` 抛的 —— 它**不在工具文件里**，
    # 所以上面扫 `return N` 永远扫不到。
    #
    # 实测：**43 个工具**用了 `core.cli`，而 `tools.json` 只有 **2 个**列了 9。
    # 接手的 agent 看清单会以为「这 41 个工具参数写错不会返 9」——
    # 于是把 `EXIT_ARGS` 当成普通失败去重试，而**重试一万次也没用**。
    if "core.cli import" in s or "from core import cli" in s:
        codes = sorted(set(codes) | {9})

    return {
        "name": name,
        "cmd": f"python tools/{p.name}",
        "args": args,
        "json_output": has_json,
        "exit_codes": codes,
        "purpose": meta.get("purpose") or first,
        "outputs": meta.get("outputs", []),
        "requires": meta.get("requires", []),
        "idempotent": meta.get("idempotent", True),
        # **源码自声明 > META 手填**（BUG-206）。
        #
        # 原来只看 `META.get("destructive")` —— 而 META 是手填的，
        # 实测 **7 个会改游戏数据的工具根本没登记**
        # （`zzz_convert` / `zzz_core` / `zzz_level` / `zzz_skill` /
        #  `zzz_skill_target` / `zzz_tune` / `zzz_wengine`），
        # 于是 `tools.json` 说它们「无害」，任何按 manifest 判断
        # 「这个能不能直接跑」的调用方都会照做 —— 而它们会花材料。
        #
        # 现在工具**自己在源码里声明**（`_Parser(destructive=True)`），
        # 那条声明同时让 `--help` 打出「会改游戏数据」的警告，**一举两得**。
        "destructive": (meta.get("destructive")
                        or "destructive=True" in s),
        **({"note": meta["note"]} if meta.get("note") else {}),
        **({"slow": meta["slow"]} if meta.get("slow") else {}),
    }


tools = []
# 扫**发布集**，不是本地目录 ——
# 本地可能有 capture_fp_we.py 这种「有但不发布」的脚本，
# 扫本地会把它登记进 tools.json，别人机器上就悬空了（朋友报的第一个 bug）。
from publish_github import collect as _collect
_rel = {x.as_posix() for x in _collect(BASE)}
_names = sorted(pathlib.Path(x).name for x in _rel
                if x.startswith("tools/") and x.count("/") == 1
                and x.endswith(".py"))
for p in (T / n for n in _names):
    if any(p.stem.startswith(x) for x in SKIP):
        continue
    if p.stem in ("feishu", "feishu_img"):
        continue          # 本机可选，不进发布
    t = scan_tool(p)
    if t and t["purpose"]:
        tools.append(t)

manifest = {
    "schema_version": 1,
    "project": "zzz-host",
    "description": "绝区零角色养成托管：驱动盘判断 / 养成规划 / 电量分配",
    "prerequisites": {
        "one_dragon": {
            "required": True,
            "why": "OCR 和刷本",
            "check": "python tools/check_config.py",
        },
        "game_running": {
            "how": "python tools/zzz_launch.py",
        },
    },
    "quick_check": "python tools/check_config.py && python tools/smoke_test.py",
    "main_entry": {
        "tool": "zzz_daily",
        "cmd": "python tools/zzz_daily.py <agent> --run",
        "note": "产物会花电量和材料。先跑不带 --run 的看计划。",
    },
    "recommended_flow": [
        "python tools/check_config.py",
        "python tools/zzz_launch.py",
        "python tools/zzz_status.py <agent> --json",
        "python tools/zzz_disc_daily.py <agent>",
        "python tools/zzz_daily.py <agent> --run",
    ],
    "state_schema": SCHEMA,
    "exit_code_convention": {
        "0": "成功",
        "1": "一般失败",
        "2": "配置缺失或参数错误",
        "3": "选不中角色",
        "4": "到不了目标界面",
        "5": "等窗口/条件超时",
        "6": "需要人工登录",
        "7": "等进入游戏超时",
        "8": "读不到数据",
    },
    "tools": tools,
}

# **`outputs` 空的，从 `SCHEMA` 的 `_writer` 反推**（BUG-153 的收尾）。
#
# 原来 `outputs` 只在 `META` 里**手填** —— 71 个工具里 **41 个是空的**。
# 而 `SCHEMA` 里**早就**有 `_writer`（哪个工具写哪个文件），
# 那是同一份事实的另一种说法，只是没人把它反着读一遍。
#
# **手填 41 个一定漏，反推不会。** 而且反推出来的和 `state_schema`
# 天然一致 —— 不会出现「工具说它写 A，schema 说 A 是 B 写的」。
_n_filled = 0
for _t in tools:
    if _t.get("outputs"):
        continue
    _nm = _t["cmd"].rsplit("/", 1)[-1]
    _found = [k for k, v in SCHEMA.items()
              if isinstance(v, dict) and _nm in str(v.get("_writer") or "")]
    if _found:
        _t["outputs"] = sorted(_found)
        _n_filled += 1
if _n_filled:
    print(f"  从 state_schema 反推出 outputs：{_n_filled} 个工具")

out = BASE / "tools.json"
_aw.write_json(out, manifest, indent=1)
print(f"已生成 tools.json")
print(f"  工具数：{len(tools)}")
print(f"  有 --json：{sum(1 for t in tools if t['json_output'])}")
print(f"  破坏性：{sum(1 for t in tools if t['destructive'])}")
print(f"  大小：{out.stat().st_size // 1024} KB")
