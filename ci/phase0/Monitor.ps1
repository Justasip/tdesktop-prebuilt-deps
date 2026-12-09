<#
.SYNOPSIS
  Samples system resources to a CSV file until a stop file appears.
  Started detached by Invoke-Stages.ps1; never run on its own in CI.
#>
param(
    [Parameter(Mandatory)] [string] $OutCsv,
    [Parameter(Mandatory)] [string] $StopFile,
    [int] $IntervalSeconds = 10
)

$ErrorActionPreference = 'Continue'
$header = 't_utc,c_free_gb,d_free_gb,mem_used_gb,mem_total_gb,commit_used_gb,commit_limit_gb,pagefile_used_mb,pagefile_peak_mb,cpu_pct,top_proc,top_proc_ws_gb,compiler_procs'
Set-Content -LiteralPath $OutCsv -Value $header -Encoding utf8

function Free-GB([string] $drive) {
    $d = Get-CimInstance Win32_LogicalDisk -Filter "DeviceID='$drive'" -ErrorAction SilentlyContinue
    if ($d) { [math]::Round($d.FreeSpace / 1GB, 3) } else { $null }
}

while (-not (Test-Path -LiteralPath $StopFile)) {
    try {
        $os = Get-CimInstance Win32_OperatingSystem
        $memTotal = $os.TotalVisibleMemorySize / 1MB          # KB -> GB
        $memUsed = ($os.TotalVisibleMemorySize - $os.FreePhysicalMemory) / 1MB
        $commitLimit = $os.TotalVirtualMemorySize / 1MB
        $commitUsed = ($os.TotalVirtualMemorySize - $os.FreeVirtualMemory) / 1MB
        $pf = Get-CimInstance Win32_PageFileUsage -ErrorAction SilentlyContinue
        $pfUsed = ($pf | Measure-Object -Property CurrentUsage -Sum).Sum
        $pfPeak = ($pf | Measure-Object -Property PeakUsage -Sum).Sum
        $cpu = (Get-CimInstance Win32_Processor | Measure-Object -Property LoadPercentage -Average).Average
        $procs = Get-Process -ErrorAction SilentlyContinue
        $top = $procs | Sort-Object WorkingSet64 -Descending | Select-Object -First 1
        $compilers = @($procs | Where-Object { $_.ProcessName -in @('cl', 'link', 'lib', 'rustc', 'ml64', 'nasm', 'clang-cl') }).Count
        $inv = [System.Globalization.CultureInfo]::InvariantCulture
        $fields = @(
            (Get-Date).ToUniversalTime().ToString('o'), (Free-GB 'C:'), (Free-GB 'D:'),
            [math]::Round($memUsed, 3), [math]::Round($memTotal, 3),
            [math]::Round($commitUsed, 3), [math]::Round($commitLimit, 3),
            $pfUsed, $pfPeak, $cpu, $top.ProcessName,
            [math]::Round($top.WorkingSet64 / 1GB, 3), $compilers
        ) | ForEach-Object { if ($_ -is [IFormattable]) { $_.ToString($null, $inv) } else { "$_" } }
        Add-Content -LiteralPath $OutCsv -Value ($fields -join ',') -Encoding utf8
    } catch {
        Add-Content -LiteralPath "$OutCsv.err" -Value $_.ToString()
    }
    Start-Sleep -Seconds $IntervalSeconds
}
