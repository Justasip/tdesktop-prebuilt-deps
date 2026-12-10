# tdesktop-prebuilt-deps

Prebuilt, validated Telegram Desktop dependencies (Qt, FFmpeg, tg_owt, OpenSSL,
…) for Windows x64, built by upstream's own `prepare.py` on free GitHub-hosted
runners and distributed through GitHub Releases. The goal is that downstream
developers and forks stop recompiling the same dependencies, especially after
upstream bumps its patched Qt.

**Status:** nothing is published yet.

- Phase 0 (feasibility) and Phase 1 (planner, builder, store) are complete:
  a full dependency build takes about 2 h 10 min on free runners, and stages
  whose inputs did not change are never rebuilt. See
  [docs/PHASE0.md](docs/PHASE0.md) and [docs/PHASE1.md](docs/PHASE1.md).
- Phase 2 is in progress. The installer, validation, upstream detection and
  source bundles work; a full build in this repository was validated end to
  end. Publishing waits for open licence questions (LICENSES.md). See
  [docs/PHASE2.md](docs/PHASE2.md).

The packages are upstream-compatible (upstream's patched static Qt and `/MT`
runtime, reusable by the unmodified `prepare.py`). See
[docs/PLAN.md](docs/PLAN.md) for the feasibility study, architecture, blockers
and phased implementation plan.

## Usage (once a profile is published)

Requirements: Windows x64, Visual Studio 2026 or Build Tools with the MSVC
14.44 toolset and the Windows SDK named in the profile, Python and Git on
`PATH`, and tdesktop cloned at the profile's commit into `C:\TBuild\tdesktop`
(the build root is fixed: upstream's cache keys contain absolute paths).

```powershell
# Download Install-TDesktopDeps.ps1 from the profile release, then:
.\Install-TDesktopDeps.ps1 -Profile win64/upstream/full/<tdesktop-sha12> -WhatIf   # checks only
.\Install-TDesktopDeps.ps1 -Profile win64/upstream/full/<tdesktop-sha12>
C:\TBuild\tdesktop\Telegram\build\prepare\win.bat   # every library stage reports SKIPPING
```

The installer checks everything before changing anything, verifies every
download against the profile manifest, and runs nothing it downloads.

| Document | |
|---|---|
| [INSTALL.md](INSTALL.md) | Requirements, steps, options, troubleshooting |
| [LICENSES.md](LICENSES.md) | Licences of the packages, corresponding source, patents |
| [SECURITY.md](SECURITY.md) | Reporting problems; what is verified and what is not |
| [BUILDING.md](BUILDING.md) | How the pipeline builds, how to run it, forks |

## Licence

This repository's code is under the [MIT licence](LICENSE). The packages are
builds of third-party projects under their own licences: see
[LICENSES.md](LICENSES.md).
