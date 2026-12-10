<#
.SYNOPSIS
  Smoke test of the tdesktop build: the executables exist and import only
  DLLs that Windows itself provides (everything else must be linked statically).
#>
param(
    [Parameter(Mandatory)] [string] $OutDir,      # ...\out\Debug
    [Parameter(Mandatory)] [string] $LogDir
)
$ErrorActionPreference = 'Stop'
New-Item -ItemType Directory -Force -Path $LogDir | Out-Null
$sys = Join-Path $env:SystemRoot 'System32'
$report = [ordered]@{}
$bad = @()
foreach ($exe in 'Telegram.exe', 'Updater.exe') {
    $path = Join-Path $OutDir $exe
    if (-not (Test-Path -LiteralPath $path)) { throw "$exe was not built" }
    $deps = @(& dumpbin.exe /nologo /dependents $path | ForEach-Object { $_.Trim() } | Where-Object { $_ -match '^[\w.\-]+\.dll$' })
    if ($LASTEXITCODE) { throw "dumpbin failed on $exe" }
    $foreign = @($deps | Where-Object { $_ -notmatch '^(api|ext)-ms-' -and -not (Test-Path -LiteralPath (Join-Path $sys $_)) })
    $report[$exe] = [ordered]@{ size = (Get-Item -LiteralPath $path).Length; dependents = $deps; not_from_windows = $foreign }
    $bad += $foreign | ForEach-Object { "$exe -> $_" }
    Write-Host ("{0}: {1:N1} MiB, imports {2}" -f $exe, ((Get-Item -LiteralPath $path).Length / 1MB), ($deps -join ', '))
}
$report | ConvertTo-Json -Depth 4 | Set-Content -LiteralPath (Join-Path $LogDir 'binary.json') -Encoding utf8
if ($bad) { throw "imports not provided by Windows: $($bad -join '; ')" }
