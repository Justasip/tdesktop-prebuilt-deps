# Installing the prebuilt dependencies

The installer puts a profile's packages into `C:\TBuild\Libraries\win64`.
Upstream's unmodified `prepare.py` (`win.bat`) then reports `SKIPPING` for
every library stage instead of building it, which takes hours. After that you
build Telegram Desktop as usual.

A **profile** is the set of packages for one tdesktop commit and build mode.
Its release is tagged `win64/upstream/<mode>/<tdesktop-sha12>`, for example
`win64/upstream/full/0daf093773c0`. `full` has Debug and Release libraries;
`skip-release` has Debug only.

## Requirements

| | |
|---|---|
| OS | Windows 10 1803 or later, x64 (the installer uses the `curl.exe` and `tar.exe` that Windows ships) |
| Build root | **`C:\TBuild`**, the only supported location: upstream's cache keys contain absolute paths, so packages built in `C:\TBuild` are rebuilt anywhere else |
| Compiler | Visual Studio 2026 or Build Tools with the **MSVC v14.44** toolset, at least the minor version in the profile |
| Windows SDK | The version in the profile (currently 10.0.26100.0) |
| Python, Git | On `PATH`. A Python version other than the profile's makes four stages rebuild (dav1d, openh264, liblcms2, breakpad); the installer warns |
| tdesktop | Cloned **at the profile's commit** into `C:\TBuild\tdesktop`, with submodules |
| Disk | About 9 GB for `full` (7.4 GiB unpacked plus 1.2 GiB of downloads), more for building tdesktop itself; the installer checks |

Use the x64 Native Tools **cmd** prompt for `win.bat`. Running it from
PowerShell 7 breaks stages that call Windows PowerShell's `Expand-Archive`
(docs/PLAN.md, B11).

## Steps

1. Pick the profile for your tdesktop commit from the
   [releases](https://github.com/Justasip/tdesktop-prebuilt-deps/releases).
   The release notes name the commit; the latest profile is marked *Latest*.
2. Clone tdesktop at that commit:

   ```bat
   cd /d C:\TBuild
   git clone --recursive https://github.com/telegramdesktop/tdesktop.git
   cd tdesktop
   git checkout <commit>
   git submodule update --init --recursive
   ```

3. Download `Install-TDesktopDeps.ps1` from the profile release and run it,
   first with `-WhatIf` (checks only), then for real:

   ```powershell
   .\Install-TDesktopDeps.ps1 -Profile win64/upstream/full/<sha12> -WhatIf
   .\Install-TDesktopDeps.ps1 -Profile win64/upstream/full/<sha12>
   ```

   If PowerShell refuses to run a downloaded script, use
   `powershell -ExecutionPolicy Bypass -File .\Install-TDesktopDeps.ps1 ...`
   (or unblock the file in its Properties).
4. From the x64 Native Tools prompt, run upstream's preparation. Every
   `Libraries/...` stage should report `SKIPPING`. The `ThirdParty` tools
   (Python venv, NuGet, jom and others) are not packaged and are set up here,
   in a few minutes:

   ```bat
   C:\TBuild\tdesktop\Telegram\build\prepare\win.bat
   ```

5. Configure and build tdesktop as in upstream's
   [docs/building-win.md](https://github.com/telegramdesktop/tdesktop/blob/dev/docs/building-win.md).

## What the installer does

All checks run before anything changes. If one fails, it lists every problem
and stops with `N check(s) failed; nothing was changed.`

1. Reads the profile manifest and verifies it against `manifest.json.sha256`;
   with `-VerifyAttestation`, also its signed build provenance (below).
2. Checks Windows x64, the build root, MSVC (refuses a missing or older
   toolset; warns about a newer minor version), the Windows SDK, Git and
   Python, the `prepare.py` of your tdesktop checkout (it must be the one the
   profile was built for), stages already installed and free disk space.
3. Downloads every package part to `C:\TBuild\Libraries\win64.download`
   (resumable), verifies the SHA-256 of each part and of each joined archive,
   extracts it to a staging folder and checks that it contains the expected
   cache key.
4. Moves each stage into place and writes its cache key last, so an
   interrupted install never leaves a stage that looks complete. Running it
   again skips what is already installed.
5. Writes `C:\TBuild\Libraries\win64\prebuilt-manifest.json`, which records
   what was installed.

The installer runs nothing it downloads.

## Options

| Option | Meaning |
|---|---|
| `-Profile <tag>` | The profile release; without it, and without `-ManifestPath`/`-ManifestUrl`, the latest profile |
| `-ManifestPath <file>`, `-ManifestUrl <url>` | A profile manifest from a file or URL |
| `-Offline <dir>` | Take the packages from a folder (as downloaded from the releases) instead of downloading |
| `-Stage <names>` | Install only these stages |
| `-Force` | Replace stages installed with other cache keys; install although `prepare.py` differs |
| `-KeepDownloads` | Keep `win64.download` after installing |
| `-Repository <owner/name>` | Where the packages are; defaults to this repository |
| `-Token <token>` | For draft (unpublished) releases only; also read from `GITHUB_TOKEN` or `GH_TOKEN` |
| `-VerifyAttestation` | Also verify that the manifest was built by this repository's release workflow (needs the GitHub CLI, logged in) |
| `-WhatIf` | Run the checks and show what would happen |

## Verifying provenance

Package files, source archives and profile files carry GitHub artifact
attestations. With the [GitHub CLI](https://cli.github.com) (`gh auth login`
once):

```powershell
gh attestation verify manifest.json --repo Justasip/tdesktop-prebuilt-deps `
  --signer-workflow Justasip/tdesktop-prebuilt-deps/.github/workflows/release.yml
```

The manifest pins the SHA-256 of every package part, so a verified manifest
plus the installer's checksum checks covers every file; `-VerifyAttestation`
runs exactly this check. Any single file (a package part, a source archive)
can be checked the same way. The profile's software bill of materials is
`sbom.spdx.json` on the profile release.

## Troubleshooting

| Message | What to do |
|---|---|
| `...differs from the one this profile was built for` | Your tdesktop checkout is at another commit. Check out the profile's commit, or pick the profile for your commit. `-Force` installs anyway, but `win.bat` then rebuilds the stages whose keys changed |
| `the packages were built in C:\TBuild and only work there` | Use `C:\TBuild` |
| `MSVC 14.44.x is not installed` / `is older than` | Install or update the "MSVC v14.44" build tools component in the Visual Studio Installer |
| `Windows SDK ... is not installed` | Install that SDK version in the Visual Studio Installer |
| `already present with another key or incomplete` | Earlier stages from another commit or a broken install. `-Force` replaces them |
| `... GiB free on C:` | Free disk space |
| `does not match the manifest` | A download was corrupted or changed. Run the installer again; if it persists, report it (SECURITY.md) |
| `win.bat` rebuilds some stages | The Python version differs from the profile's (four stages), or the checkout is not at the profile's commit. `prebuilt-manifest.json` shows what was installed |

## Licences

The packages contain GPL and LGPL code (see [LICENSES.md](LICENSES.md)).
Every package's complete corresponding source is published next to it.
