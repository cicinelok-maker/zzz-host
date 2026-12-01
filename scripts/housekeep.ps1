#Requires -Version 7.0
<#
.SYNOPSIS
    zzz-host 卫生清理：把「确认无引用」的历史残留移到 _archive/，默认只演练。

.DESCRIPTION
    安全设计（对齐 AGENTS.md「删之前必须确认」）：
      · 默认演练：只打印会移动什么、多大，不动任何文件。
      · -Apply 才真移动，且是 **移到 _archive/<时间戳>/ 下保留原相对路径**，
        不是删除 —— 反悔就把东西按原路径挪回去。
      · 只认下面几张写死的白名单。**不做通配递归扫描**。
      · 硬保护：od_test/templates、tools/_legacy、state/、tools/、fixtures 一律拒绝。
      · 刻意不动：od_test/*.png（B1 回放语料的原料）。

.EXAMPLE
    ./scripts/housekeep.ps1                 # 演练
    ./scripts/housekeep.ps1 -Apply          # 真移进 _archive/
#>
[CmdletBinding()]
param(
    [switch]$Apply,
    [string]$ArchiveRoot = "_archive"
)

$ErrorActionPreference = "Stop"
$Repo = Split-Path -Parent $PSScriptRoot
Set-Location $Repo

$Protected = @("od_test\templates", "tools\_legacy", "state", "tools", "fixtures", ".git", ".github")

# 目录级目标
$DirTargets = @(
    "tools_ext"   # 第三方程序 276MB，0 处代码引用（只有 publish_github 的忽略表提到）
    "backups"     # roster.json 历史快照
    "legacy"      # 早期入口脚本，0 引用
    "auto"        # .gitignore 已标「历史残留」
    "out"         # .gitignore 已标「历史残留」
)

# 文件级目标（只在仓库根匹配）
$FileTargets = @(
    "roster.json", "roster.json.bak-*", "roster.demo.json", "roster.imported.json",
    "zzz_host.py",   # 旧引擎 52.7KB，含 OneDragon 根目录 硬编码
    "od_bridge.py",  # 旧桥 28.4KB，含 OneDragon 根目录 硬编码
    "graduate.py",   # 旧插件联动 17.8KB，含 OneDragon 根目录 硬编码
    "status.py"
)

$OdTestBackupDirs = @("bak2", "bak3", "bak4", "core_bak")
#: 历史备份的命名花样（实测 261 个）：x.bak / x.py.b.bak / x.py.fu.bak / x.b7 / x.fbak …
$OdTestBakRegex = '\.(bak|bak\d|b\.bak|c\.bak|fbak|b7|b8|b9|py\.bak)$'

function Test-Protected([string]$rel) {
    foreach ($p in $Protected) {
        if ($rel -eq $p -or $rel.StartsWith($p + "\")) { return $true }
    }
    return $false
}

$plan = [System.Collections.Generic.List[object]]::new()

function Add-DirPlan([string]$rel) {
    if (Test-Protected $rel) { Write-Host "  [受保护·跳过] $rel" -ForegroundColor DarkYellow; return }
    $full = Join-Path $Repo $rel
    if (-not (Test-Path -LiteralPath $full)) { return }
    $files = Get-ChildItem -LiteralPath $full -Recurse -File -ErrorAction SilentlyContinue
    $plan.Add([pscustomobject]@{
            Rel     = $rel
            Members = @($files | ForEach-Object { $_.FullName.Substring($Repo.Length + 1) })
            Files   = $files.Count
            MB      = [math]::Round((($files | Measure-Object Length -Sum).Sum) / 1MB, 2)
        })
}

function Add-FilePlan([string]$rel) {
    if (Test-Protected $rel) { return }
    $full = Join-Path $Repo $rel
    if (-not (Test-Path -LiteralPath $full)) { return }
    $plan.Add([pscustomobject]@{
            Rel     = $rel
            Members = @($rel)
            Files   = 1
            MB      = [math]::Round((Get-Item -LiteralPath $full).Length / 1MB, 2)
        })
}

Write-Host "仓库：$Repo" -ForegroundColor Cyan
Write-Host "模式：$(if ($Apply) { 'APPLY（真移动）' } else { '演练（只看不动）' })" -ForegroundColor Cyan
Write-Host ""

Write-Host "① 顶层目录 / 文件" -ForegroundColor Green
foreach ($d in $DirTargets) { Add-DirPlan $d }
foreach ($pat in $FileTargets) {
    Get-ChildItem -LiteralPath $Repo -Filter $pat -File -ErrorAction SilentlyContinue |
        ForEach-Object { Add-FilePlan $_.Name }
}

Write-Host "② od_test 历史备份（templates 与 *.png 不动）" -ForegroundColor Green
foreach ($d in $OdTestBackupDirs) { Add-DirPlan (Join-Path "od_test" $d) }
$bak = Get-ChildItem -LiteralPath (Join-Path $Repo "od_test") -File -ErrorAction SilentlyContinue |
    Where-Object { $_.Name -match $OdTestBakRegex -and -not (Test-Protected ("od_test\" + $_.Name)) }
if ($bak) {
    $plan.Add([pscustomobject]@{
            Rel     = "od_test\*.<bak>（$($bak.Count) 个）"
            Members = @($bak | ForEach-Object { "od_test\" + $_.Name })
            Files   = $bak.Count
            MB      = [math]::Round((($bak | Measure-Object Length -Sum).Sum) / 1MB, 2)
        })
}

Write-Host "③ __pycache__（生成物）" -ForegroundColor Green
Get-ChildItem -LiteralPath $Repo -Directory -Recurse -Filter "__pycache__" -ErrorAction SilentlyContinue |
    Where-Object { -not (Test-Protected $_.FullName.Substring($Repo.Length + 1)) } |
    ForEach-Object { Add-DirPlan $_.FullName.Substring($Repo.Length + 1) }

Write-Host ""
if ($plan.Count -eq 0) { Write-Host "没有可清理项。" -ForegroundColor Yellow; return }

$plan | Select-Object Rel, Files, MB | Format-Table -AutoSize
Write-Host ("合计：{0} 项 / {1} 个文件 / {2} MB" -f `
        $plan.Count, ($plan | Measure-Object Files -Sum).Sum, [math]::Round((($plan | Measure-Object MB -Sum).Sum), 2)) `
    -ForegroundColor Cyan

$png = Get-ChildItem -LiteralPath (Join-Path $Repo "od_test") -Filter *.png -File -Recurse -ErrorAction SilentlyContinue
if ($png) {
    Write-Host ("`n[刻意不动] od_test/*.png：{0} 张 / {1} MB —— B1 回放语料的原料。" -f `
            $png.Count, [math]::Round((($png | Measure-Object Length -Sum).Sum) / 1MB, 1)) -ForegroundColor DarkYellow
}
Write-Host "[刻意不动] od_test/templates（运行时依赖）、tools/_legacy（gen_tools_doc 会读）、state/（唯一真机样本）" -ForegroundColor DarkYellow

# ---- 未归类提醒：让接手的人知道还有哪些「看着像垃圾但没规则」----
$stray = Get-ChildItem -LiteralPath (Join-Path $Repo "od_test") -File -ErrorAction SilentlyContinue |
    Where-Object { $_.Extension -in ".py", ".sb", ".zip" -and $_.Name -notmatch $OdTestBakRegex }
if ($stray) {
    Write-Host ("`n[没动·需人判断] od_test 下 {0} 个一次性脚本/快照/压缩包（含 tools_backup_*.zip 与 *._probe_*.py）" -f $stray.Count) -ForegroundColor DarkYellow
}

if (-not $Apply) {
    Write-Host "`n演练结束。确认无误后加 -Apply 真移动（进 _archive/，可挪回）。" -ForegroundColor Yellow
    return
}

# ---- 真移动 ----
$stamp = Get-Date -Format "yyyyMMdd_HHmmss"
$dest = Join-Path $Repo (Join-Path $ArchiveRoot $stamp)
New-Item -ItemType Directory -Force -Path $dest | Out-Null
$rows = [System.Collections.Generic.List[object]]::new()
$moved = 0

foreach ($p in $plan) {
    foreach ($rel in $p.Members) {
        $src = Join-Path $Repo $rel
        if (-not (Test-Path -LiteralPath $src)) { continue }
        $dst = Join-Path $dest $rel
        New-Item -ItemType Directory -Force -Path (Split-Path -Parent $dst) | Out-Null
        Move-Item -LiteralPath $src -Destination $dst -Force
        $moved++
        $rows.Add([pscustomobject]@{ 原路径 = $rel; 归档到 = Join-Path $ArchiveRoot (Join-Path $stamp $rel) })
    }
}

$mf = Join-Path $dest "_manifest.csv"
$rows | Export-Csv -Path $mf -NoTypeInformation -Encoding utf8
Write-Host "`n已移动 $moved 个文件 -> $dest" -ForegroundColor Green
Write-Host "清单：$mf" -ForegroundColor Green
Write-Host "反悔：把 _archive\$stamp 下按原路径挪回去即可。" -ForegroundColor Yellow
Write-Host "`n下一步必须跑：python tools/smoke_test.py   （应为 exit 0）" -ForegroundColor Cyan
