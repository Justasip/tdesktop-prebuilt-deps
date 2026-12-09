<#
.SYNOPSIS
  Reuse check: with ThirdParty and every group's pruned package restored at
  C:\TBuild, run upstream's unmodified "win.bat [mode] silent" (no stage names)
  and record each stage's status. Every stage should report SKIPPING; anything
  else means a package would be recompiled on a consumer machine.

  -Run    runs prepare (bounded by the step timeout) and tees the log.
  -Parse  turns the log into reuse.json (run in an always() step so a timeout
          still produces a result).
#>
param(
    [Parameter(Mandatory)] [string] $MetricsDir,
    [switch] $Run,
    [switch] $Parse,
    [string] $Mode = 'skip-release',
    [string] $BuildRoot = 'C:\TBuild'
)
$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $false
New-Item -ItemType Directory -Force -Path $MetricsDir | Out-Null
$log = Join-Path $MetricsDir 'reuse.log'

if ($Run) {
    $winbat = Join-Path $BuildRoot 'tdesktop\Telegram\build\prepare\win.bat'
    $argList = @(); if ($Mode) { $argList += $Mode }; $argList += 'silent'
    # Same Windows PowerShell module path fix as Invoke-Stages.ps1 (PLAN.md B11).
    $ps51Modules = "$env:ProgramFiles\WindowsPowerShell\Modules;$env:SystemRoot\system32\WindowsPowerShell\v1.0\Modules"
    & cmd.exe /d /c "set `"PSModulePath=$ps51Modules`" && set `"SKIP_DUMPSYMS=1`" && call `"$winbat`" $($argList -join ' ') 2>&1" | Tee-Object -FilePath $log
    "prepare exit code: $LASTEXITCODE" | Tee-Object -FilePath $log -Append
}

if ($Parse) {
    $stages = [System.Collections.Generic.List[object]]::new()
    if (Test-Path $log) {
        foreach ($line in Get-Content $log) {
            # e.g. "[12/39](Libraries/openssl3): SKIPPING" or "...(Libraries/qt_6.12.1#3): NOT FOUND, BUILDING:"
            if ($line -match '^\[(\d+)/(\d+)\]\(([A-Za-z]+)/([^)#]+)(?:#[^)]*)?\): (.*)$') {
                # Copy the groups first: the -match calls below overwrite $Matches.
                $index = [int]$Matches[1]; $total = [int]$Matches[2]
                $location = $Matches[3]; $stage = $Matches[4]; $rest = $Matches[5].TrimEnd()
                $status = if ($rest -match '^SKIPPING') { 'skipped' }
                          elseif ($rest -match '^NOT FOUND') { 'not_found' }
                          elseif ($rest -match '^CHANGED') { 'changed' }
                          elseif ($rest -match '^BUILDING') { 'forced' }
                          elseif ($rest -match 'FAILED') { 'failed' }
                          else { 'other: ' + $rest.Substring(0, [Math]::Min(60, $rest.Length)) }
                $stages.Add([ordered]@{ index = $index; total = $total
                                        location = $location; stage = $stage; status = $status })
            }
        }
    }
    $libs = @($stages | Where-Object location -eq 'Libraries')
    $result = [ordered]@{
        mode = $Mode
        stages_seen = $stages.Count
        stages_total = if ($stages.Count) { $stages[0].total } else { $null }
        libraries_skipped = @($libs | Where-Object status -eq 'skipped').Count
        libraries_not_skipped = @($libs | Where-Object status -ne 'skipped' | ForEach-Object { "$($_.stage)=$($_.status)" })
        thirdparty_not_skipped = @($stages | Where-Object { $_.location -eq 'ThirdParty' -and $_.status -ne 'skipped' } | ForEach-Object { "$($_.stage)=$($_.status)" })
        completed = [bool](Select-String -Path $log -Pattern '^prepare exit code: 0' -Quiet -ErrorAction SilentlyContinue)
        stages = $stages
    }
    $result | ConvertTo-Json -Depth 4 | Set-Content -LiteralPath (Join-Path $MetricsDir 'reuse.json') -Encoding utf8
    $result | Select-Object -Property * -ExcludeProperty stages | ConvertTo-Json -Depth 3
}
