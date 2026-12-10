# tdesktop-prebuilt-deps

Prebuilt, validated Telegram Desktop dependencies (Qt, FFmpeg, tg_owt, OpenSSL,
…) for Windows x64, built by upstream's own `prepare.py` on free GitHub-hosted
runners and distributed through GitHub Releases. The goal is that downstream
developers and forks stop recompiling the same dependencies, especially after
upstream bumps its patched Qt.

**Status:** Phase 0 feasibility testing is complete (go for Debug and
Debug + Release on free runners; see [docs/PHASE0.md](docs/PHASE0.md)). Phase 1 is complete: a full dependency build runs in about 2 h 10 min and is stored as draft releases, and unchanged stages are never rebuilt; see [docs/PHASE1.md](docs/PHASE1.md). The packages are upstream-compatible
(upstream's patched static Qt and `/MT` runtime, reusable by the unmodified
`prepare.py`). See [docs/PLAN.md](docs/PLAN.md) for the feasibility
study, architecture, blockers and phased implementation plan. Nothing is
published yet.

Planned usage (not yet available):

```powershell
# In an x64 Native Tools prompt (MSVC 14.44), with tdesktop cloned to C:\TBuild\tdesktop
.\Install-TDesktopDeps.ps1 -BuildRoot C:\TBuild
C:\TBuild\tdesktop\Telegram\build\prepare\win.bat   # every library stage reports SKIPPING
```
