<#
.SYNOPSIS
  Runs upstream's win.bat (silent) after the installer and asserts that every
  Libraries stage of the profile manifest prints SKIPPING. ThirdParty stages
  (tools, never shipped) may build. Stops win.bat at the first Libraries stage
  that would build, instead of letting it compile for an hour.
#>
param(
    [Parameter(Mandatory)] [string] $Manifest,
    [Parameter(Mandatory)] [string] $LogDir,
    [string] $BuildRoot = 'C:\TBuild'
)
$ErrorActionPreference = 'Stop'
New-Item -ItemType Directory -Force -Path $LogDir | Out-Null
$m = Get-Content -LiteralPath $Manifest -Raw | ConvertFrom-Json
$expected = @($m.stages | ForEach-Object name)
$winbat = Join-Path $BuildRoot 'tdesktop\Telegram\build\prepare\win.bat'
$argList = @(); if ($m.mode -eq 'skip-release') { $argList += 'skip-release' }; $argList += 'silent'

# Same environment as the builder: Windows PowerShell 5.1 modules for the
# stages' `powershell -Command` calls (B11); SKIP_DUMPSYMS (B13).
$ps51Modules = "$env:ProgramFiles\WindowsPowerShell\Modules;$env:SystemRoot\system32\WindowsPowerShell\v1.0\Modules"
$psi = New-Object Diagnostics.ProcessStartInfo
$psi.FileName = "$env:SystemRoot\System32\cmd.exe"
$psi.Arguments = "/d /c `"set `"PSModulePath=$ps51Modules`" && set SKIP_DUMPSYMS=1 && set PYTHONUNBUFFERED=1 && call `"$winbat`" $($argList -join ' ') 2>&1`""
$psi.UseShellExecute = $false
$psi.RedirectStandardOutput = $true
$psi.WorkingDirectory = Split-Path $winbat

$log = [IO.StreamWriter]::new((Join-Path $LogDir 'win.bat.log'))
$status = [ordered]@{}
$violation = $null
$rx = '^\[(\d+)/(\d+)\]\((ThirdParty|Libraries)/([^)#]+)(?:#[^)]*)?\): (.*)$'
$sw = [Diagnostics.Stopwatch]::StartNew()
$p = [Diagnostics.Process]::Start($psi)
while ($null -ne ($line = $p.StandardOutput.ReadLine())) {
    $log.WriteLine($line); Write-Host $line
    if ($line -match $rx) {
        $loc = $Matches[3]; $name = $Matches[4]; $rest = $Matches[5]
        $status["$loc/$name"] = $rest
        if ($loc -eq 'Libraries' -and $rest -notmatch '^SKIPPING') {
            $violation = "Libraries/$name -> $rest"
            & taskkill.exe /T /F /PID $p.Id | Out-Null
            break
        }
    }
}
$p.WaitForExit()
$log.Dispose()
$exit = $p.ExitCode

$libs = @($status.Keys | Where-Object { $_ -like 'Libraries/*' })
$skipped = @($libs | Where-Object { $status[$_] -match '^SKIPPING' } | ForEach-Object { $_.Substring(10) })
$missing = @($expected | Where-Object { $skipped -notcontains $_ })
$result = [ordered]@{
    seconds = [math]::Round($sw.Elapsed.TotalSeconds)
    exit_code = $exit
    violation = $violation
    libraries_skipped = $skipped.Count
    libraries_expected = $expected.Count
    missing = $missing
    stages = $status
}
$result | ConvertTo-Json -Depth 4 | Set-Content -LiteralPath (Join-Path $LogDir 'skip-check.json') -Encoding utf8

if ($env:GITHUB_STEP_SUMMARY) {
    $lines = @('### prepare.py after install', '', '| Stage | Result |', '|---|---|')
    foreach ($k in $status.Keys) { $lines += "| $k | $($status[$k]) |" }
    $lines += ''; $lines += "Libraries SKIPPING: $($skipped.Count)/$($expected.Count)"
    $lines | Add-Content -LiteralPath $env:GITHUB_STEP_SUMMARY -Encoding utf8
}

if ($violation) { throw "a packaged stage would be rebuilt: $violation" }
if ($exit) { throw "win.bat exited with $exit" }
if ($missing) { throw "no SKIPPING line for: $($missing -join ', ')" }
Write-Host "all $($expected.Count) Libraries stages SKIPPING ($($result.seconds) s)"
