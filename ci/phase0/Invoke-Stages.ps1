<#
.SYNOPSIS
  Builds upstream prepare.py stages one at a time ("win.bat [mode] silent <stage>")
  so each stage gets its own wall time and resource window, while a detached
  Monitor.ps1 samples disk, memory and CPU.

  Events are appended to events.jsonl as they happen, so Measure-Job.ps1 can
  still report a stage that was killed by the step timeout.
#>
param(
    [Parameter(Mandatory)] [string] $Stages,       # space separated; 'qt' -> qt_<QT>
    [Parameter(Mandatory)] [string] $MetricsDir,
    [string] $Mode = 'skip-release',               # '' for Debug+Release
    [string] $QtVersion = $env:QT_VERSION,
    [string] $BuildRoot = 'C:\TBuild'
)
$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $false
$logs = Join-Path $MetricsDir 'logs'
New-Item -ItemType Directory -Force -Path $logs | Out-Null
$events = Join-Path $MetricsDir 'events.jsonl'
$csv = Join-Path $MetricsDir 'samples.csv'
$stop = Join-Path $MetricsDir 'monitor.stop'
$winbat = Join-Path $BuildRoot 'tdesktop\Telegram\build\prepare\win.bat'

function Emit([hashtable] $e) {
    $e.t_utc = (Get-Date).ToUniversalTime().ToString('o')
    Add-Content -LiteralPath $events -Value ($e | ConvertTo-Json -Compress) -Encoding utf8
}
function Free-GB { [math]::Round((Get-PSDrive C).Free / 1GB, 3) }

# Toolchain facts for the manifest of this measurement.
$tool = [ordered]@{
    vc_tools_version = $env:VCToolsVersion
    windows_sdk_version = $env:WindowsSDKVersion
    vs_install_dir = $env:VSINSTALLDIR
    python = (python -V 2>&1 | Out-String).Trim()
    cmake = ((cmake --version | Select-Object -First 1) | Out-String).Trim()
    git = (git --version | Out-String).Trim()
    cl = ((cmd /d /c 'cl 2>&1' | Select-Object -First 1) | Out-String).Trim()
    mode = $Mode
    qt = $QtVersion
}
$tool | ConvertTo-Json | Set-Content -LiteralPath (Join-Path $MetricsDir 'toolchain.json') -Encoding utf8
$tool | ConvertTo-Json

if (-not (Test-Path $csv)) {
    Start-Process -FilePath 'pwsh' -WindowStyle Hidden -ArgumentList @(
        '-NoProfile', '-File', (Join-Path $PSScriptRoot 'Monitor.ps1'),
        '-OutCsv', $csv, '-StopFile', $stop, '-IntervalSeconds', '10') | Out-Null
}
Emit @{ event = 'job_start'; c_free_gb = (Free-GB) }
# Top-level entries present before building; Measure-Job.ps1 treats the rest as this job's output.
$top = [ordered]@{
    libraries = @(Get-ChildItem -Force -Name "$BuildRoot\Libraries\win64")
    thirdparty = @(Get-ChildItem -Force -Name "$BuildRoot\ThirdParty")
}
$top | ConvertTo-Json | Set-Content -LiteralPath (Join-Path $MetricsDir 'toplevel-before.json') -Encoding utf8

$failed = $null
foreach ($s in ($Stages -split '\s+' | Where-Object { $_ })) {
    $stage = if ($s -eq 'qt') { "qt_$QtVersion" } else { $s }
    $argList = @(); if ($Mode) { $argList += $Mode }; $argList += @('silent', $stage)
    $log = Join-Path $logs "$stage.log"
    Write-Host "::group::stage $stage"
    Emit @{ event = 'stage_start'; stage = $stage; c_free_gb = (Free-GB) }
    $sw = [Diagnostics.Stopwatch]::StartNew()
    # Stages call `powershell -Command ...` (Windows PowerShell 5.1). Launched from pwsh 7 it
    # would inherit pwsh's PSModulePath, load pwsh's Microsoft.PowerShell.Archive and fail
    # Expand-Archive without a non-zero exit code (seen: empty ThirdParty\jom). Upstream CI
    # runs from cmd, where this cannot happen, so give the child the 5.1 default.
    $ps51Modules = "$env:ProgramFiles\WindowsPowerShell\Modules;$env:SystemRoot\system32\WindowsPowerShell\v1.0\Modules"
    # breakpad's Release commands build dump_syms, which needs ATL (absent for
    # the 14.44 toolset on the runner image). Upstream's own opt-out; the
    # variable's value is not part of the stage cache key. See PLAN.md B13.
    & cmd.exe /d /c "set `"PSModulePath=$ps51Modules`" && set `"SKIP_DUMPSYMS=1`" && call `"$winbat`" $($argList -join ' ') 2>&1" | Tee-Object -FilePath $log
    $code = $LASTEXITCODE
    $sw.Stop()

    $key = $null; $dir = $null
    foreach ($loc in @("$BuildRoot\Libraries\win64", "$BuildRoot\ThirdParty")) {
        if (Test-Path "$loc\cache_keys\$stage") {
            $key = (Get-Content -Raw "$loc\cache_keys\$stage").Trim(); $dir = "$loc\$stage"
        }
    }
    # prepare.py trusts exit codes; a step that fails quietly leaves an empty stage directory.
    if ($code -eq 0 -and $dir -and -not (Get-ChildItem -LiteralPath $dir -Recurse -File -Force -ErrorAction SilentlyContinue | Select-Object -First 1)) {
        Write-Host "::error::stage $stage exited 0 but produced no files in $dir"
        $code = 99
    }
    Emit @{ event = 'stage_end'; stage = $stage; exit_code = $code
            seconds = [math]::Round($sw.Elapsed.TotalSeconds, 1)
            cache_key = $key; stage_dir = $dir; c_free_gb = (Free-GB) }
    Write-Host "::endgroup::"
    Write-Host ("stage {0}: exit {1} in {2:N1} min, C: free {3} GB" -f $stage, $code, $sw.Elapsed.TotalMinutes, (Free-GB))
    if ($code -ne 0) { $failed = $stage; break }
}
Emit @{ event = 'job_end'; failed_stage = $failed; c_free_gb = (Free-GB) }
if ($failed) { Write-Host "::error::stage $failed failed"; exit 1 }
