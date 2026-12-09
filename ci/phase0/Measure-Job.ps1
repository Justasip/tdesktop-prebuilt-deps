<#
.SYNOPSIS
  Runs after the build step, even after a failure or timeout. Stops the monitor
  and any leftover build processes, and records the size of this job's outputs
  before and after upstream's own prune step (taken verbatim from the checked-out
  tdesktop win.yml). Optionally packs the pruned output (the would-be release asset).
#>
param(
    [Parameter(Mandatory)] [string] $MetricsDir,
    [string] $Group = '',
    [switch] $Prune,
    [switch] $IncludeLocal,
    [string] $PackPrunedTo = '',
    [string] $BuildRoot = 'C:\TBuild'
)
$ErrorActionPreference = 'Continue'
$PSNativeCommandUseErrorActionPreference = $false

# 1. Stop sampling and anything still compiling (a step timeout may leave the tree running).
New-Item -ItemType File -Force -Path (Join-Path $MetricsDir 'monitor.stop') | Out-Null
Get-Process -Name cl, link, lib, ninja, cmake, msbuild, jom, nmake, cargo, rustc, make, perl -ErrorAction SilentlyContinue | Stop-Process -Force -ErrorAction SilentlyContinue
Start-Sleep -Seconds 12

$du = 'C:\Program Files\Git\usr\bin\du.exe'
function Size-Bytes([string] $p) {
    if (-not (Test-Path -LiteralPath $p)) { return $null }
    $out = & $du -sb $p 2>$null | Select-Object -First 1
    if ($out -match '^(\d+)') { [int64]$Matches[1] } else { $null }
}

$libs = Join-Path $BuildRoot 'Libraries\win64'
$before = Get-Content -Raw (Join-Path $MetricsDir 'toplevel-before.json') -ErrorAction SilentlyContinue | ConvertFrom-Json
$newLibs = @(Get-ChildItem -Force -Name $libs | Where-Object { $before -and $_ -notin $before.libraries -and $_ -ne 'cache_keys' })
$newTp = @(Get-ChildItem -Force -Name (Join-Path $BuildRoot 'ThirdParty') | Where-Object { $before -and $_ -notin $before.thirdparty -and $_ -ne 'cache_keys' })
if ($IncludeLocal -and (Test-Path "$libs\local")) { $newLibs += 'local' }

$sizes = [ordered]@{ group = $Group; libraries = [ordered]@{}; thirdparty = [ordered]@{} }
foreach ($n in $newLibs) { $sizes.libraries[$n] = [ordered]@{ unpruned = Size-Bytes "$libs\$n" } }
foreach ($n in $newTp) { $sizes.thirdparty[$n] = [ordered]@{ unpruned = Size-Bytes "$BuildRoot\ThirdParty\$n" } }
$sizes.libraries_total_unpruned = Size-Bytes $libs
$sizes.thirdparty_total = Size-Bytes "$BuildRoot\ThirdParty"
$sizes.c_free_gb_before_prune = [math]::Round((Get-PSDrive C).Free / 1GB, 3)

# 2. Upstream prune, exactly as its CI runs it.
if ($Prune) {
    $wf = Get-Content "$BuildRoot\tdesktop\.github\workflows\win.yml"
    $line = ($wf | Where-Object { $_ -match 'prune_libraries\.sh' } | Select-Object -First 1)
    $cmd = ($line -replace '^\s*run:\s*', '').Trim()
    $sizes.prune_command = $cmd
    $env:TBUILD = $BuildRoot; $env:REPO_NAME = 'tdesktop'; $env:LibrariesPath = $libs
    $sw = [Diagnostics.Stopwatch]::StartNew()
    & 'C:\Program Files\Git\bin\bash.exe' -c $cmd
    $sizes.prune_exit = $LASTEXITCODE
    $sizes.prune_seconds = [math]::Round($sw.Elapsed.TotalSeconds, 1)
    foreach ($n in $newLibs) { $sizes.libraries[$n].pruned = Size-Bytes "$libs\$n" }
    $sizes.libraries_total_pruned = Size-Bytes $libs
}

# 3. The pruned, per-group archive a release would carry.
if ($PackPrunedTo -and $newLibs) {
    $paths = @($newLibs | ForEach-Object { "Libraries/win64/$_" })
    $paths += 'Libraries/win64/cache_keys'   # a few bytes; keeps every key the group relied on
    & (Join-Path $PSScriptRoot 'Archive.ps1') -Action pack -Archive $PackPrunedTo -Paths $paths `
        -MetricsDir $MetricsDir -Label "pruned-$Group" -BuildRoot $BuildRoot
}

$sizes | ConvertTo-Json -Depth 5 | Set-Content -LiteralPath (Join-Path $MetricsDir 'sizes.json') -Encoding utf8
$sizes | ConvertTo-Json -Depth 5
exit 0
