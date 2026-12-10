<#
.SYNOPSIS
  Frees disk space the way upstream tdesktop CI does, creates the canonical
  build root and checks out tdesktop (plus the cmake submodule prepare.py needs).
#>
param(
    [Parameter(Mandatory)] [string] $TDesktopRepo,
    [Parameter(Mandatory)] [string] $TDesktopSha,
    [Parameter(Mandatory)] [string] $MetricsDir,
    [string] $BuildRoot = 'C:\TBuild',
    [switch] $SkipCleanup        # the plan job builds nothing and needs no extra disk
)
$ErrorActionPreference = 'Stop'
New-Item -ItemType Directory -Force -Path $MetricsDir | Out-Null

function Free-GB([string] $d) { [math]::Round((Get-PSDrive $d.TrimEnd(':')).Free / 1GB, 2) }
$info = [ordered]@{
    c_free_before_cleanup_gb = Free-GB 'C:'
    d_free_before_cleanup_gb = if (Get-PSDrive D -ErrorAction SilentlyContinue) { Free-GB 'D:' } else { $null }
}

# Same list as telegramdesktop/tdesktop .github/workflows/win.yml ("Clean up preinstalled software").
$sw = [Diagnostics.Stopwatch]::StartNew()
if (-not $SkipCleanup) {
    $ErrorActionPreference = 'Continue'
    Get-Service docker -ErrorAction SilentlyContinue | Stop-Service -ErrorAction SilentlyContinue
    wsl --shutdown 2> $null
    Remove-Item "C:\Android\android-sdk", "C:\Program Files\dotnet", "C:\Miniconda", "C:\msys64", "$env:USERPROFILE\.cargo", "$env:USERPROFILE\.rustup", "$env:LOCALAPPDATA\Docker", "C:\ProgramData\DockerDesktop", "C:\Program Files\PostgreSQL", "C:\PostgreSQL", "C:\Program Files\MongoDB", "C:\Program Files\MySQL" -Recurse -Force -ErrorAction SilentlyContinue
    Remove-Item "C:\ghcup", "C:\cabal", "C:\Program Files\LLVM", "C:\vcpkg", "C:\tools\kotlinc", "C:\tools\php", "C:\tools\Apache24", "C:\tools\nginx-*", "C:\selenium", "C:\SeleniumWebDrivers", "C:\Program Files\R", "C:\Program Files (x86)\R", "C:\rtools*", "C:\Program Files\Google\Chrome*", "C:\Program Files (x86)\Google\Chrome*", "C:\Program Files\Mozilla Firefox*", "C:\ProgramData\Package Cache" -Recurse -Force -ErrorAction SilentlyContinue
    Get-ChildItem "C:\ProgramData\Microsoft\VisualStudio\Packages" -Exclude _Instances -ErrorAction SilentlyContinue | Remove-Item -Recurse -Force -ErrorAction SilentlyContinue
    Remove-Item C:\hostedtoolcache\windows\Go*, C:\hostedtoolcache\windows\Ruby*, C:\hostedtoolcache\windows\PyPy*, C:\hostedtoolcache\windows\Java_*, C:\hostedtoolcache\windows\NuGet* -Recurse -Force -ErrorAction SilentlyContinue
    $global:LASTEXITCODE = 0
    $ErrorActionPreference = 'Stop'
}
$info.cleanup_seconds = [math]::Round($sw.Elapsed.TotalSeconds, 1)
$info.c_free_after_cleanup_gb = Free-GB 'C:'
$info.d_free_after_cleanup_gb = if (Get-PSDrive D -ErrorAction SilentlyContinue) { Free-GB 'D:' } else { $null }

# prepare.py hashes realpath()s into its cache keys, so this must be a real
# directory, not a junction or symlink.
if (Test-Path -LiteralPath $BuildRoot) { throw "$BuildRoot already exists on a fresh runner." }
New-Item -ItemType Directory -Path "$BuildRoot\Libraries\win64", "$BuildRoot\ThirdParty" | Out-Null

git config --global core.longpaths true
git config --global user.email 'ci@example.invalid'   # upstream stages may cherry-pick
git config --global user.name 'tdesktop-prebuilt-deps CI'

$src = "$BuildRoot\tdesktop"
git init -q $src
git -C $src remote add origin $TDesktopRepo
git -C $src fetch -q --depth 1 origin $TDesktopSha
if ($LASTEXITCODE) { throw 'fetch of tdesktop failed' }
git -C $src checkout -q FETCH_HEAD
git -C $src submodule update --init --depth 1 cmake
if ($LASTEXITCODE) {
    git -C $src submodule update --init cmake
    if ($LASTEXITCODE) { throw 'cmake submodule checkout failed' }
}

$info.tdesktop_sha = (git -C $src rev-parse HEAD).Trim()
$info.cmake_submodule_sha = (git -C "$src\cmake" rev-parse HEAD).Trim()
$info.prepare_py_sha256 = (Get-FileHash "$src\Telegram\build\prepare\prepare.py" -Algorithm SHA256).Hash.ToLower()
$info.runner = [ordered]@{
    image_os = $env:ImageOS; image_version = $env:ImageVersion
    processors = [int]$env:NUMBER_OF_PROCESSORS
    memory_gb = [math]::Round((Get-CimInstance Win32_ComputerSystem).TotalPhysicalMemory / 1GB, 2)
    os = (Get-CimInstance Win32_OperatingSystem).Caption
    long_paths_enabled = (Get-ItemProperty 'HKLM:\SYSTEM\CurrentControlSet\Control\FileSystem' -ErrorAction SilentlyContinue).LongPathsEnabled
    pagefiles = @(Get-CimInstance Win32_PageFileUsage | ForEach-Object { "$($_.Name)=$($_.AllocatedBaseSize)MB" })
    workspace = $env:GITHUB_WORKSPACE
}
$info | ConvertTo-Json -Depth 4 | Set-Content -LiteralPath (Join-Path $MetricsDir 'runner.json') -Encoding utf8
$info | ConvertTo-Json -Depth 4
