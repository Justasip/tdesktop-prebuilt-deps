<#
.SYNOPSIS
  Writes toolchain.json: the compiler environment a package is built with.
  Run inside the x64 Native Tools environment (msvc-dev-cmd, toolset 14.44).
  vc_tools_version, windows_sdk, cmake and python form the toolchain
  fingerprint that tools/plan.py hashes into every package ID. With
  -Expect, fails if they differ from an earlier toolchain.json (the plan's),
  so one run never mixes runner images.
#>
param(
    [Parameter(Mandatory)] [string] $Out,
    [string] $Expect = ''
)
$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $false
if ($env:Platform -ne 'x64' -or -not $env:VCToolsVersion) { throw 'Not in an x64 Native Tools environment.' }

$t = [ordered]@{
    vc_tools_version = $env:VCToolsVersion.Trim()
    windows_sdk      = $env:WindowsSDKVersion.Trim().TrimEnd('\')
    cmake            = ((cmake --version | Select-Object -First 1) | Out-String).Trim()
    python           = ((python -V 2>&1) | Out-String).Trim()
    cl_version       = ((cmd /d /c 'cl 2>&1' | Select-Object -First 1) | Out-String).Trim()
    git              = ((git --version) | Out-String).Trim()
    vs_install_dir   = $env:VSINSTALLDIR
    runner_image     = "$env:ImageOS/$env:ImageVersion"
}
if (-not $t.vc_tools_version.StartsWith('14.44.')) { throw "MSVC toolset is $($t.vc_tools_version), upstream requires 14.44" }
$t | ConvertTo-Json | Set-Content -LiteralPath $Out -Encoding utf8
$t | ConvertTo-Json

if ($Expect) {
    $e = Get-Content -Raw $Expect | ConvertFrom-Json
    $diff = @(foreach ($k in 'vc_tools_version', 'windows_sdk', 'cmake', 'python') {
        if ($e.$k -ne $t[$k]) { "$k`: plan '$($e.$k)', here '$($t[$k])'" }
    })
    if ($diff) { throw "Toolchain differs from the plan's:`n" + ($diff -join "`n") }
}
