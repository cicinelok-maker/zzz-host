# 维护手册（精简版）

> **完整原文在 [docs/MAINTENANCE-HISTORY.md](docs/MAINTENANCE-HISTORY.md)**（7924 行 / 290 KB）。
> 这份只留「怎么改 + 改完验什么」；要查**某个改动当时的来龙去脉**，去那份里搜。

---

## 改了东西之后必须跑什么

```bash
python tools/run_tests.py            # 单元测试（不碰游戏，干净机器也能全绿）
python tools/smoke_test.py           # 全部工具的语法 + 导入
python tools/audit_self.py           # 项目自己的规矩
python tools/audit_lessons.py        # 历史教训体检
python tools/audit_patterns.py       # 历史 bug 模式
python tools/audit_release.py        # 发布集自洽
python tools/audit_ship.py           # 终极验证（复制到临时目录完整跑）
python tools/audit_stale_frame.py    # 读旧帧
python tools/gen_manifest.py         # 改了参数/退出码就重生成 tools.json
```

**全绿才算改完。** push 之后 CI（`.github/workflows/test.yml`）会再跑一遍。

## 改了「行为」→ 必须同步改测试

**测试是结论的快照。** 改了结论、测试还停在旧结论上，它就从
「这个 bug 的防护」变成「这个 bug 的阻碍」。

判断标准：这条断言写的是「**我实测过的事实**」还是「**当前实现的样子**」？

- 前者（`主菜单上单按 ESC 有效`）→ 事实变了就改测试，并在注释里写清
  「什么时候、为什么变的」
- 后者（`assertIn("ok, out = run(", src)`）→ 改成验证**行为**；
  只保留「守卫存在性」的粗检查，且不要新增（`TestSubstringAssertionRatchet` 会拦）

## 加了新东西之后

| 加了什么 | 还要做什么 |
|---|---|
| 新工具（`tools/xxx.py`） | 跑 `gen_manifest.py`；`--help` 里不能有 `**`（`TestHelpTextHasNoMarkdown`） |
| 新 `core/` 模块 | `TOOLS.md` 里的「核心库（N 个）」要跟着改（`test_core_module_count` 会拦） |
| 新审计/自检步骤 | **`test.yml` 和 `release.yml` 两边都要加**（`TestWorkflowsStayInSync` 会拦） |
| 新角色 | `disc_meta.json` 的 `角色` 下加一段；跑一次 `zzz_status` |
| 新套装 | 必须有角色用它（`TestEverySetIsCovered` 会拦） |
| 新数据段（`*.json` 顶层键） | 要有消费者，否则 `TestNoDeadTopLevelSections` 会拦 |

## 需要游戏才能验的

`python -m unittest tools.tests.test_live -v`
—— 10 条，5 秒。**发版前手动跑一次。**

（这个文件**故意不进 `run_tests`**：`run_tests` 的契约是「不碰游戏」。
`TestRunTestsDoesNotTouchTheGame` 钉着这条。）

## 出问题时的现场

失败现场会自动存到 `state/failures/<时间>_<标签>_<对象>/`：
`frame.png`（截图）+ `ocr.tsv`（所有 OCR 框）+ `meta.json`（状态 + 调用栈）。
只留最近 50 组。

**查不到原因时先看这个目录** —— 比翻日志有用得多。

```bash
python tools/zzz_guide_disc.py --check-drift 5   # 抽 5 个角色，查数据有没有漂移
```
