<#
.SYNOPSIS
    Installs prebuilt Telegram Desktop dependencies (Windows x64) into
    C:\TBuild\Libraries\win64, so that upstream's unmodified prepare.py
    (win.bat) reports SKIPPING for every packaged stage.

.DESCRIPTION
    Windows PowerShell 5.1 or PowerShell 7+. Nothing downloaded is executed.
    All checks run before anything is changed; every file is verified against
    the profile manifest (SHA-256 of each part and of each joined archive).

    Sources of the profile manifest, in order of precedence:
      -ManifestPath   a local manifest.json
      -ManifestUrl    any URL
      -Profile        a profile release tag, e.g. win64/upstream/full/0daf093773c0
      (none)          the latest profile release of -Repository

    Packages come from -Offline <dir> if given, otherwise from the releases of
    the repository that built the manifest. Draft releases (not yet published)
    need -Token (or GITHUB_TOKEN / GH_TOKEN) with push access to that repository.

    -VerifyAttestation also checks, with the GitHub CLI (gh, logged in), that
    manifest.json carries a build provenance attestation from the release
    workflow of -Repository. The manifest pins the SHA-256 of every part, so
    this covers every downloaded file.

.EXAMPLE
    .\Install-TDesktopDeps.ps1
.EXAMPLE
    .\Install-TDesktopDeps.ps1 -Profile win64/upstream/full/0daf093773c0 -WhatIf
.EXAMPLE
    .\Install-TDesktopDeps.ps1 -ManifestPath .\pkgs\manifest.json -Offline .\pkgs
.EXAMPLE
    .\Install-TDesktopDeps.ps1 -VerifyAttestation
#>
[CmdletBinding(SupportsShouldProcess)]
param(
    [string]   $ManifestPath,
    [string]   $ManifestUrl,
    [string]   $Profile,
    [string]   $Repository = 'Justasip/tdesktop-prebuilt-deps',
    [string]   $BuildRoot = 'C:\TBuild',
    [string]   $Offline,
    [string[]] $Stage,
    [string]   $Token,
    [switch]   $Force,          # replace stages installed with other keys; accept a different prepare.py
    [switch]   $KeepDownloads,
    [switch]   $VerifyAttestation
)

$ErrorActionPreference = 'Stop'
Set-StrictMode -Version 2.0
$ProgressPreference = 'SilentlyContinue'
[Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor [Net.SecurityProtocolType]::Tls12

$script:Warnings = New-Object System.Collections.Generic.List[string]
function Info([string] $m) { Write-Host "[deps] $m" }
function Warn([string] $m) { $script:Warnings.Add($m); Write-Warning $m }
function Fail([string] $m) { throw "[deps] $m" }

function Sha256([string] $path) { (Get-FileHash -LiteralPath $path -Algorithm SHA256).Hash.ToLowerInvariant() }

if (-not $Token) { $Token = $env:GITHUB_TOKEN }
if (-not $Token) { $Token = $env:GH_TOKEN }

$curl = Join-Path $env:WINDIR 'System32\curl.exe'
$tar = Join-Path $env:WINDIR 'System32\tar.exe'

function Get-Url([string] $url, [string] $dest, [hashtable] $headers = @{}) {
    # curl.exe resumes partial downloads (-C -) and drops Authorization on
    # redirects to other hosts (signed storage URLs).
    $cargs = @('-fL', '--retry', '5', '--retry-delay', '5', '-sS', '-C', '-', '-o', $dest)
    foreach ($k in $headers.Keys) { $cargs += @('-H', "${k}: $($headers[$k])") }
    $cargs += $url
    & $curl @cargs
    if ($LASTEXITCODE -eq 33) {   # server refused the resume range: start over
        Remove-Item -LiteralPath $dest -Force -ErrorAction SilentlyContinue
        & $curl ($cargs | Where-Object { $_ -ne '-C' -and $_ -ne '-' })
    }
    if ($LASTEXITCODE) { Fail "download failed ($LASTEXITCODE): $url" }
}

# ---------------------------------------------------------------- environment
if ($env:OS -ne 'Windows_NT' -or -not [Environment]::Is64BitOperatingSystem) { Fail 'Windows x64 is required.' }
foreach ($t in @($curl, $tar)) { if (-not (Test-Path -LiteralPath $t)) { Fail "$t is missing (Windows 10 1803 or later ships it)." } }

$BuildRoot = [IO.Path]::GetFullPath($BuildRoot).TrimEnd('\')
$work = Join-Path $env:TEMP ('tdesktop-deps-' + [Guid]::NewGuid().ToString('N').Substring(0, 8))
New-Item -ItemType Directory -Force -Path $work | Out-Null

# ---------------------------------------------------------------- manifest
$sumPath = $null
if ($ManifestPath) {
    $mPath = (Resolve-Path -LiteralPath $ManifestPath).Path
    if (Test-Path -LiteralPath "$mPath.sha256") { $sumPath = "$mPath.sha256" }
} else {
    if (-not $ManifestUrl) {
        $ManifestUrl = if ($Profile) { "https://github.com/$Repository/releases/download/$Profile/manifest.json" }
                       else { "https://github.com/$Repository/releases/latest/download/manifest.json" }
    }
    $mPath = Join-Path $work 'manifest.json'
    Info "manifest: $ManifestUrl"
    Get-Url $ManifestUrl $mPath
    try { Get-Url "$ManifestUrl.sha256" "$mPath.sha256"; $sumPath = "$mPath.sha256" } catch { }
}
if ($sumPath) {
    $want = ((Get-Content -LiteralPath $sumPath -Raw).Trim() -split '\s+')[0].ToLowerInvariant()
    if ((Sha256 $mPath) -ne $want) { Fail 'manifest.json does not match manifest.json.sha256.' }
    Info 'manifest checksum ok'
} else {
    Warn 'no manifest.json.sha256 next to the manifest; its checksum was not verified.'
}
if ($VerifyAttestation) {
    # Against -Repository, not the repository the manifest names: the manifest
    # is not trusted until this passes.
    $gh = Get-Command gh -ErrorAction SilentlyContinue
    if (-not $gh) { Fail '-VerifyAttestation needs the GitHub CLI (gh) on PATH: https://cli.github.com' }
    $oldGhToken = $env:GH_TOKEN
    if ($Token -and -not $env:GH_TOKEN) { $env:GH_TOKEN = $Token }
    try {
        & $gh.Source attestation verify $mPath --repo $Repository --signer-workflow "$Repository/.github/workflows/release.yml"
        $rc = $LASTEXITCODE
    } finally { $env:GH_TOKEN = $oldGhToken }
    if ($rc) { Fail "manifest.json has no valid attestation from $Repository (gh exit $rc; gh must be logged in: gh auth login)." }
    Info 'manifest attestation ok'
}
$m = Get-Content -LiteralPath $mPath -Raw | ConvertFrom-Json
if ($m.schema -ne 1 -or $m.target -ne 'win64') { Fail "unsupported manifest (schema $($m.schema), target $($m.target))." }
$storeRepo = if ($m.run -and $m.run.repository) { $m.run.repository } else { $Repository }
Info ("profile {0}/{1}, tdesktop {2}, Qt {3}, {4} stages" -f $m.profile, $m.mode, $m.tdesktop.commit.Substring(0, 12), $m.tdesktop.qt_version, @($m.stages).Count)

# ---------------------------------------------------------------- checks
$errors = New-Object System.Collections.Generic.List[string]

if ($BuildRoot -ne ([string]$m.build_root).TrimEnd('\')) {
    $errors.Add("the packages were built in $($m.build_root) and only work there: upstream's cache keys contain absolute paths. Use -BuildRoot $($m.build_root).")
}

# MSVC toolset and Windows SDK
$tc = $m.toolchain
$want = [Version]$tc.vc_tools_version
$vswhere = Join-Path ${env:ProgramFiles(x86)} 'Microsoft Visual Studio\Installer\vswhere.exe'
$found = @()
if (Test-Path -LiteralPath $vswhere) {
    $paths = & $vswhere -all -products * -property installationPath
    foreach ($p in $paths) {
        $msvc = Join-Path $p 'VC\Tools\MSVC'
        if (Test-Path -LiteralPath $msvc) {
            foreach ($d in Get-ChildItem -LiteralPath $msvc -Directory) {
                $v = $null
                if ([Version]::TryParse($d.Name, [ref]$v)) { $found += $v }
            }
        }
    }
}
$same = @($found | Where-Object { $_.Major -eq $want.Major -and $_.Minor -eq $want.Minor })
if (-not $same) {
    $errors.Add("MSVC $($want.Major).$($want.Minor).x is not installed (found: $(($found | Sort-Object) -join ', ')). Install the 'MSVC v14.$($want.Minor)' build tools component.")
} elseif (-not ($same | Where-Object { $_ -ge $want })) {
    $errors.Add("MSVC $(($same | Sort-Object)[-1]) is older than $want, which built the packages; update Visual Studio.")
} elseif (-not ($same | Where-Object { $_ -eq $want })) {
    Warn "MSVC $want built the packages; installed: $(($same | Sort-Object) -join ', ')."
}
if (-not (Test-Path -LiteralPath (Join-Path ${env:ProgramFiles(x86)} "Windows Kits\10\Include\$($tc.windows_sdk)"))) {
    $errors.Add("Windows SDK $($tc.windows_sdk) is not installed.")
}

if (-not (Get-Command git -ErrorAction SilentlyContinue)) { $errors.Add('git is not on PATH.') }
$py = Get-Command python -ErrorAction SilentlyContinue
if (-not $py) {
    $errors.Add('python is not on PATH.')
} else {
    $pyv = (& python -V 2>&1 | Out-String).Trim()
    if ($pyv -ne $tc.python) {
        Warn "$pyv differs from $($tc.python), which built the packages: stages whose commands print the Python version (dav1d, openh264, liblcms2, breakpad) will rebuild."
    }
}

# tdesktop checkout
$prepare = Join-Path $BuildRoot 'tdesktop\Telegram\build\prepare\prepare.py'
if (Test-Path -LiteralPath $prepare) {
    if ((Sha256 $prepare) -ne $m.tdesktop.prepare_py_sha256) {
        $msg = "$prepare differs from the one this profile was built for (tdesktop $($m.tdesktop.commit)); its stages would not be reused. Check out that commit or pick the matching profile."
        if ($Force) { Warn $msg } else { $errors.Add($msg + ' (-Force installs anyway.)') }
    }
} else {
    Warn "no tdesktop checkout at $BuildRoot\tdesktop; clone $($m.tdesktop.repo) at $($m.tdesktop.commit) there before running win.bat."
}

# stages: selection and state
$libs = Join-Path $BuildRoot 'Libraries\win64'
$all = @($m.stages)
if ($Stage) {
    $unknown = @($Stage | Where-Object { $all.name -notcontains $_ })
    if ($unknown) { Fail "unknown stage(s): $($unknown -join ', ')" }
    $all = @($all | Where-Object { $Stage -contains $_.name })
}
$todo = @(); $skip = @(); $conflicts = @()
foreach ($s in $all) {
    $keyFile = Join-Path $libs "cache_keys\$($s.name)"
    $tops = @($s.contents.top)
    $present = @($tops | Where-Object { Test-Path -LiteralPath (Join-Path $libs $_) })
    $key = if (Test-Path -LiteralPath $keyFile) { (Get-Content -LiteralPath $keyFile -Raw) } else { $null }
    if ($key -eq $s.cache_key -and $present.Count -eq $tops.Count) { $skip += $s; continue }
    if ($key -or $present) { $conflicts += $s }
    $todo += $s
}
if ($conflicts -and -not $Force) {
    $errors.Add("already present with another key or incomplete: $(($conflicts | ForEach-Object name) -join ', '). -Force replaces them.")
}

# disk space: downloads + joined archive + unpacked, plus 2 GiB
$need = 2GB
foreach ($s in $todo) {
    $parts = 0; foreach ($a in $s.assets) { $parts += [int64]$a.size }
    $need += [int64]$s.contents.unpacked_size + $parts
    if (@($s.assets).Count -gt 1) { $need += [int64]$s.archive.size }
}
$drive = Get-PSDrive -Name $BuildRoot.Substring(0, 1)
if ($drive.Free -lt $need) {
    $errors.Add(("{0:N1} GiB free on {1}:, {2:N1} GiB needed." -f ($drive.Free / 1GB), $drive.Name, ($need / 1GB)))
}

if ($errors.Count) {
    foreach ($e in $errors) { Write-Host "[deps] ERROR: $e" -ForegroundColor Red }
    Remove-Item -LiteralPath $work -Recurse -Force -ErrorAction SilentlyContinue
    Fail "$($errors.Count) check(s) failed; nothing was changed."
}
Info ("{0} to install, {1} already installed, {2:N2} GiB disk needed" -f $todo.Count, $skip.Count, ($need / 1GB))
foreach ($s in $skip) { Info "  = $($s.name) (installed)" }
foreach ($s in $todo) { Info ("  + {0} ({1:N1} MiB)" -f $s.name, ($s.archive.size / 1MB)) }
if (-not $todo) { Info 'nothing to do.'; Remove-Item -LiteralPath $work -Recurse -Force; return }
if (-not $PSCmdlet.ShouldProcess($libs, "install $($todo.Count) stage(s)")) { Remove-Item -LiteralPath $work -Recurse -Force; return }

# ---------------------------------------------------------------- download and verify
$dl = Join-Path $BuildRoot 'Libraries\win64.download'
$staging = Join-Path $BuildRoot 'Libraries\win64.staging'
New-Item -ItemType Directory -Force -Path $dl, $libs | Out-Null
if (Test-Path -LiteralPath $staging) { Remove-Item -LiteralPath $staging -Recurse -Force }

$apiAssets = $null
function Resolve-ApiAssets {
    # Draft releases have no public download URL; list them through the API.
    $map = @{}
    $page = 1
    $h = @{ Authorization = "Bearer $Token"; Accept = 'application/vnd.github+json'; 'X-GitHub-Api-Version' = '2022-11-28' }
    while ($true) {
        $rels = Invoke-RestMethod -Headers $h -Uri "https://api.github.com/repos/$storeRepo/releases?per_page=100&page=$page"
        if (-not $rels) { break }
        foreach ($r in $rels) { foreach ($a in $r.assets) { $map["$($r.tag_name)|$($a.name)"] = $a.url } }
        $page++
    }
    $map
}

foreach ($s in $todo) {
    $files = @()
    foreach ($a in $s.assets) {
        $dest = Join-Path $dl $a.name
        $ok = (Test-Path -LiteralPath $dest) -and ((Get-Item -LiteralPath $dest).Length -eq [int64]$a.size) -and ((Sha256 $dest) -eq $a.sha256)
        if (-not $ok) {
            if ($Offline) {
                $src = Join-Path $Offline $a.name
                if (-not (Test-Path -LiteralPath $src)) { Fail "$($a.name) is not in $Offline." }
                Copy-Item -LiteralPath $src -Destination $dest -Force
            } elseif ($Token) {
                if ($null -eq $apiAssets) { $apiAssets = Resolve-ApiAssets }
                $url = $apiAssets["$($s.tag)|$($a.name)"]
                if (-not $url) { Fail "$($s.tag) has no asset $($a.name) in $storeRepo." }
                Get-Url $url $dest @{ Authorization = "Bearer $Token"; Accept = 'application/octet-stream' }
            } else {
                Get-Url "https://github.com/$storeRepo/releases/download/$($s.tag)/$($a.name)" $dest
            }
            if ((Get-Item -LiteralPath $dest).Length -ne [int64]$a.size -or (Sha256 $dest) -ne $a.sha256) {
                Remove-Item -LiteralPath $dest -Force
                Fail "$($a.name) does not match the manifest (size or SHA-256)."
            }
        }
        $files += $dest
    }
    $archive = Join-Path $dl $s.archive.name
    if ($files.Count -gt 1) {
        $out = [IO.File]::Create($archive)
        try { foreach ($f in $files) { $in = [IO.File]::OpenRead($f); try { $in.CopyTo($out) } finally { $in.Dispose() } } }
        finally { $out.Dispose() }
    }
    if ((Sha256 $archive) -ne $s.archive.sha256) { Fail "$($s.archive.name) does not match the manifest after joining." }

    $dir = Join-Path $staging $s.name
    New-Item -ItemType Directory -Force -Path $dir | Out-Null
    & $tar -x --zstd -f $archive -C $dir
    if ($LASTEXITCODE) { Fail "extracting $($s.archive.name) failed." }
    $key = Join-Path $dir "cache_keys\$($s.name)"
    if (-not (Test-Path -LiteralPath $key) -or (Get-Content -LiteralPath $key -Raw) -ne $s.cache_key) {
        Fail "$($s.archive.name) does not contain the expected cache key."
    }
    Info "verified $($s.name)"
}

# ---------------------------------------------------------------- move into place
# Prepare order; each stage's cache key is written last, so an interrupted
# install leaves that stage to be reinstalled or rebuilt, never half-trusted.
function Merge-Tree([string] $from, [string] $to) {
    foreach ($f in Get-ChildItem -LiteralPath $from -Recurse -File) {
        $rel = $f.FullName.Substring($from.Length).TrimStart('\')
        $dst = Join-Path $to $rel
        New-Item -ItemType Directory -Force -Path (Split-Path $dst) | Out-Null
        Move-Item -LiteralPath $f.FullName -Destination $dst -Force
    }
}
New-Item -ItemType Directory -Force -Path (Join-Path $libs 'cache_keys') | Out-Null
foreach ($s in $todo) {
    $dir = Join-Path $staging $s.name
    Remove-Item -LiteralPath (Join-Path $libs "cache_keys\$($s.name)") -Force -ErrorAction SilentlyContinue
    foreach ($top in @($s.contents.top)) {
        $dst = Join-Path $libs $top
        if (Test-Path -LiteralPath $dst) { Remove-Item -LiteralPath $dst -Recurse -Force }
        $src = Join-Path $dir $top
        if (Test-Path -LiteralPath $src) { Move-Item -LiteralPath $src -Destination $dst }
    }
    if (Test-Path -LiteralPath (Join-Path $dir 'local')) { Merge-Tree (Join-Path $dir 'local') (Join-Path $libs 'local') }
    Move-Item -LiteralPath (Join-Path $dir "cache_keys\$($s.name)") -Destination (Join-Path $libs "cache_keys\$($s.name)") -Force
    Remove-Item -LiteralPath $dir -Recurse -Force
    Info "installed $($s.name)"
}
Remove-Item -LiteralPath $staging -Recurse -Force -ErrorAction SilentlyContinue
if (-not $KeepDownloads) { Remove-Item -LiteralPath $dl -Recurse -Force -ErrorAction SilentlyContinue }

# ---------------------------------------------------------------- record
$recordPath = Join-Path $libs 'prebuilt-manifest.json'
$installed = @()
if (Test-Path -LiteralPath $recordPath) {
    try { $installed = @((Get-Content -LiteralPath $recordPath -Raw | ConvertFrom-Json).installed) } catch { }
}
$names = @($todo | ForEach-Object name)
$installed = @($installed | Where-Object { $names -notcontains $_.name })
foreach ($s in $todo) { $installed += [pscustomobject]@{ name = $s.name; package_id = $s.package_id; cache_key = $s.cache_key; tag = $s.tag } }
[pscustomobject]@{
    installer = 1
    date = (Get-Date).ToUniversalTime().ToString('yyyy-MM-ddTHH:mm:ssZ')
    manifest_sha256 = (Sha256 $mPath)
    profile = $m.profile; mode = $m.mode; tdesktop = $m.tdesktop
    installed = $installed
} | ConvertTo-Json -Depth 6 | Set-Content -LiteralPath $recordPath -Encoding UTF8
Remove-Item -LiteralPath $work -Recurse -Force -ErrorAction SilentlyContinue

Info "done: $($todo.Count) installed, $($skip.Count) already present. Next: cd $BuildRoot\tdesktop\Telegram && build\prepare\win.bat"
if ($script:Warnings.Count) { Info "$($script:Warnings.Count) warning(s) above." }
