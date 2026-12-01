# 接管评估与拆分方案

> 2026-12-01 22:54 起的一次独立体检。**HEAD = `fa143a5`**。
> 审计开始时工作树是干净的；进行中发现有**另一个进程**在 23:01:19 往 `tools/core/disc_filter.py` 写了 +60/-22 行的未提交改动（§2.3），之后它退出了。
> 这份文件只回答三件事：**能不能接、怎么拆、删改什么**。
> 每条结论后面跟的证据都可以自己跑一遍复核；没核实的会明写「文档声称」。

---

## 0. 结论

**能接。** 结构是健康的，脏的是账本和验证回路。

| 判断 | 依据 |
|---|---|
| 代码分层方向对 | `tools/*.py`（CLI 24,877 行）→ `tools/core/*`（12,361 行），绝大部分是正向依赖；**反方向只有 7 处**，见 §5.2-4 |
| 静态自检基本是绿的 | 我实测 9 项：7 绿、2 红，**两红都是环境问题不是代码问题**（§1.2） |
| 但「全绿」的含义比文档说的窄 | `audit_ship` 在这一带上根本跑不完；`run_tests` 32 个红是沙箱 EACCES；`TestDocsCountIsHonest` 只查下限，永远不会红（§1.3） |
| 主线跑过，而且跑出了「0」 | `state/disc_progress.json` 8 条真机记录；**佩洛伊斯连跑 6 次，质量分一直是 21.0**；凯撒 12-01 两次 `total=0`（§2.1） |

**卡住的地方不是「难」，是三条（§2）：**

1. **验证回路是人肉的** —— 每次验收都要一个人 + 开着 1920×1080 的游戏窗口；一晚上只够测 1~2 个界面。
2. **昨晚的主攻方向没有出口** —— `core/ui_driver.py`(186 行) 和 `core/disc_filter.py`(607 行) 全仓 **0 处引用**；`set_match_count()`（`:565`）点完不验证就 `return True`。
3. **账本从没回填，已经变成四套互相矛盾的账** —— `AUDIT-BUGS.md` 原件已不存在，`BUG-0xx` 编号在两份文件里含义不同；5 份文档写「执行模式从未真跑过」，而 `state/` 里有 4 天的执行记录。

---

## 1. 我实测到的（可复现，不是文档转述）

### 1.1 自检结果

跑法（沙箱里 pwsh 的管道会被拦，用 `Start-Process` 重定向到文件）：

```powershell
$py = "C:\Users\cicin\.dsh\dsh-runtimes\dsh-primary-runtime\dependencies\python\python.exe"
Start-Process $py -ArgumentList '-u','tools\check_config.py' -WorkingDirectory $PWD -Wait -NoNewWindow -RedirectStandardOutput out.log
```

| 项 | 退出码 | 耗时 | 说明 |
|---|---|---|---|
| `check_config` | **0** | 2.4s | 环境齐全（OneDragon + paths.json 都在） |
| `smoke_test` | **0** | 10.3s | 11 个只读工具冒烟 + `tools.json` 与 **49 个工具**一致 + 各工具 `--help` 参数检查（其中 `gap_analysis` 报 exit=2「数据文件缺失，可接受」被记成通过） |
| `audit_self` | **0** | 1.6s | |
| `audit_lessons` | **0** | 20.7s | |
| `audit_patterns` | **0** | 0.3s | |
| `audit_release` | **0** | 1.6s | 发布集自洽 |
| `audit_stale_frame` | **0** | 0.2s | |
| `run_tests` | **1** | 69.1s | `664 个用例，32 红，1 skip` |
| `audit_ship` | **1** | 0.3s | 崩在 `mkdir` |

### 1.2 那两个红是环境，不是代码

- `run_tests` 的 32 红：**全部是 `PermissionError [Errno 13]`**，路径都在临时目录。
- 我用「TEMP 指向仓内」重跑了一遍，仍然是 32 个 EACCES。继续往下查，根因是：

  ```
  Path.mkdir(mode=0o700)   -> PermissionError      ← tempfile.mkdtemp() 用的就是这个
  Path.mkdir()             -> OK
  ```

  DSH 的文件沙箱不允许「只有本人可访问（0o700）」的目录被写入。`tempfile.mkdtemp()` 恰好用 0o700，于是**所有用 mkdtemp 的用例必红**。
- `audit_ship` 的 1 是完全同一件事（`zzz_ship_*/.github/workflows` 建不出来）。

**推论（重要）**：文档里「八项自检全绿」这句话，在**这个沙箱里永远不可能复现**。
要真正验证，必须在沙箱外的普通终端跑一次 —— 这会是我接手后第一件要做的事（§6-P0）。

### 1.3 「有测试守着」这句话有一半是空的

- `test_core.py` 12,832 行 / 246 个 `Test*` / **661 个 `def test_`**；`test_data.py` 3 个，`test_live.py` 10 个。
- 其中 **397 处**在用 `_code()` / `getsource` / `read_text` 去读源码文本做断言（`assertIn("某个词", src)`）。
- 后果一：**重命名、抽函数、换实现就会红**（挡住重构）。
- 后果二：**真的行为回归它抓不到**（仓里自己做了变异测试：删掉两个真字段、只在注释里加两个词 → 192 个用例零新增失败）。
- 后果三：`TestDocsCountIsHonest` 只数 `test_core.py`，而且带 `+` 就走 `assertGreaterEqual` → **`AGENTS.md` 的「300+」在 674 个用例时照样过**。四份文档把这句当免责声明，那个「守」是空的。

### 1.4 跑测试会动你的真实数据

跑 `run_tests` 期间，这些文件的时间戳都变了（我盯到的）：

```
state/agent_positions.json   23:00:12
state/filter_options.json    23:00:44
state/.game.lock             23:01:20     ← 「驱动游戏」单实例锁
state/farm_log.json          23:01:37
```

**测试没有 state 隔离层** —— 这条在 AGENTS.md / MAINTENANCE.md 里都没有。

### 1.5 更严重的一条：上个会话的残留进程会锁死后面所有工具

我这一轮真正遇到的现场（时间线是硬的）：

```
22:16~22:23   上一个会话在测「套装网格」（4 组现场截图）
23:00:21      run_tests 拉起 zzz_launch.py --help      → 挂住 4 分钟以上
23:01:02      有个进程写出了 state/failures/20261201_230102_套装网格_间隙落点_凯撒
23:01:20      .game.lock = {"pid": 28912, "what": "驱动游戏"}
23:02:06      run_tests 拉起 pick_agent.py --help      → 同样挂住
~23:06        pid 28912 烧了 97.56 秒 CPU 才退出
```

结论：**上一个会话没退干净，留下一个握着 `.game.lock` 的「驱动游戏」进程**；
后面每一次 `Ui.start()` 都在等那把锁，于是 `--help` 也「挂死」。
`.game.lock` 的失效判断只看 **pid 是否存活**（`core/atomic.py:207-274`，1 小时才抢占），
**进程活着但卡住时，没有任何机制能发现**。

这条对「接手」的直接含义：**每次开工前先确认没有残留进程，收工前必须确认它们退了**。

```powershell
Get-CimInstance Win32_Process -Filter "Name='python.exe'" |
    Select-Object ProcessId, @{n='Cmd';e={$_.CommandLine}}
Get-Content state\.game.lock    # 有就先看这个 pid 还活着没
```


---

## 2. 病根（按「修了能解锁多少」排序）

### 2.1 主线跑过，但账是「0」，而且没人复盘

`state/disc_progress.json` 里的真机记录（共 8 条）：

| 时间 | 角色 | 动作 | 质量分 |
|---|---|---|---|
| 11-28 19:35 → 20:50（4 次） | 佩洛伊斯 | 训练/换装/回收/daily | **21.0 四次完全相同** |
| 11-30 20:01 → 20:10（2 次） | 佩洛伊斯 | 训练+换装+回收 / daily | **21.0 两次完全相同** |
| 12-01 08:48 / 08:51（2 次） | 凯撒 | 训练+换装+回收 / daily | **0.0** |

三件必须说清的事：

1. **「执行模式从未真跑过」是假的。** `HANDOFF.md:17`、`COMPLETION.md:96`、`BLOCKED.md:332/396/504` 都这么写，但上面是 4 天的执行记录。
2. **跑完质量分一动不动。** 佩洛伊斯连跑 **6 次**，6 个位号的分数一位小数都没变。这可能是「确实没更好的盘可换」，也可能是「做了但没生效」—— **这个仓现在没有能力区分这两者**。这就是最深的那层「假成功」。
3. **凯撒那两条 `total=0`** 对应 `state/status_凯撒.json` 里 6 个位号全空 —— 要么凯撒真没装盘，要么没读到。没人写过结论。

### 2.2 昨晚的主攻方向没有消费者

| 新代码 | 行数 | 全仓引用 |
|---|---|---|
| `core/ui_driver.py` | 186 | 只有 `disc_filter.py:46` |
| `core/disc_filter.py` | 607（含未提交的 +60） | **0**（除自身） |
| `tools/ui_map/*.json` | 2 页 | 只有 `ui_driver.load_map()` |

`disc_filter.set_match_count()`（`:565`）点完坐标直接 `return True`，不回读。
commit `3bd1ec3` 的标题自己写着「**「符合数量」还没生效**」—— 但它返回 True。
这是本仓花了十几轮清掉的「点完就报成功」，又长回来了一个。

### 2.3 界面测绘：一页一晚上

`tools/ui_map/` 里只有 **2 页**：`装备页.json`(16KB) / `驱动盘筛选面板.json`(6.7KB)。
最后 4 小时的成果在 `state/failures/20261201_2216*~2301*` 的 **5 组**截图里（套装网格：刚打开 / 滚完 / 换落点滚 / 全扫 / 间隙落点）——
**还没落成 `套装网格.json`**。这就是「卡住」的字面位置。

**而且还有一份没提交的改动躺在工作树上**（我审计开始时它是干净的，23:01:19 被另一个进程写进去的）：

```
tools/core/disc_filter.py | +60 -22 | 未提交
```

内容是给 `pick_set()` 加「慢滚着找套装」：`SET_GRID_SPOT = [985, 575]`（行间+列间的空档，落在卡片上滚不动）、
`SET_GRID_BOX`、`_set_names()`、滚到底判据（文本签名不变）、以及「必须点确认筛选」。

**这说明 23:01 那一刻还有别的会话/进程在改这个仓**（它还抢了 `.game.lock`，烧了 97 秒 CPU，见 §1.5）。
现在没有 python 进程了，文件也不再变。**接着做的第一件事就是把它落地或明确丢弃**，否则谁动 `disc_filter.py` 都会撞车。

`ui_driver.py` 的设计是对的（表 + 库分离、用「文本签名不变」判到底、鼠标必须先移到落点）。问题不在设计，在**吞吐**：每页都要真机、要人、要重开面板。

### 2.4 同一份知识写 N 遍（改一处必炸一处）

- **「有效词条」7 处实现**：`core/disc_cfg.py:195` `effective()` / `core/disc_stats.py:191` `is_effective()` / `core/disc_initial.py:169` `count_hits()` / `zzz_disc_train.py:142` `evaluate()` / `zzz_plan.py:64` `eff_of()` / `zzz_disc_cycle.py:80` `mesh()` / `run_dismantle.py:39` `mesh()`（**同名两份**）。
- **工具注册表 5 处**：`cleanup_tools.py` / `gen_tools_doc.py` / `gen_manifest.py` / `audit_all.py:124` / `smoke_test.py:196`。加一个工具要改 5 个地方。
- `R_DETAIL` 裁剪框 3 种值散在 6 个文件。

### 2.5 发布版缺运行时资产（会静默失效）

```
core/vision.py:52      TEMPLATE_DIR = TOOLS.parent / "od_test" / "templates"
core/vision.py:397     if not path.exists(): return None        ← 静默返回 None
.gitignore:14          od_test/                                   ← 整个目录不入库
audit_release.py:253   ("od_test/*", "开发期临时产物")            ← 发布集也排掉它
```

`od_test/templates/` 里是 10 个真实依赖（模板图 + manifest.json）。
**干净克隆 / 发布版里没有它们**，而 `vision.template()` 会一路 `return None`，不报错。
`core/__init__.py:144` 只补建 `state`、`od_test`、`od_test/shots` 三个空目录，不含 `templates`。

### 2.6 静态自检有一部分在自我指涉

`audit_ship.py` / `audit_lessons.py` / `audit_slim.py` / `audit_fresh.py` 至今没有 `argparse`（`--help` 会直接跑全套）。
`audit_wiring.py` / `audit_hardcode.py` 只 print 不判罚（`exit` 0 处）。
`docs/AUDIT-HISTORY.md` 336KB + `docs/MAINTENANCE-HISTORY.md` 297KB 是考古层，有用，但不该在「读什么」的第一顺位。

---

## 3. 拆成 8 块（这就是「能不能拆」的答案）

拆的原则：**按「要不要游戏」和「有没有消费者」切**，不按目录切。
每块都能独立开工，块与块之间只许通过「契约文件」说话。

| 块 | 负责什么 | 文件 | 对外契约 | 离线可测 | 要真机 | 现状 |
|---|---|---|---|---|---|---|
| **B0 账本**（新） | 状态唯一真相 | `STATUS.json` + `scripts/status.py` | `STATUS.json` | ✅ | ❌ | **不存在**，现在有 4 套账 |
| **B1 取证与回放**（新） | 把真机现场变成可回放语料 | `fixtures/` + `core/replay.py` + `tools/replay_check.py` | `fixtures/<页面>/<时刻>/{frame.png,ocr.tsv,meta.json}` | ✅ | 只录制时 | **不存在**（素材已有：50 组 failure + 110 张截图） |
| **B2 判定内核** | 盘该不该留、值几分、缺什么 | `core/disc_*.py` `vocab` `zh` `cost_data` `table` `mission_map` | `od_test/discs_v2.json` 的 6 个位号结构 | ✅ **纯离线** | ❌ | 逻辑在，**7 份实现** |
| **B3 观测底座** | 我在哪个界面、点得中不中 | `core/vision/input/ui/machine/anchors/fingerprint/locate/recovery` + `ui_driver` | `state/fingerprints.json` `state/ui_map/` | 靠 B1 | 改锚点要 | 能用，锚点靠真机调 |
| **B4 界面测绘** | 每页一张表 | `tools/ui_map/*.json` | 同左（schema 固定） | 靠 B1 | **要** | **2 / 约 10 页** |
| **B5 执行器** | 真改游戏数据 | `zzz_equip/wengine/level/skill/core/convert/tune/disc_train/disc_cycle/run_dismantle` | `state/disc_progress.json` | ❌ | **要** | 有闸门，缺「做成没做成」的回读 |
| **B6 编排与报告** | 一轮怎么排、结果记哪 | `zzz_daily/grind/disc_daily/resource/launch` | `state/run_checkpoint.json` `state/farm_log.json` | ❌ | **要** | 主链路，账是 0（§2.1） |
| **B7 交付与卫生** | 发得出去、装得起来 | 发布集 / `tools.json` / 脚本清理 / 文档归并 | `tools.json` | ✅ | ❌ | `templates` 缺（§2.5）、注册表 5 份 |

### 依赖关系（谁挡着谁）

```
B0 账本 ─────────────┐（所有块的「做完了」都要写进它）
B1 回放 ──► B3 观测 ──► B4 测绘 ──┐
                │                  ├──► B6 编排 ──► B5 执行
B2 判定内核 ────┴──────────────────┘
B7 卫生：不依赖任何块，随时可做
```

**B2 和 B0/B1 是「不需要游戏」的那一半，现在全仓的注意力却都在 B4/B5（需要游戏的那一半）。**
把这条拧过来，就是「可以并行」的全部含义。

---

## 4. 排期：先做不需要游戏的那三块

### P0（离线，先做完再碰游戏）

1. **B1 回放设施** —— 最高杠杆。素材已经在硬盘上：`state/failures/` 50 组（含 `frame.png` + `ocr.tsv` + 锚点判定）+ `od_test/` 110 张截图。
   - `core/replay.py`：`ReplayVision(dir)` 读 `ocr.tsv`，实现 `Vision` 的 `items(region)` / `frame()` 子集。
   - `tools/replay_check.py`：对每组现场算 `anchors.describe()`，和 `meta.json` 里记录的「锚点判定」对拍。
   - **验收**：`describe()` 在 50 组现场上的准确率有数字；改锚点后一条命令看涨跌。
   - 意义：**从此改观测层不用开游戏**。这一条不做，后面每次都要人。
2. **B0 账本** —— `STATUS.json` 每条 `{id, 块, 状态(open/fixed/wontfix/needs-machine), 证据(文件:行 或 命令), 核实时间}`。
   - 把 `KNOWN-GAPS.md` / `AUDIT-STATUS.md` / `TODO-LIST.md` 里现存的条目**一次性迁进去并标 `needs-audit`**（不假装它们已核实）。
   - 文档由它生成，不许手改。
3. **B2 判定内核** —— 7 处「有效词条」合一到 `core/disc_cfg.effective()`，其余 6 处改成调用它。
   - 验收：`run_tests` 全绿 + `fixtures` 里的 `discs_v2.json` 打分结果不变（这就是 B1 的第二个用途）。
4. **B7 的清理**（见 §5，可逆，随时可做）。

### P1（要一次真机录制，之后离线）

5. **B4 界面测绘**：先定页面清单（现在没有任何清单），再按页推进。
   - 每次录制 → 落到 `fixtures/<页面>/` → 写 `ui_map/<页面>.json` → `replay_check` 校一遍 → 才算完。
   - 把昨晚那 4 组「套装网格」截图补成 `套装网格.json`（唯一还热着的工作）。
6. **B3 观测底座**：锚点/`describe` 用 B1 的语料回归，不再靠人盯。

### P2（必须真机、串行、有闸门）

7. **B6 编排**：给每一步加「回读确认」（`zzz_equip` 已装/未装、材料前后差、电量前后差），把 §2.1 那个「21.0 → 21.0」变成可解释的日志。
8. **B5 执行器**：只改「有回读」的那几条；拆解类不碰（`run_dismantle` 不可逆）。

---

## 5. 删改清单

### 5.1 删（可逆：先移到 `_archive/`，确认一周后再删）

| 目标 | 体量 | 为什么可以删 | 删前必须确认 |
|---|---|---|---|
| `tools_ext/` | 449 文件 **276.6MB** | 第三方程序（ZZZ_Drive_Optimizer / interception），全仓 **0 处代码引用**；`.gitignore:31` 已排除 | 你手动跑不跑它 |
| `od_test/` 里的历史备份 | 276 个 `*.bak*` + `bak2/bak3/bak4/core_bak/` 331 个 `.py` | 都是历史快照 | `od_test/bak3/capture_fp_we.py` 是**唯一副本**（别处没有），先单独取出 |
| `od_test/*.png` | 110 张 **130.8MB** | 截图产物 | **不要急着删** —— 这是 B1 的语料。先建 manifest，再删重复帧 |
| `backups/` | 17 文件 | `roster.json` 的历史快照 | — |
| 根目录 `roster.json*`（15 个） | 0.13MB | 已被 `zzz_who` 取代，`.gitignore:47` 自己标为「历史残留」 | — |
| `legacy/` | 5 文件 | 0 引用 | — |
| `auto/` `out/` | 3 + 8 文件 | `.gitignore` 标为「历史残留」 | — |
| `__pycache__/` | 7 目录 5MB | 生成物 | — |
| `zzz_host.py` / `od_bridge.py` / `graduate.py` | 52.7 + 28.4 + 17.8KB | 被 `tools/` 取代；两个带 `E:\OneDragon\...` 硬编码 | `od_plugin/agent_growth` 还有没有在用 |

**绝不能删**：`od_test/templates/`（运行时依赖）、`tools/_legacy/`（`gen_tools_doc.py` 会读它）、`state/`（唯一真机样本）、`fixtures` 建成之前的 `od_test/*.png`。

### 5.2 改（按优先级，每条都是「不修就会污染后面」）

| # | 位置 | 问题 | 改法 |
|---|---|---|---|
| 1 | `core/disc_filter.py:565` | `set_match_count()` 不回读就 `return True` | 点完读一次「共 N 张」，和点击前比较；N 没变就返 False |
| 2 | `core/vision.py:52/397` | 模板目录不在发布集，静默 `return None` | 模板移进 `tools/templates/` 并纳入发布集；找不到时**打一次警告**，不要静默 |
| 3 | `core/farm_gap.py:75` | `from zzz_farm_plan import PATROL_BY_SET`（core 依赖一个自称「已归档」的 CLI 脚本） | 把那张表搬进 `core/disc_cfg` 或 `dungeon_data.json` |
| 4 | 7 处「有效词条」 | 同一算法 7 份 | 合一到 `core/disc_cfg.effective()` |
| 5 | `zzz_launch.py:53-57` | 自带一份「游戏安装路径」候选表，和 `core/paths.py:50-60` **重复两份** | 统一走 `core.paths`，否则换安装位置时两处会漂 |
| 6 | `core/game_cfg.py:168` | `ANY_ELEMENT_AGENTS = {"蕾米埃尔"}` 写死角色名 | 违反 `AGENTS.md:99` 的硬规矩；改成 `disc_meta` 里的字段 |
| 7 | 5 处注册表 | 加工具要改 5 个地方 | 全部改读 `tools.json` |
| 8 | `run_tests` | 会写真实 `state/`（§1.4） | 加 `ZZZ_STATE_DIR` 之类的覆盖口，测试一律指到临时目录 |
| 9 | `audit_wiring` / `audit_hardcode` | 只 print 不判罚 | 判据写死后 `exit 1` |
| 10 | `core/atomic.py:207-274` | 单实例锁只看 pid 存活，进程卡住就锁死整天（§1.5 实测） | 锁文件里加「心跳时间」，超过 N 分钟没更新就允许抢占（现在只有 1 小时硬阈值） |

### 5.3 文档：**不要急着删**（这条是硬约束）

`tools/tests/test_core.py` 直接断言下面这些文件的内容和存在性：
`AGENTS.md` / `HANDOFF.md` / `COMPLETION.md` / `STATUS.md` / `FIXED-REPORT.md` / `TOOLS.md` / `DISC_LOOP.md` / `START_HERE.md` / `README.md` / `INSTALL.md` / `MAINTENANCE.md`。
**动它们必须同时改测试**，否则一改就红。

正确做法不是删，是**止住新增 + 建 B0 账本**：
- 新增 `STATUS.json`（机器可读）→ 以后所有「修没修」只认它；
- 给 5 份互相矛盾的旧报告各加一行头：`> 历史快照（截至 2026-11-30），状态以 STATUS.json 为准`；
- 根目录 md 从 20 个降到 8 个（README / START_HERE / AGENTS / TOOLS / MAINTENANCE / INSTALL / HANDOFF / TAKEOVER），其余进 `docs/history/` —— **这一步和改测试一起做，单独做会红**。

### 5.4 不改（别动）

- `tools/_legacy/`（89 个文件，`gen_tools_doc` 的「已归档」段要读）
- `state/`（唯一真机样本）
- `core/atomic.py` 的锁实现（`O_CREAT|O_EXCL` + PID 存活检查 + 1 小时抢占，逻辑是完整的）
- 退出码表（`core/cli.py` + `AGENTS.md`；重排编号会破坏所有调用方）

---

## 6. 验收标准：怎么算「接手成功」

这一轮（P0）做完，下面五条必须同时成立：

1. `python tools/run_tests.py` **在沙箱外的终端**绿，且用例数有出处（不再写「300+」）。
2. `python tools/replay_check.py` 能对 50 组真机现场给出 `describe()` 准确率，改锚点能看涨跌。
3. `STATUS.json` 里每条都有 `证据` 字段；`grep needs-audit` 的数量是「待核实」的真实余量。
4. 「有效词条」在代码里只有 1 处实现（`grep -c "def effective\|def is_effective\|def count_hits\|def eff_of\|def mesh"` = 1）。
5. `_archive/` 移走 ≥ 400MB，且 `python tools/smoke_test.py` 仍然 0。

---

## 7. 我没做 / 没验的（诚实边界）

- **没跑任何会动游戏的命令**（`zzz_status` / `zzz_daily --run` / `zzz_equip` …）。所以「点击落点对不对」「材料真消耗」这类，我一个字都没验。
- **`run_tests` / `audit_ship` 的红是沙箱造成的**，我没有在沙箱外复跑 —— 所以「代码是不是真绿」目前只有静态证据。
- 7 处「有效词条」是不是**故意**分成 7 份（输入口径不同），我只看了函数签名和注释，没逐个比对算法等价性。
- `zzz_daily` 那 6 次「21.0 → 21.0」到底是「无事可做」还是「做了没生效」，**没有结论** —— 这正是 §2.1 要你拍的第一个问题。
- 飞书桥（`tools/feishu*.py`）和 `dsh-plugin/` 我没看，它们不在主链路上。
- **我跑 `run_tests` 时它往 `state/failures/` 写了 3 组测试现场（`*_测试_不存在`）** —— 已确认是我的痕迹，收尾时删掉了。这本身就是 §1.4 那条缺陷的证据。

---

## 8. 我已经落地的两件东西

| 文件 | 是什么 | 状态 |
|---|---|---|
| `TAKEOVER.md` | 这份评估 | 新增，未改任何现有文件 |
| `scripts/housekeep.ps1` | 可逆清理脚本：默认演练，`-Apply` 才把 34 项 / 1132 文件 / **282.77 MB** 移进 `_archive/<时间戳>/` 并留 CSV 清单 | 新增，**还没执行过 -Apply** |

清理脚本刻意不动：`od_test/templates`（运行时依赖）、`tools/_legacy`（`gen_tools_doc` 会读）、`state/`（唯一真机样本）、`od_test/*.png`（B1 的语料原料）、以及 65 个「一看就是垃圾但没规则」的一次性脚本/快照/zip（列出来给人判断）。

**要现在执行吗？**（`./scripts/housekeep.ps1 -Apply`，全部可逆；跑完必做 `python tools/smoke_test.py` 应仍为 0）

