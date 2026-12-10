<#
.SYNOPSIS
  Builds the planned stages with upstream's unmodified script, one stage at a
  time ("win.bat [skip-release] silent <stage>"), and for each stage:
    - records which files it produced (tools/snapshot.py), for packaging;
    - checks that the cache key prepare.py wrote equals the planner's key;
    - fails a stage that exits 0 but leaves an empty directory.
  A detached Monitor.ps1 samples disk, memory and CPU into samples.csv.
#>
param(
    [Parameter(Mandatory)] [string] $Stages,        # space separated, as in the plan
    [Parameter(Mandatory)] [string] $PlanFile,
    [Parameter(Mandatory)] [string] $MetricsDir,
    [Parameter(Mandatory)] [string] $OwnershipDir,
    [Parameter(Mandatory)] [string] $ToolsDir,      # this repository's tools/
    [ValidateSet('full', 'skip-release')] [string] $Mode = 'full',
    [string] $BuildRoot = 'C:\TBuild'
)
$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $false
$logs = Join-Path $MetricsDir 'logs'
New-Item -ItemType Directory -Force -Path $logs, $OwnershipDir | Out-Null
$events = Join-Path $MetricsDir 'events.jsonl'
$csv = Join-Path $MetricsDir 'samples.csv'
$stop = Join-Path $MetricsDir 'monitor.stop'
$winbat = Join-Path $BuildRoot 'tdesktop\Telegram\build\prepare\win.bat'
$libs = Join-Path $BuildRoot 'Libraries\win64'
$snap = Join-Path $ToolsDir 'snapshot.py'
$plan = Get-Content -Raw $PlanFile | ConvertFrom-Json
$planStage = @{}; foreach ($s in $plan.stages) { $planStage[$s.name] = $s }

function Emit([hashtable] $e) {
    $e.t_utc = (Get-Date).ToUniversalTime().ToString('o')
    Add-Content -LiteralPath $events -Value ($e | ConvertTo-Json -Compress) -Encoding utf8
}
function Free-GB { [math]::Round((Get-PSDrive C).Free / 1GB, 3) }

if (-not (Test-Path $csv)) {
    Start-Process -FilePath 'pwsh' -WindowStyle Hidden -ArgumentList @(
        '-NoProfile', '-File', (Join-Path $PSScriptRoot 'Monitor.ps1'),
        '-OutCsv', $csv, '-StopFile', $stop, '-IntervalSeconds', '10') | Out-Null
}
Emit @{ event = 'job_start'; c_free_gb = (Free-GB) }

# Stages call `powershell -Command ...` (Windows PowerShell 5.1); launched from pwsh 7 it would
# inherit pwsh's PSModulePath and fail Expand-Archive silently (PLAN.md B11).
$ps51Modules = "$env:ProgramFiles\WindowsPowerShell\Modules;$env:SystemRoot\system32\WindowsPowerShell\v1.0\Modules"

$failed = $null
foreach ($stage in ($Stages -split '\s+' | Where-Object { $_ })) {
    $ps = $planStage[$stage]
    if (-not $ps) { throw "stage $stage is not in the plan" }
    $isLib = $ps.location -eq 'Libraries'
    $argList = @(); if ($Mode -eq 'skip-release') { $argList += 'skip-release' }; $argList += @('silent', $stage)
    $log = Join-Path $logs "$stage.log"
    Write-Host "::group::stage $stage"
    if ($isLib) { python $snap take --libs $libs --out "$env:RUNNER_TEMP\snap-before.json"; if ($LASTEXITCODE) { throw 'snapshot failed' } }
    Emit @{ event = 'stage_start'; stage = $stage; c_free_gb = (Free-GB) }
    $sw = [Diagnostics.Stopwatch]::StartNew()
    # SKIP_DUMPSYMS: breakpad's Release commands build dump_syms, which needs ATL, absent for
    # the 14.44 toolset on the runner image. Upstream's own opt-out; not part of the key (B13).
    & cmd.exe /d /c "set `"PSModulePath=$ps51Modules`" && set `"SKIP_DUMPSYMS=1`" && call `"$winbat`" $($argList -join ' ') 2>&1" | Tee-Object -FilePath $log
    $code = $LASTEXITCODE
    $sw.Stop()

    $root = if ($isLib) { $libs } else { Join-Path $BuildRoot 'ThirdParty' }
    $keyFile = Join-Path $root "cache_keys\$stage"
    $key = if (Test-Path $keyFile) { Get-Content -Raw $keyFile } else { $null }
    if ($code -eq 0) {
        if (-not (Get-ChildItem -LiteralPath (Join-Path $root $stage) -Recurse -File -Force -ErrorAction SilentlyContinue | Select-Object -First 1)) {
            Write-Host "::error::stage $stage exited 0 but produced no files"
            $code = 99
        } elseif ($key -ne $ps.key) {
            Write-Host "::error::stage $stage wrote cache key '$key', the plan computed '$($ps.key)'"
            $code = 98
        }
    }
    if ($isLib -and $code -eq 0) {
        python $snap take --libs $libs --out "$env:RUNNER_TEMP\snap-after.json"
        python $snap diff --before "$env:RUNNER_TEMP\snap-before.json" --after "$env:RUNNER_TEMP\snap-after.json" --stage $stage --out (Join-Path $OwnershipDir "$stage.json")
        if ($LASTEXITCODE) { throw 'snapshot diff failed' }
    }
    Emit @{ event = 'stage_end'; stage = $stage; exit_code = $code
            seconds = [math]::Round($sw.Elapsed.TotalSeconds, 1); cache_key = $key; c_free_gb = (Free-GB) }
    Write-Host "::endgroup::"
    Write-Host ("stage {0}: exit {1} in {2:N1} min, C: free {3} GB" -f $stage, $code, $sw.Elapsed.TotalMinutes, (Free-GB))
    if ($code -ne 0) { $failed = $stage; break }
}
Emit @{ event = 'job_end'; failed_stage = $failed; c_free_gb = (Free-GB) }
New-Item -ItemType File -Force -Path $stop | Out-Null
if ($failed) { Write-Host "::error::stage $failed failed"; exit 1 }
