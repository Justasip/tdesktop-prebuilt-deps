# tdesktop-prebuilt-deps: feasibility study and implementation plan

Status: **Phase 0 (feasibility spike) complete, verdict go**: see [PHASE0.md](PHASE0.md). **Phase 1 (planner, builder, draft store releases) complete**: see [PHASE1.md](PHASE1.md), which also lists where the implementation deviates from §3. **Phase 2 in progress** (installer and validation done): see [PHASE2.md](PHASE2.md).
Packaged mode with public Qt was evaluated and is **not pursued** (§1.9, §8).

Decisions (maintainer, 2026-12-09): both Debug and Release are supported, and
Debug is measured first. `C:\TBuild` is mandatory for v1. Upstream is tracked
every 6 h on its default branch, `dev` (`master` is stale: it still selects
Qt 5.15.17 on Windows), with rebuilds only when dependency inputs change.
Scope: Windows x64 (`win64`), free standard GitHub-hosted runners, GitHub Releases.

## 0. Conclusion

The project is **feasible, with conditions**. Upstream's own dependency script
(`Telegram/build/prepare/prepare.py`) already provides what we need for
change detection and compatibility: a content-derived **cache key per stage**,
written to `Libraries/win64/cache_keys/<stage>`. If we ship each stage's output
together with that key file, an unmodified upstream `win.bat` run prints
`SKIPPING` for every stage. That is how upstream's own CI reuses its
`actions/cache` copy of `Libraries`.

Before any workflow is written, two conditions must hold:

1. **Fixed install root.** Every key hashes absolute paths (`ROOT_DIR`,
   `LIBS_DIR`, `USED_PREFIX`, `THIRDPARTY_DIR`, `PATH_PREFIX`). Some build outputs
   (Qt's install, the tde2e build tree, `.pc`/`.cmake` files) probably embed
   absolute paths too. The packages will therefore target one canonical
   *BuildPath*, `C:\TBuild`, which is the path TDesktop-x64's CI already pins.
   Supporting any other path is a research item, not a launch feature (§5, B1).
2. **Measured fit on free runners.** A standard public-repo Windows runner has
   4 vCPU, 16 GB RAM, 14 GB guaranteed SSD and a 6-hour job limit. Nobody has
   published timings for a cold Qt `-debug-and-release` static build or a cold
   tg_owt build on that hardware. Upstream sends PR and tag builds to paid
   `depot-windows-latest-16` runners, which suggests that cold builds are heavy.
   Phase 0 (§6) measures this before anything else is built.

Licensing is the main condition for the **first public release**, not for
implementation. `tdesktop_rust.lib` statically includes GPL-3.0 code (tinyasr,
tinylid). Qt, FFmpeg, libheif and openal-soft are LGPL. Every release must
therefore carry complete corresponding source (§5, B3).

**Update (2026-12-09): packaged mode evaluated and rejected.** A tdesktop
collaborator suggested ([tdesktop#31808](https://github.com/telegramdesktop/tdesktop/issues/31808))
that public Qt binaries may work in *packaged mode*, at the cost of Windows 7
support. Our code reading (§1.9) and a separate investigation by the
maintainer (§1.10) agree on the main points. Official Qt uses the dynamic CRT
(`/MD`), while upstream's whole dependency chain is static (`/MT`). Switching
would mean rebuilding every incompatible library and maintaining a separate
Windows configuration that upstream does not test. tg_owt, tde2e and the Rust
libraries would still need compiling. The 83 qtbase and 3 qtsvg patches,
which fix crashes, emoji, IME, Windows rendering and image/SVG memory
bounds, would be lost.

**Decision:** keep the original approach, upstream-compatible `/MT`
`Libraries` built by the unmodified prepare.py with upstream's Qt patches. A
local data point (Qt plus the other dependencies in about 32 min on 8 jobs, §1.10)
suggests that building Qt on free runners is more realistic than first
assumed. Phase 0 measures it.

---

## 1. Research findings

Upstream heads inspected (shallow clones, 2026-12-09):

| Repository | Commit | Qt | `patches` pin |
|---|---|---|---|
| telegramdesktop/tdesktop | `1044202c31df` | 6.12.1 | `4f7bfe7f8318` |
| TDesktop-x64/tdesktop (64Gram) | `25c56010d067` | 6.12.0 | `cb0462cbe5e5` |
| forkgram/tdesktop | `9ff9f7c9a9c6` | 6.12.1 | `4f7bfe7f8318` |
| desktop-app/cmake_helpers (submodule of upstream) | `1a83ea88ff3e` | – | – |

### 1.1 How upstream prepares dependencies

- `Telegram/build/prepare/win.bat` is a thin wrapper for `prepare.py`. It needs
  a *Native Tools Command Prompt*: `Platform=x64` selects `win64`.
- The working root is four levels above the script (`BuildPath`). Outputs go to
  `BuildPath\Libraries\win64` (libraries) and `BuildPath\ThirdParty` (tools:
  msys64, Python venv, NuGet, jom, gyp, Rust).
- The Qt version comes from `Telegram/build/qt_version.py`, which sets `QT`. Qt
  installs to `Libraries\win64\Qt-<ver>`.
- The script defines about 40 **stages**, each a block of shell commands with
  platform scopes (`win:`, `win64:`, `release:`, `mac:` …). A `version:` line
  and `depends:` globs feed the key. Stages that apply to Windows x64:
  - ThirdParty: `msys64` (installer pinned by date, then `pacman -Syu`),
    `python` (venv + `pywin32 six meson`), `NuGet`, `jom`, `gyp`,
    `rust` (toolchain 1.96.1).
  - Libraries: `patches`, `lzma`, `zlib`, `mozjpeg`, `openssl3` (3.5.10),
    `opus`, `rnnoise`, `gas-preprocessor`, `dav1d`, `openh264`, `libavif`,
    `libwebp`, `libjxl`, `libvpx`, `liblcms2`, `nv-codec-headers`, `regex`,
    `ffmpeg`, `libheif`, `openal-soft`, `breakpad`,
    `qt6_windows7`, `tg_angle`, `qt_6.12.1`, `tg_owt`, `tde2e`, `tlottie`,
    `wallet-engine`, `tinyasr`, `tinylid`, `tmath`, `tmarkdown`,
    `tdesktop_rust`.
- Without `skip-release`, which is the documented developer invocation, stages
  build **Debug and Release**. Upstream CI passes `skip-release` (Debug only).
  64Gram's CI builds both.

### 1.2 Cache-key semantics (critical)

`computeCacheKey(stage)` is SHA-1 over:

1. the environment key: SHA-1 of `USED_PREFIX, ROOT_DIR, LIBS_DIR,
   THIRDPARTY_DIR, PATH_PREFIX, CMAKE_GENERATOR, SPECIAL_TARGET, X8664`.
   ThirdParty stages leave out the Libraries-specific entries. On Windows,
   **no compiler or SDK version is included**; on macOS the compiler and SDK
   are included;
2. location, name, `version` (for `python` this is the local `python -V`,
   and for Qt it includes the SHA-1 of `cmake/external/angle/qt.cmake` from
   the tdesktop checkout);
3. the platform-filtered command text;
4. SHA-1 of every file matched by `depends:`. These are only `patches/**`,
   `qt6_windows7/*.patch`, `cache_keys/opus` (for ffmpeg and tg_owt) and
   `ThirdParty/python/Scripts/activate.bat` (for dav1d, openh264, liblcms2
   and breakpad).

Consequences:

- Keys are **path-bound**. The same build under `D:\TBuild` gets different keys.
- Keys chain only through `depends:`, **not** through real build inputs. A
  rebuilt openssl or ffmpeg does not invalidate tg_owt's key. This matches
  upstream's incremental behaviour. A binary distribution should be stricter
  (§3.3).
- Keys do not cover toolchain drift on Windows (MSVC, SDK, CMake). We must
  record and check these ourselves.
- `activate.bat` is generated by the local Python's `venv` template. A
  developer with a different Python version may get a different hash, which
  rebuilds the four stages that depend on it, but nothing downstream of them.
- The stage status is `Good` only when both `Libraries\win64\<stage>\` and
  `cache_keys\<stage>` exist and the key matches.

### 1.3 Consumer side (tdesktop CMake)

- `cmake_helpers/variables.cmake` sets `libs_loc = ../Libraries/win64`
  *relative to the tdesktop checkout*. Qt is found at `${libs_loc}/Qt-$ENV{QT}`,
  and `configure.py` takes `QT` from `qt_version.py`. A mismatch between the
  Qt version and the configured version is a fatal CMake error.
- The CMake side also reads mozjpeg, zlib, libwebp and liblcms2 paths directly,
  and reads tde2e from its **build tree** (`tde2e/out/{Debug,Release}`).
- `nuget.cmake` looks for `../ThirdParty/NuGet/nuget.exe` or `nuget` on `PATH`.
- `Telegram/build/prune_libraries.sh` is upstream's own definition of the
  minimum consumer set: `*.lib *.a *.exe *.h *.hpp *.inc *.cmake *.pc`,
  `include/`, `objects-*`, `cache_keys/`, `patches/`, `nv-codec-headers/`,
  the tdesktop_rust source checkouts and the generated `wallet_engine.cpp`.
  Upstream CI caches **this pruned tree** and still skips every stage on the
  next run. The pruned tree is therefore the de-facto, upstream-validated
  package format.

### 1.4 Toolchain requirements (upstream docs, `docs/building-win.md`)

- Visual Studio 2026 with **SDK 10.0.26100.0**. For x86 and x64, the MSVC
  toolset **14.44** (`-vcvars_ver=14.44`, "v144.4", which keeps Windows 7
  support). The default v145 toolset is *not* used for x64.
- Python 3.10+ on `PATH` and Git.
- CI: `windows-latest` with `Eden-CI/msvc-dev-cmd` (toolset 14.44, SDK parsed
  from the docs), and a patch to CMake's `Windows-MSVC.cmake` that removes `/Zi`
  from the Debug flags. Debug info is embedded; PDB server contention is avoided.
- Rust 1.96.1 (`x86_64-win7-windows-msvc` with `-Z build-std` on a stable
  toolchain via `RUSTC_BOOTSTRAP`).

### 1.5 CI and cache strategy upstream and in the forks

| | Upstream | 64Gram | forkgram |
|---|---|---|---|
| Runner (push) | `windows-latest` | `windows-latest` | `windows-latest` |
| Runner (PR/tag) | `depot-windows-latest-16` (paid) | same | – |
| BuildPath | `%USERPROFILE%\TBuild` (symlinked into the workspace) | **`C:\TBuild`** (junction; fails if it already exists) | as upstream |
| Libraries | `skip-release` | Debug+Release | `skip-release` |
| Cache key | sha256(prepare.py) + SDK | hash of `prepare/**`, `build/*.py`, prune script, angle `qt.cmake`, win.yml + SDK + `VCToolsVersion` + `cmake --version` | as upstream, with a **separate Qt cache** entry |
| Disk | deletes preinstalled software (Android SDK, .NET, LLVM, browsers …) | same | same |

All three prune `Libraries` after building and cache the pruned tree.
forkgram's separate Qt cache shows the value of storing per-stage units. All
three would benefit from a per-stage prebuilt store.

### 1.6 How the forks diverge

- **64Gram** trails upstream: Qt 6.12.0, an older `patches` commit, OpenSSL
  3.5.9, dav1d 1.5.4 (+ patch), openh264 2.6.0, libjxl 0.12.0, lcms2 2.16, a
  different FFmpeg commit, and no minizip or xz patches.
- **forkgram** adds a `yy_thunks` stage (YY-Thunks v1.2.2, Win7 shims), an
  extra cherry-pick in one stage and `-D WITH_GDK_PIXBUF=OFF` for libheif.
- So *a fork's `prepare.py` defines a different dependency set*. Because keys
  hash commands and patch file contents, not commits, stages that are really
  identical across forks get **identical keys**. This makes content addressing
  per stage work for deduplication.
- All three keep `TDESKTOP_API_TEST`, so validation builds need no secrets.

### 1.7 Real build-dependency graph (win64)

`depends:` is incomplete for this purpose. A first pass over the command text
gives the edges below. Edges through `Libraries\win64\local` (pkg-config and
prefix installs) were completed by hand. The project will keep this graph
curated and check it automatically (§3.3).

```
ThirdParty: msys64, python, NuGet, jom, gyp, rust     (needed by most stages)
patches ─┬─ zlib ── tg_angle ─┐
         ├─ libwebp ──────────┤
         ├─ libjxl            │
         ├─ libvpx ─┐         │
         ├─ breakpad│         │
         └─ wallet-engine     │
mozjpeg ──────────────────────┼─ qt_<ver>   (+ liblcms2, qt6_windows7)
opus ─┬─ (local) ──┐          │
dav1d ┼─ (local) ──┼─ ffmpeg ─┼─ tg_owt  (+ openssl3, mozjpeg, openh264, libvpx)
openh264 (local) ──┘   │      │
nv-codec-headers ──────┘      │
dav1d ── libavif; ffmpeg ── libheif
openssl3, zlib ── tde2e
tlottie, wallet-engine, tinyasr, tinylid, tmath, tmarkdown ── tdesktop_rust (rust)
independent: lzma, rnnoise, regex, gas-preprocessor, openal-soft
(crashpad, xz, libiconv and stackwalk are macOS-only stages)
```

Critical path: `patches → zlib/mozjpeg/libwebp/liblcms2/tg_angle → Qt`, and in
parallel `opus/dav1d/openh264/libvpx → ffmpeg → tg_owt`.

### 1.8 GitHub platform limits (verified 2026-12-09)

- Standard Windows runner, public repo: 4 vCPU, 16 GB RAM, 14 GB SSD, free.
  Larger runners are billed even for public repos, so they are out of scope.
  ([runner reference](https://docs.github.com/en/actions/reference/runners/github-hosted-runners))
- 6 h per job, 35 days per workflow run. The default cache is 10 GB per repo,
  with LRU eviction and eviction after 7 days without access.
  ([Actions limits](https://docs.github.com/en/actions/reference/limits),
  [dependency caching](https://docs.github.com/en/actions/reference/workflows-and-actions/dependency-caching))
- Release assets must each be **< 2 GiB**, at most 1000 assets per release,
  with no limit on total size or bandwidth.
  ([About releases](https://docs.github.com/en/repositories/releasing-projects-on-github/about-releases))
  The docs page is old; Phase 0 re-checks the per-file limit by uploading
  a test asset.

---

### 1.9 Packaged mode on Windows (code reading, 2026-12-09; evaluated, not pursued)

Source: cmake_helpers `1a83ea88ff3e` and tdesktop `1044202c31df`.

- **Selection.** `validate_special_target.cmake` defines
  `cmake_dependent_option(DESKTOP_APP_USE_PACKAGED ... OFF libs_loc_exists ON)`.
  With no `../Libraries` the option is forced **ON**; otherwise it defaults to
  OFF and can be set explicitly.
- **Qt.** Plain `find_package(Qt6 ... Core Gui OpenGL Widgets OpenGLWidgets
  Network Svg)`, plus `Qt::CorePrivate` and `Qt::GuiPrivate` unless
  `DESKTOP_APP_DISABLE_PRIVATE_QT_API`. The check that the Qt version equals
  `qt_version.py` is **skipped**. The `tg_angle` and Win7 baseline path
  (`DESKTOP_APP_WIN7_BASELINE`) applies only in non-packaged mode, so packaged
  builds have no ANGLE and no Windows 7/8 support. **Official Qt 6.12.1
  `msvc2022_64` binaries are published** (download.qt.io, `qt6_6121_msvc2022_64`):
  shared DLLs, dynamic CRT, private headers included.
- **CRT conflict.** `variables.cmake` caches
  `CMAKE_MSVC_RUNTIME_LIBRARY=MultiThreaded$<$<CONFIG:Debug>:Debug>` (static,
  `/MT`), while official Qt uses `/MD`. A packaged build should override it to
  `...DLL`. **Every** other library must then also be `/MD`, which rules out
  Track A's `/MT` packages for Track B.
- **How each library is found in packaged mode:**

  | Library | Packaged-mode lookup | Likely source |
  |---|---|---|
  | Qt 6 | `find_package(Qt6)` | official binaries (aqtinstall) |
  | FFmpeg | pkg-config `libavcodec` … | vcpkg `ffmpeg` (feature set to match) or ours |
  | OpenAL | `find_package(OpenAL CONFIG)` | vcpkg `openal-soft` (upstream uses a Telegram fork) |
  | opus, vpx, openh264, rnnoise | pkg-config / `find_package` | vcpkg (rnnoise availability to verify) or ours |
  | zlib, minizip, jpeg, lz4, xxhash, OpenSSL, liblzma, Boost.Regex, GSL, range-v3, tl-expected | `find_package` / pkg-config | vcpkg |
  | **tg_owt** | `find_package(tg_owt)` | **ours** (Telegram-specific WebRTC) |
  | **tde2e** | `find_package(tde2e)` | **ours** |
  | **tdesktop_rust**, tlottie, tinyasr, tinylid, tmath, tmarkdown, wallet_engine | `find_library` / `find_path` | **ours** |
  | breakpad | pkg-config | ours, or `DESKTOP_APP_DISABLE_CRASH_REPORTS=ON` |

- **Other behaviour changes.** The updater and packer use xz (`liblzma`)
  instead of the LZMA SDK (`PACKER_USE_PACKAGED`, `TDESKTOP_USE_PACKAGED`).
  Several Windows tests are disabled (`test_core_settings`,
  `test_text_contracts`, …). lib_fido2 is taken from pkg-config when present.
- **Upstream support.** Upstream CI has **no Windows packaged-mode job**. All
  packaged-mode users today are Linux distributions and Flatpak, which build
  with unpatched Qt. So the cross-platform code compiles against vanilla Qt,
  but whether Windows-only code (`platform/win`, private-API users) needs any of
  the 83 `qtbase_6.12.1` patches is **unknown**. The collaborator's answer is
  explicitly hedged ("I believe").
- **What the patches cover** (checked against `desktop-app/patches` at
  `4f7bfe7`, which prepare.py pins): 83 qtbase and 3 qtsvg patches. Examples:
  `validate-emoji-surrogates`, `fix-only-emoji-line`,
  `use-keyboard-layout-for-ime-shortcuts`, `fix-windows-font-fallback`,
  `follow-windows-font-smoothing-in-directwrite`,
  `d3d11-composition-swap-chain-for-opaque-windows`,
  `guard-windows-deleted-on-screen-change`, `fix-race-in-windows-timers`,
  `widen-scaled-image-row-offsets`, `bound-aggregate-svg-render-memory`.
  Packaged mode with stock Qt would lose all of these, not only Windows 7
  support.

### 1.10 Supplementary findings from the maintainer's environment (2026-12-09)

A separate investigation by the maintainer gave the results below. The
"Verified here" column shows what was checked independently in this session.

| Finding | Verified here |
|---|---|
| Official Qt 6.12.1 MSVC 2022 x64 binaries are available (aqtinstall) | Yes: `qt6_6121_msvc2022_64` on download.qt.io |
| Official Qt is `/MD`; tdesktop's chain is `/MT` | Yes: `variables.cmake` caches `CMAKE_MSVC_RUNTIME_LIBRARY=MultiThreaded$<$<CONFIG:Debug>:Debug>` |
| Packaged mode needs `/MD` rebuilds of incompatible libraries and is untested upstream on Windows | Yes: no Windows packaged job in upstream CI; every library becomes a `find_package`/pkg-config lookup |
| tg_owt and tdesktop_rust still need compiling | Yes: no packaged source exists for them |
| 80+ Qt patches cover crashes, emoji, IME and image/SVG limits beyond Windows 7 | Yes: see the list above |
| Packaged mode adds DLL and Qt plugin deployment work | Plausible (shared Qt implies `windeployqt`-style deployment); not checked in the build scripts |
| **Local `prepare.py` run including the new Qt took about 32 min** (i7-12700F, 32 GB, 8 parallel jobs) | Not verifiable here. Unknown: cold or partly cached, `skip-release` or full, disk use |

**Using the timing data point.** Hypothesis, not a measurement: a standard
runner has 4 vCPUs instead of 8 parallel jobs, and slower cores than an
i7-12700F. A naive scaling factor of 2–3× would put the same work at about
1–1.5 h, well inside the 6 h job limit. Disk use, the cost of
`-debug-and-release`, and cold versus cached state remain unknown. Phase 0
measures all of them directly.

## 2. Design principles

1. **Never fork the build recipe.** Stages are built by running upstream's own
   `prepare.py` from the exact tdesktop commit being targeted. Each stage is
   forced by name: `win.bat silent <stage>`. We add packaging and verification
   only.
2. **Upstream keys are the compatibility contract.** A package is valid for a
   consumer if and only if prepare.py, run by the consumer, computes the same
   key that we shipped in `cache_keys/<stage>`.
3. **Stricter identity than upstream for binaries.** A package ID also covers
   the IDs of its real build inputs (§3.3).
4. **Content-addressed per-stage store and thin profile manifests.** Qt is
   uploaded once and referenced by every tdesktop commit or fork that computes
   the same key.
5. **No redistribution of ThirdParty tools.** msys64, the Python venv, Rust,
   NuGet and jom are recreated on the consumer machine by prepare.py's own
   stages. This saves space and avoids GPL source obligations for the msys2
   tools.

---

## 3. Architecture

### 3.1 Repository layout (planned)

```
.github/workflows/
  detect.yml          # cron + dispatch: has any tracked upstream changed?
  plan.yml            # windows: compute stage keys, diff against the store
  build.yml           # reusable: build one stage group, package, upload artifact
  release.yml         # orchestrates plan → build waves → assemble → validate → publish
  validate.yml        # clean-runner tdesktop build from published packages
  gc.yml              # prune unreferenced store releases
profiles/
  upstream.json       # repo URL, branch, BuildPath, flags (full|skip-release)
  64gram.json  forkgram.json   (phase 3)
graph/win64.json      # curated stage → build-input edges + job grouping
tools/
  keycalc.py          # runs upstream prepare.py with run() stubbed → stage keys JSON
  snapshot.py         # before/after file snapshot → per-stage file ownership
  package.py          # prune, tar, split, sha256, manifest fragments
  manifest.py         # assemble + validate the profile manifest (JSON Schema)
  licenses.py         # collect license texts, check against an SPDX allowlist
installer/
  Install-TDesktopDeps.ps1
schemas/manifest.schema.json
docs/  (PLAN.md, BUILDING.md, INSTALL.md, SECURITY.md, LICENSES.md)
```

### 3.2 Change detection (`detect.yml`, ubuntu, cron every 6 h)

The job is cheap and runs on Linux. For each profile, it fetches the branch
head, and only if the head has moved, these inputs:
`Telegram/build/prepare/prepare.py`, `Telegram/build/qt_version.py`,
`cmake/external/angle/qt.cmake`, the SDK line of `docs/building-win.md`, and the
`patches` / `qt6_windows7` revisions pinned in prepare.py. It hashes them into
a **profile fingerprint**. A changed fingerprint dispatches `release.yml`.
Upstream commits that touch only application code therefore cost about one
minute of Linux time.

### 3.3 Planning (`plan.yml`, windows-2025, ~5 min)

- Check out tdesktop at the detected commit under `C:\TBuild\tdesktop`.
- `tools/keycalc.py` executes upstream's `prepare.py` source with the final
  `runStages()` call replaced. It walks `stages` in order, materialises only
  the *key inputs* (it clones `patches`/`qt6_windows7`, creates the Python
  venv, writes each computed key so that `cache_keys/opus` exists for ffmpeg),
  and emits `{stage: key}`. Running it on Windows rather than emulating on
  Linux keeps path handling (`ntpath`, `realpath`) and `python -V` identical to
  a real build.
- **Package ID** = `sha256(stage key ‖ sorted package IDs of build inputs in
  graph/win64.json ‖ toolchain fingerprint)`. The toolchain fingerprint is
  `VCToolsVersion`, the SDK version, `cmake --version`, the runner image
  version and the Rust toolchain.
- The planner looks up each package ID in the store index. Missing IDs, plus
  their transitive dependents, form the build set. This meets requirement 2
  (build only what needs rebuilding) and closes the gap that `depends:`
  leaves open.
- Graph check: a stage whose command text references a `LIBS_DIR` subdirectory,
  or `local/`, that is missing from `graph/win64.json` fails the plan.

### 3.4 Building (`build.yml`, reusable, windows-2025)

Job groups, run as dependency waves (each job stays well under 6 h, pending
Phase 0 numbers):

| Wave | Job | Stages |
|---|---|---|
| 0 | `thirdparty` | msys64, python, NuGet, jom, gyp, rust (artifact only, never released) |
| 1 | `base` | patches, lzma, zlib, mozjpeg, openssl3, opus, rnnoise, regex, gas-preprocessor, nv-codec-headers, libwebp, liblcms2, qt6_windows7, tg_angle |
| 2 | `qt` | qt_&lt;ver&gt; |
| 2 | `media` | dav1d, openh264, libvpx, libavif, libjxl, ffmpeg, libheif |
| 2 | `misc` | openal-soft, breakpad, tde2e |
| 2 | `rust` | tlottie, wallet-engine, tinyasr, tinylid, tmath, tmarkdown, tdesktop_rust |
| 3 | `owt` | tg_owt |

Each job runs these steps:

1. Run upstream's disk cleanup step, then create `C:\TBuild` directly (not a
   symlink: prepare.py uses `realpath`).
2. Run msvc-dev-cmd (x64, toolset 14.44, SDK from the docs) and apply the same
   `Windows-MSVC.cmake` `/Zi` patch upstream applies.
3. Restore ThirdParty and the prerequisite stage packages (workflow artifacts
   from this run, or store assets).
4. Snapshot, then run `win.bat silent <stages…>`, then snapshot again. File
   ownership for the shared `local\` prefix comes from the snapshot diff.
5. Verify that the written `cache_keys/<stage>` equals the planner's key. Any
   mismatch fails the job, which catches non-determinism in key inputs.
6. Record resolved revisions with `git rev-parse HEAD` and
   `git submodule status` in each stage directory. Upstream clones several
   sources by branch or tag, or at HEAD (`lzma`, `gas-preprocessor`,
   `nv-codec-headers`, `regex`), and msys2 runs `pacman -Syu`, so the resolved
   revisions are the only exact record. Also record `pacman -Q`.
7. Prune with upstream's filter, then package (§3.5).

Contingency if Qt exceeds 6 h (Phase 0 decides):
(a) build Qt in `skip-release` mode first and treat full mode as a second
profile; (b) a *resumable executor*. It runs the stage's generated
`command.bat` up to `cmake --build`, saves the build tree as an artifact when
time runs short, and resumes in a follow-up job. The command text is
unchanged, so the key is unchanged. (c) Accept a missing full-mode Qt and
document it.

### 3.5 Packaging and release layout

- One archive per stage: `<stage>-<pkgid12>.tar.zst` (format confirmed in
  Phase 0). The fallback is `.tar.gz`, which Windows' built-in `tar.exe`
  extracts. Paths in the archive are relative to `C:\TBuild\Libraries\win64`
  and include `cache_keys/<stage>`.
- Archives ≥ 1.9 GiB are split into `.partNN` files. The manifest carries a
  SHA-256 per part and a SHA-256 for the reassembled whole.
- **Store releases** have the tag `pkg/<stage>/<pkgid12>`, are marked
  prerelease, and are immutable once published. They hold the archive, its
  parts, a stage manifest fragment, `LICENSES-<stage>.txt` and
  `SOURCE-<stage>.tar.zst` (§3.8).
- **Profile releases** have the tag `win64/<profile>/<tdesktop-sha12>`. Each
  holds only `manifest.json`, its `.sha256`, a provenance attestation and an
  SBOM. The latest validated profile is also published as a release that is
  marked as latest.

### 3.6 Manifest (requirement 6)

```jsonc
{
  "schema": 1,
  "profile": "upstream", "target": "win64", "mode": "full",
  "tdesktop": { "repo": "...", "commit": "...", "prepare_py_sha256": "...",
                "qt_version": "6.12.1", "qt_angle_cmake_sha1": "..." },
  "build_root": "C:\\TBuild",
  "toolchain": { "runner_image": "windows-2025/2026xxxx", "msvc_toolset": "14.44.x",
                 "cl_version": "19.44.x", "windows_sdk": "10.0.26100.0",
                 "cmake": "...", "python": "3.x.y", "activate_bat_sha1": "...",
                 "rust": "1.96.1", "msys2_packages": {"...": "..."} },
  "stages": [{
    "name": "qt_6.12.1", "cache_key": "<sha1 as written by prepare.py>",
    "package_id": "...", "inputs": ["zlib@<pkgid>", "..."],
    "sources": [{"url": "https://github.com/qt/qt5.git", "ref": "v6.12.1",
                 "commit": "...", "submodules": {"qtbase": "..."}}],
    "patches": [{"path": "patches/qtbase_6.12.1/0001-....patch", "sha256": "..."}],
    "flags": "<platform-filtered command text exactly as hashed>",
    "license": {"spdx": "LGPL-3.0-only OR GPL-2.0-only OR GPL-3.0-only", "texts": ["..."]},
    "assets": [{"name": "...part01", "size": 0, "sha256": "..."}],
    "archive_sha256": "...", "files": 0, "unpacked_size": 0
  }]
}
```

### 3.7 Validation (requirement 8, `validate.yml`)

The workflow uses a fresh windows-2025 runner and never restores the build
cache:

1. Run `installer/Install-TDesktopDeps.ps1` against the **draft** profile
   manifest, exactly as a user would.
2. Clone tdesktop at the profile commit with submodules into `C:\TBuild\tdesktop`.
3. Run `win.bat silent` (full mode) and **assert that every Libraries stage
   prints `SKIPPING`**. ThirdParty stages may build, because they are tools and
   are not shipped. This proves cache-metadata compatibility, and that no
   packaged dependency was recompiled.
4. `configure.bat x64 -D TDESKTOP_API_TEST=ON
   -D CMAKE_COMPILE_WARNING_AS_ERROR=ON`, then
   `cmake --build ..\out --config Debug`. A Release build runs on a weekly
   schedule, or every time if Phase 0 shows it fits the time limit.
5. Smoke test: `Telegram.exe` exists, `dumpbin /dependents` lists no
   unexpected DLLs, and the binary starts and exits with a test flag where one
   is available.
6. The profile release is published (draft → final) only if validation passes.

### 3.8 Licence compliance (requirement 10)

- `tools/licenses.py` gathers the license files of each stage
  (`LICENSE*`, `COPYING*`, `NOTICE*`, and for Rust the output of
  `cargo about`/`cargo license` over `Cargo.lock`). It checks them against an
  SPDX allowlist and writes a combined `THIRD_PARTY_NOTICES.txt` into every
  archive.
- **Corresponding source**: for each copyleft stage (Qt LGPL-3.0, FFmpeg
  LGPL-2.1+, libheif LGPL-3.0, openal-soft LGPL-2.0+, and tdesktop_rust
  GPL-3.0 through tinyasr and tinylid), we publish next to the binary a source
  archive of the exact resolved revisions, the applied patches, the generated
  build commands, and for Rust the `cargo vendor` output of the locked
  dependency tree. We do this for all stages, not only copyleft ones; the cost
  is small and it simplifies audits.
- Licence notes per component are in §5 (B3).

### 3.9 Installer (requirement 7, `Install-TDesktopDeps.ps1`)

PowerShell 5.1+ and 7+. It runs no code it downloads, and makes no changes
before every check has passed.

Checks run before any download:

- OS is Windows x64 and the build root is `C:\TBuild`. With `-BuildRoot`, any
  other path is refused with an explanation (B1).
- `vswhere`: Visual Studio 2026 or Build Tools with MSVC 14.44.x installed.
  The installer warns when the minor version differs from the manifest and
  refuses when it is older than the manifest. The Windows SDK in the manifest
  must be present.
- `python -V` and Git. A Python version that differs from the manifest gets a
  warning that dav1d, openh264, liblcms2 and breakpad would rebuild on the next
  `win.bat` run.
- With a tdesktop checkout present: compare the hash of its `prepare.py`
  (and `qt_version.py`, `qt.cmake`) with the profile manifest. If it matches
  no published profile, the installer lists the closest ones and stops.
  Optionally, it runs `tools/keycalc.py` locally and installs only the stages
  whose keys match.
- Existing `Libraries\win64`: stages whose `cache_keys` already match are
  skipped. A conflicting stage needs `-Force`.
- Free disk space is at least the unpacked size plus the archive size, plus a
  margin.

Install procedure:

1. Download the manifest and verify its SHA-256. If `gh` is available, run
   `gh attestation verify`; `-RequireAttestation` makes this mandatory.
2. Download the parts with resume support and verify the SHA-256 of each part.
3. Reassemble each archive and verify its whole-archive hash.
4. Extract to `Libraries\win64.staging`, then move into place stage by stage
   with an atomic rename per directory.
5. Write `Libraries\win64\prebuilt-manifest.json`.

Options: `-WhatIf`, `-Stage`, `-Profile`, `-ManifestUrl`, `-Offline <dir>`.

### 3.10 Supply-chain security (requirement 11)

- Every action is pinned by commit SHA, and Dependabot updates the pins.
  Each job gets the minimum `permissions:`. Build jobs get `contents: read`
  only. Only the publish job gets `contents: write`, `id-token: write` and
  `attestations: write`.
- Build jobs never see secrets. The store needs no secrets apart from
  `GITHUB_TOKEN` in the publish job.
- **GitHub artifact attestations** (Sigstore, SLSA build provenance) cover
  every archive and manifest. An SPDX SBOM is attached to each profile release.
- Immutable releases are enabled on the repository, so tags cannot be moved
  after publication.
- Resolved source revisions are recorded (§3.4 step 6). Optionally, `detect.yml`
  warns when a tag that upstream pins by name (for example `openssl-3.5.10`
  or `v1.4.2`) has moved.
- Downloads that upstream already verifies (for example the opus tarball
  SHA-256) stay verified. We do not alter upstream commands, but we can flag
  unverified downloads in the manifest.
- Reproducibility: the *procedure* is reproducible (same commit, image, toolset
  and commands; `docs/BUILDING.md` describes a local rebuild with
  `win.bat silent <stage>`). Output is **not bit-identical**: MSVC is not
  deterministic by default, and upstream's floating sources and `pacman -Syu`
  prevent it. The docs state this openly.

### 3.11 Storage and cost budget

Compute is free on standard public-repo runners. Release storage has no
documented limit. The Actions cache (10 GB) is used **only** for ThirdParty
and for short-lived intra-run reuse. Stage packages move between jobs as
workflow artifacts (retention 1 day) and persist as releases. `gc.yml` deletes
store releases that no profile release from the last *N* (default 10) per
profile references.

---

## 4. Requirements traceability

| # | Requirement | Where |
|---|---|---|
| 1 | Detect upstream changes | §3.2 detect.yml (fingerprint) + §3.3 per-stage keys |
| 2 | Build only what's needed | §3.3 package IDs vs store index, with transitive dependents |
| 3 | Independent jobs | §3.4 waves (thirdparty → base → qt/media/misc/rust → owt) |
| 4 | Time/storage limits | §3.4 groups + contingency, §3.5 splitting, §3.11 |
| 5 | Upstream-compatible layout and keys | §2.1–2.2, unpruned `cache_keys/`, `C:\TBuild` |
| 6 | Manifests | §3.6 |
| 7 | Installer with pre-checks | §3.9 |
| 8 | Clean-environment validation | §3.7 (the `SKIPPING` assertion and a tdesktop build) |
| 9 | Asset splitting | §3.5 (< 1.9 GiB parts, per-part and whole hashes) |
| 10 | Licences | §3.8, B3 |
| 11 | Docs, reproducibility, supply chain | §3.10, docs/ |

---

## 5. Blockers and risks

| ID | Issue | Severity | Status / mitigation |
|---|---|---|---|
| **B1** | **Absolute paths in cache keys**, and probably in Qt's installed CMake/prl files, the tde2e build tree and `.pc` files. A package installed anywhere other than the build root it was built for has keys that do not match, so `win.bat` rebuilds everything. It may also link against stale paths. | High | **Design constraint:** single canonical root `C:\TBuild` (as 64Gram CI). Junctions and `subst` do not help, because `realpath` resolves them. Research (Phase 3): a re-key tool that runs keycalc for the new root and rewrites `cache_keys`, plus a scan of the package for embedded root paths. It ships only if validation passes from a second root such as `D:\TBuild`. |
| **B2** | **Unmeasured time and disk fit** on 4 vCPU / 14 GB SSD runners for Qt `-debug-and-release -force-debug-info` and tg_owt Debug+Release. | High (go/no-go) | **Phase 0 spike.** Fallbacks: `skip-release` profile first; resumable executor; build Debug/Release of Qt in separate "modes" (separate profiles, separate keys). |
| **B3** | **Licences.** (a) `tdesktop_rust.lib` statically contains **tinyasr and tinylid (GPL-3.0)**, so binary redistribution needs complete corresponding source, including vendored crates. (b) Qt (LGPL-3.0), FFmpeg (LGPL-2.1+, built without `--enable-gpl`), libheif (LGPL-3.0) and openal-soft (LGPL-2.0+) need source plus notices. (c) **No root licence file** in `desktop-app/tg_angle`, `desktop-app/lzma`, `desktop-app/patches` and `desktop-app/qt6_windows7_patches`. The upstream projects behind them are BSD (ANGLE) and public domain (LZMA SDK), and the patches are derived from Qt, but each needs per-file confirmation. (d) **OpenH264** built from source carries no Cisco patent licence. That licence covers only Cisco's own binaries, so redistribution may expose users to H.264 patent claims; the H.264/HEVC decoders in FFmpeg have the same issue. | High for the **first public release**; not for implementation | Source bundles (§3.8), an SPDX allowlist check, and a `LICENSES.md` with the patent notice. Open an issue or ask desktop-app about the licence files that are missing. Optional: a profile without openh264 is impossible, because upstream links it. Document the risk instead. |
| B4 | ThirdParty tools are not shipped, so consumers must run prepare.py once to create them. The Python venv template affects 4 keys. | Medium | The installer checks the Python version, and the validation job reproduces the consumer path. The installer can run `win.bat silent python NuGet` itself (upstream code, forced stages). |
| B5 | Windows keys ignore MSVC, SDK and CMake versions. `windows-latest` drifts. | Medium | Pin `runs-on: windows-2025`. Put the toolchain in the package ID and the manifest. The installer enforces MSVC 14.44.x and SDK 10.0.26100.0. |
| B6 | Upstream sources float: tags, branch clones, HEAD clones, `pacman -Syu`. | Medium | Record resolved revisions. Package identity follows upstream keys plus our input closure. Do not claim bit-reproducibility. |
| B7 | Forks change prepare.py, for example forkgram's `yy_thunks` and 64Gram's lagging pins. | Low | One profile per fork. Content-addressed stages deduplicate automatically. The curated graph needs per-fork overlays. |
| B8 | Packages and debug info: PDBs reference `C:\TBuild\…` sources, and pruning deletes sources, so stepping into dependency code is impossible. | Low | Document it. An optional "with-sources" asset per stage, which the §3.8 source bundle could double as. |
| B9 | MAX_PATH (260) in deep Qt and WebRTC trees during extraction. | Low | Short root `C:\TBuild`. Use `tar.exe`, which handles long paths, instead of `Expand-Archive`. The installer checks `LongPathsEnabled` and warns when it is off. |
| B10 | The per-file release asset limit (2 GiB). | Low | **Resolved (Phase 0):** a 1.95 GiB upload succeeds (HTTP 201, 68 s); a 2.05 GiB upload is rejected (HTTP 422). Parts default to 1.9 GiB. |
| B11 | Running `win.bat` from **PowerShell 7** silently breaks stages that call `powershell -Command Expand-Archive` (for example `jom`). The child Windows PowerShell 5.1 inherits pwsh's `PSModulePath`, loads an incompatible Archive module, fails, and still exits 0, leaving an empty stage directory. This was observed in Phase 0. | Medium | CI and the installer run prepare.py with the 5.1 default `PSModulePath` (or from `cmd`). The builder fails any stage that leaves an empty directory. The docs tell users to run `win.bat` from a Native Tools **cmd** prompt. Worth reporting upstream. |
| B12 | Packaged mode (public Qt) as an alternative. | – | **Closed (not pursued):** it loses upstream's Qt patches and `/MT` compatibility, and is untested upstream on Windows (§1.9–1.10). |
| B13 | In Release mode, `breakpad` also builds the `dump_syms` tool with msbuild, which needs **ATL**. The runner image has no ATL for the 14.44 toolset, so the stage fails (Phase 0, full mode). | Low | Builds set upstream's own opt-out `SKIP_DUMPSYMS=1` ("dump_syms requires ATL; not used by Telegram"). The variable's value is not part of the cache key, so consumers still match. Release packages therefore lack `dump_syms.exe`; the manifest records this. Alternative if it is ever needed: add the VC 14.44 ATL component with the VS installer (slower). |

No blocker found makes the project infeasible. B1 is accepted as a constraint.
B2 must be resolved by measurement before Phase 1 starts. B3 must be resolved
before anything is published publicly.

---

## 6. Implementation phases

**Phase 0: feasibility spike (go/no-go for B2, B10).** One temporary workflow
on windows-2025 runs upstream's prepare.py at the pinned commit in the §3.4
wave structure, with plain `win.bat silent <stages>` and artifact passing.
Log per stage: wall time, peak disk use, Libraries size before and after the
prune, and compressed size. Also check `tar --zstd` on the runner and do a
1.95 GiB release-asset upload test. Exit criteria: every wave job under 5 h,
with 1 h of headroom.

**Phase 1: planner and builder (upstream profile, full mode).** Implement
`keycalc.py` and test that its keys equal the keys written in Phase 0.
Implement `snapshot.py`, `package.py` and `graph/win64.json` with its
automatic graph check, the reusable `build.yml` and the manifest schema.
Output: draft store releases.

**Phase 2: installer, validation, publishing.** `Install-TDesktopDeps.ps1`,
`validate.yml` (the `SKIPPING` assertion and the tdesktop build),
attestations, SBOM, licence collection and source bundles, `release.yml`
orchestration, `detect.yml` cron, `gc.yml`. Then docs: `INSTALL.md`,
`BUILDING.md`, `SECURITY.md`, `LICENSES.md`.
**First public release once B3 is closed.**

**Phase 3: extensions.** Profiles for 64Gram and forkgram. A `skip-release`
(Debug-only, CI-oriented) mode. The B1 re-key/relocation research. Optional
"with-sources" assets.

Out of scope for now: x86, ARM64, macOS and Linux. The stage, profile and mode
model in this plan extends to them, using `SPECIAL_TARGET` and an
architecture-specific `libs_loc`.

## 7. Decisions

1. Modes: both `full` (Debug+Release) and `skip-release` (Debug) will be
   published. Feasibility is established with Debug first.
2. `C:\TBuild` is the mandatory root for v1.
3. Upstream's default branch (`dev`; `master` is stale) is tracked every 6 h, with rebuilds only when dependency
   inputs change (§3.2–3.3).
4. Packaged mode with public Qt is not pursued. Upstream Qt patches and
   static-runtime (`/MT`) compatibility take priority (2026-12-09).

## 8. Appendix: packaged-mode kit (evaluated, not pursued)

> **Not pursued** (decision 4). Kept for reference in case upstream ever adds
> Windows packaged-mode CI, or the trade-offs change.

**Purpose.** A low-cost path for developers who do not need Windows 7 or
bit-for-bit official behaviour. They use public Qt, plus our prebuilt
Telegram-specific libraries, in packaged mode.

| Criterion | Track A: upstream-compatible `Libraries` | Track B: packaged-mode kit |
|---|---|---|
| Qt | Upstream-patched static Qt, built by us (the dominant cost) | Official shared Qt, installed by the user; **we do not build or ship it** |
| Qt update upstream | Rebuild Qt (hours) | Change one version pin |
| Build root | `C:\TBuild` mandatory | Any path (CMake packages are relocatable by design) |
| `prepare.py` / cache keys | Fully compatible | Not used |
| Windows 7/8 | Supported | **Lost** |
| Upstream Qt patches | Included | **Missing**: possible bugs or behaviour differences |
| CRT | `/MT` (upstream default) | `/MD` |
| What we ship | All of `Libraries\win64` | tg_owt, tde2e, Rust libraries, and gaps vcpkg cannot fill (for example FFmpeg with upstream's feature set, rnnoise, the Telegram openal-soft fork) |
| Upstream support | Matches official CI | Unsupported on Windows; Linux-only upstream |
| Our CI cost per Qt bump | Highest | ≈ 0 |
| Licence burden | Qt and FFmpeg source obligations are ours | Qt's are not ours; obligations remain for what we ship |

**Design reuse.** Track B uses the same detection (§3.2), store and
manifest (§3.5–3.6), attestations (§3.10) and licence pipeline (§3.8). The
differences:

- Stage recipes cannot come from prepare.py, which builds `/MT` and
  non-relocatable outputs. They are **derived** recipes: the same pinned
  revisions and patches that prepare.py uses, read from it automatically, built
  with `/MD` and installed as CMake/pkg-config packages under a relocatable
  prefix. Drift from upstream is checked by comparing the revisions and patch
  hashes recorded in the two tracks' manifests.
- A `vcpkg.json` with a pinned `builtin-baseline` lists the generic libraries.
  We record the resolved port versions in the manifest; we do not ship them.
- The installer gets a `-Mode Packaged` switch. It checks the Qt version and
  ABI (`msvc2022_64`, `/MD`), downloads the kit to any folder, and prints the
  `CMAKE_PREFIX_PATH`, `PKG_CONFIG_PATH` and configure arguments to use.
- Validation builds tdesktop in packaged mode on a clean runner and runs a
  start-up smoke test. Results are published with an **experimental /
  unsupported upstream** label.

**Outcome.** Not pursued. The cost of a second `/MD` dependency chain, the
loss of upstream's Qt patches, and the lack of upstream testing outweigh the
saving on Qt builds, which Phase 0 suggests may be affordable anyway.
