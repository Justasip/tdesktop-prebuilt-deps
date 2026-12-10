<#
.SYNOPSIS
  Packs or unpacks paths relative to the build root with Windows' built-in
  bsdtar, preferring zstd and falling back to gzip. Records timing and size
  to archives.jsonl in the metrics directory.
#>
param(
    [Parameter(Mandatory)] [ValidateSet('pack', 'unpack')] [string] $Action,
    [Parameter(Mandatory)] [string] $Archive,       # without extension when packing
    [Parameter(Mandatory)] [string] $MetricsDir,
    [string[]] $Paths = @(),
    [string] $Label = '',
    [string] $BuildRoot = 'C:\TBuild'
)
$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $false
$tar = Join-Path $env:SystemRoot 'System32\tar.exe'

function Test-Zstd {
    $d = Join-Path $env:RUNNER_TEMP "zstd-probe-$PID"
    New-Item -ItemType Directory -Force -Path $d | Out-Null
    Set-Content -LiteralPath "$d\f.txt" -Value 'probe'
    & $tar --zstd -cf "$d\p.tar.zst" -C $d f.txt 2>$null
    $ok = ($LASTEXITCODE -eq 0)
    if ($ok) { & $tar -tf "$d\p.tar.zst" 2>$null | Out-Null; $ok = ($LASTEXITCODE -eq 0) }
    Remove-Item -Recurse -Force $d
    return $ok
}

$sw = [Diagnostics.Stopwatch]::StartNew()
if ($Action -eq 'pack') {
    $zstd = Test-Zstd
    $flag = if ($zstd) { '--zstd' } else { '-z' }
    $file = $Archive + $(if ($zstd) { '.tar.zst' } else { '.tar.gz' })
    $existing = @($Paths | Where-Object { Test-Path (Join-Path $BuildRoot $_) })
    if (-not $existing) { throw "nothing to pack for $Label" }
    & $tar $flag -cf $file -C $BuildRoot --exclude .git @existing
    if ($LASTEXITCODE) { throw "tar pack failed ($LASTEXITCODE)" }
    $format = $flag
} else {
    $file = $Archive
    & $tar -xf $file -C $BuildRoot
    if ($LASTEXITCODE) { throw "tar unpack failed ($LASTEXITCODE)" }
    $format = [IO.Path]::GetExtension($file)
}
$sw.Stop()
$size = (Get-Item -LiteralPath $file).Length
$rec = [ordered]@{
    action = $Action; label = $Label; file = (Split-Path -Leaf $file); format = $format
    bytes = $size; seconds = [math]::Round($sw.Elapsed.TotalSeconds, 1); paths = $Paths
}
Add-Content -LiteralPath (Join-Path $MetricsDir 'archives.jsonl') -Value ($rec | ConvertTo-Json -Compress) -Encoding utf8
Write-Host ("{0} {1}: {2:N2} GiB in {3:N1} min ({4})" -f $Action, (Split-Path -Leaf $file), ($size / 1GB), $sw.Elapsed.TotalMinutes, $format)
if ($Action -eq 'pack' -and $env:GITHUB_OUTPUT) { "file=$file" >> $env:GITHUB_OUTPUT }
