# Phase 2: installer, validation, publishing

Status: **in progress**. The installer and validation are done and pass;
publishing is implemented but switched off until licence compliance (PLAN B3)
is in place.

| # | Item (PLAN §6) | State |
|---|---|---|
| 1 | Installer `installer/Install-TDesktopDeps.ps1` | done (§1) |
| 2 | Validation `validate.yml` | done, passes (§2, §4) |
| 3 | Publishing a validated profile (`finalize`) | implemented, off by default (§3) |
| 4 | `detect.yml` (cron every 6 h) | done (§3.1) |
| 5 | Licences and source bundles (B3) | implemented, policy under review; gates the first public release (§3.2) |
| 6 | Attestations and SBOM | implemented (§3.3) |
| 7 | `gc.yml` | open |
| 8 | `INSTALL.md`, `BUILDING.md`, `SECURITY.md`, `LICENSES.md` | done |

## 1. Installer

Windows PowerShell 5.1 and PowerShell 7 (both are exercised by validation).
It runs nothing it downloads and changes nothing until every check passes.

Checks, in this order:

- Windows x64; `curl.exe` and `tar.exe` from System32 (tar must read zstd;
  verified on Windows Server 2025).
- The manifest: from `-ManifestPath`, `-ManifestUrl`, `-Profile <tag>` or the
  latest profile release; verified against `manifest.json.sha256` when present.
- Build root equals the manifest's (`C:\TBuild`); anything else is refused,
  because upstream's cache keys contain absolute paths (B1).
- MSVC via vswhere: 14.44 must be installed; a build older than the manifest's
  is refused, a different newer one is a warning. The manifest's Windows SDK
  must be present. Git and Python on `PATH`; a different Python version is a
  warning (dav1d, openh264, liblcms2 and breakpad would rebuild).
- With `C:\TBuild\tdesktop` present, its `prepare.py` must have the manifest's
  SHA-256 (`-Force` accepts a mismatch).
- Stages already installed with the same cache key are skipped; a stage
  present with another key or incomplete needs `-Force`.
- Free disk: downloads + joined archives + unpacked size + 2 GiB.

Install: download (or copy from `-Offline <dir>`) with resume, verify each
part, join, verify the archive, unpack into `Libraries\win64.staging`, check
the packed cache key, then move each stage into place in prepare order with
its cache key written last, so an interrupted install never leaves a stage
that looks complete. `Libraries\win64\prebuilt-manifest.json` records what was
installed. Options: `-WhatIf`, `-Stage`, `-Force`, `-KeepDownloads`, `-Token`
(draft releases, which have no public download URL).

Deviations from PLAN §3.9: attestation verification is `-VerifyAttestation`
(the manifest only, §3.3); the optional local keycalc run and
the "closest profiles" listing are not implemented (a mismatched `prepare.py`
stops the install with the profile's tdesktop commit instead).

## 2. Validation (`validate.yml`)

Called by `release.yml` for every new draft profile, or dispatched by hand
with a profile tag.

1. ubuntu, `contents: write` (drafts need push access): fetch the profile
   manifest and every package asset it lists, each checked against the
   manifest (`store.py fetch-profile`).
2. Fresh `windows-2025`, `contents: read`: upstream's disk cleanup,
   `C:\TBuild`, tdesktop at the profile commit with submodules, the CMake
   `/Zi` patch, MSVC 14.44 with the documented SDK.
3. The installer must parse in both PowerShell editions; it then installs
   under Windows PowerShell 5.1 with `-Offline`, and a second run under
   PowerShell 7 must report nothing to do.
4. `win.bat silent` must print `SKIPPING` for every Libraries stage in the
   manifest (`ci/validate/Test-Prepare.ps1`). ThirdParty tools may build. The
   check stops `win.bat` at the first packaged stage that would build.
5. tdesktop is configured and built (Debug) with upstream CI's options
   (`TDESKTOP_API_TEST`, warnings as errors, crash reports and autoupdate on).
6. Smoke test (`ci/validate/Test-Binary.ps1`): `Telegram.exe` and `Updater.exe`
   exist and import only DLLs that Windows provides.

Deviations from PLAN §3.7: the build uses two compiler processes
(`CL_MPCount=2`; §4); no Release build of tdesktop yet; the binary is not
started (tdesktop has no headless test flag).

## 3. Publishing

`release.yml` now runs `validate` after `publish` for every new draft profile
(input `validate`, default on). A profile that is already published is left
alone and not validated again. The draft profile release carries the
installer next to `manifest.json`.

`finalize` (input, **default off**) runs only after validation passes:
`store.py finalize` publishes every store release the manifest lists (they
stay prereleases, so none becomes "latest"), then the profile release as the
latest release, with notes that link the validating run. It stays off until
the licence work (item 5) is done: the repository is public, and binaries
with GPL-3.0 parts (tinyasr and tinylid in `tdesktop_rust`) and LGPL parts may
not be distributed without their corresponding source.

### 3.1 Detecting upstream changes (`detect.yml`)

Every six hours `tools/detect.py` fingerprints upstream's head: the git tree
hash of `Telegram/build/prepare/` (prepare.py, the modules it imports and
`breakpad/CMakeLists.txt`; the patches and Qt Windows 7 revisions are pinned
inside prepare.py) plus the SDK version in `docs/building-win.md`. It reads
them from a blobless shallow fetch, which takes about a second.

The baseline is the newest `release.yml` run for an exact commit, recognised by
its title `Release <sha40> (<mode>)` (release.yml's `run-name`). If the
fingerprint differs, detect dispatches release.yml for that commit. It waits
while a release run is queued or running, and it does not retry a failed run:
it reports it in the summary. Manual runs with a branch name (`HEAD`) are not a
baseline, so the first scheduled check after one dispatches once more; that run
finds everything stored.

Not covered: runner image updates that change the MSVC minor version. They
change every package ID and are picked up by the next dispatched run.

### 3.2 Licences and corresponding source (B3)

`sources.yml` (called by release.yml after `publish`, or run by hand for a
profile) runs `tools/sources.py` on Linux for every stage whose store release
has no licence report yet. The inputs are what the manifest records: the
repository, commit and submodules of each stage, and the commands prepare.py
ran. For each stage it attaches three files to the stage's store release:

| File | Contents |
|---|---|
| `<stage>-<id12>-src.tar.zst` | The sources at the recorded commit, with the submodules the build initialised and prepare.py's sparse cone; `_build/BUILD.txt` (revisions, cache key, package ID, commands), the patch files the stage names (checked against the hashes in the manifest), and for `tdesktop_rust` the generated crate, `cargo vendor` of every locked crate (including the wallet-engine bindgen tool) and `rust-src` of the pinned toolchain, since std is compiled in with build-std. Sources are pristine: the commands apply the patches, as in the build. Split like packages above 1.9 GiB. |
| `<stage>-<id12>-NOTICES.txt` | The licence texts found (repository and submodule roots, `LICENSES/` folders, vendored crates), with duplicates folded |
| `<stage>-<id12>-licenses.json` | Declared licence, detected licences per file, crate licences, errors and warnings; uploaded last, so it marks the stage's sources complete |

The profile release gets `THIRD_PARTY_NOTICES.txt`, all stages' notices in one
file.

`licenses/policy.json` declares each stage's licence as an SPDX expression and
lists the licences that may be redistributed. A stage fails if it is missing
from the policy, if its declared licence is not allowed, if it has no licence
file and no recorded reason, or if a vendored crate's licence is not allowed.
What the scanner detects is reported next to what is declared; differences are
warnings for review. `store.py finalize` refuses to publish a profile unless
every stage has a licence report without errors, and release.yml runs
`finalize` only after `sources` succeeds.

Findings so far:

- **tinylid** at the pinned commit (`dc720ee`) has no licence file and no
  `license` field. Upstream added a GPL-3.0-or-later `LICENSE` later
  (`64739ce`, 2026-12-09). The policy declares GPL-3.0-or-later and the bundle
  carries that later licence text (`license_from`).
- A scan of all 33 stages of tdesktop 0daf093773c0 passes the policy (bundles
  total about 400 MiB; libjxl 111, qt 60, openh264 57, openssl3 43). The 270
  vendored crates are permissive (MIT, Apache-2.0, BSD, Unicode-3.0, ISC,
  Unlicense) or MPL-2.0 (uniffi, unicode-linebreak).
- Licence audit with upstream evidence (2026-12-10). The policy now keeps
  three scopes apart: `license` (compiled code), `package_only` (files the
  package carries but does not compile, such as headers) and `also_present`
  (source archive only). Each decision lists its sources as `evidence`, typed
  explicit, inferred, provenance or build; `license_from` may name several
  texts. LICENSES.md, "Licence evidence", has the table. Results:
  - Resolved by build evidence:
    - **libavif** is `BSD-2-Clause AND BSD-3-Clause`: with
      `-DAVIF_LIBYUV=OFF` it compiles its copy of libyuv's scaling code.
    - **libjxl** is `BSD-3-Clause AND MIT AND (Apache-2.0 OR BSD-3-Clause)`:
      skcms, brotli and highway are compiled in; lcms, libpng, zlib and
      libjpeg-turbo are not, and plugins are off.
    - **libheif** is `LGPL-3.0-or-later`, and the package also carries the
      MIT `heif_cxx.h` header.
  - **Qt**: the build generated Qt's native SBOM (on by default). The
    installed documents are pruned, but the build tree keeps the per-package
    fragments. `tools/qt_components.py` turns them into
    `licenses/qt_6.12.1-components.json` (52 components).
  - **qt6_windows7**: `LGPL-3.0-only AND BSD-3-Clause`. The KDE
    `FindEGL.cmake` notice is kept, and its licence text is added to the
    source archive.
  - Open review items, which keep `finalize` blocked until a maintainer clears
    them in the policy:
    - tinylid: no permission covers `dc720ee`.
    - qt6_windows7: desktop-app's own patches, and the upstream commits of the
      imported ones.
    - tg_angle: desktop-app's changes, kept separate from ANGLE's BSD code.
    - Qt: compiled components with licences outside the allowlist.
  - desktop-app/patches was accepted by the maintainer on 2026-12-10. That is
    a decision on inferred licensing: patches#135 gives provenance only.
  - The new `license_from` text and evidence lines reach the source archives
    when their stages are bundled again (`sources.yml` with `force`).
- The Windows runners check out with `core.autocrlf=true`, so the build hashed
  CRLF patch files; the patch check accepts either line ending.

### 3.3 Attestations and SBOM

Build provenance (`actions/attest-build-provenance`, SLSA provenance signed
through Sigstore and stored by GitHub) for:

| Subjects | Job |
|---|---|
| Every file of every package built in the run (archive parts, fragments) | `release.yml` publish, before the upload |
| `manifest.json`, `manifest.json.sha256`, `Install-TDesktopDeps.ps1` | `release.yml` publish, before the profile release |
| Source archives, notices and licence reports | `sources.yml`, before they are attached |

`tools/sbom.py` writes `sbom.spdx.json` (SPDX 2.3 JSON) from the manifest and
the stage licence reports: a root package for the profile (checksum = the
manifest's SHA-256), one package per stage (version and `git+<url>@<commit>`
from the recorded source revision, archive SHA-256, declared licence, package
ID and cache key in the comment, a purl for GitHub sources), `DEPENDS_ON` for
manifest inputs, and every vendored crate of `tdesktop_rust` (crates.io URL,
`pkg:cargo` purl, licence). Its output is deterministic (creation time = the
manifest's `generated`). `sources.yml` validates it with `spdx-tools` 0.8.5,
attests it against `manifest.json` (`actions/attest-sbom`) and attaches it to
the profile; `tests.yml` validates the fixture SBOM the same way. The real
profile gives 33 stage packages, 270 crates and 343 relationships (254 KB).

The installer's `-VerifyAttestation` runs `gh attestation verify` on the
manifest against `-Repository` and its `release.yml`; the manifest pins every
part by SHA-256, so per-part verification adds nothing and would fail for
packages built before this item.

The 33 packages of run 48476853497 predate attestations. Before the first
public release, either rebuild them (`force=all`) so that every file has an
attestation, or accept that only manifests and later packages have one.

## 4. Results

Profile `win64/upstream/full/0daf093773c0` (tdesktop `0daf093773c0`,
Qt 6.12.1), validation run 48466191142 in the repository's original instance.

| Step | Result | Time |
|---|---|---|
| Fetch profile and 33 packages (ubuntu) | all checksums match | – |
| Runner preparation; tdesktop submodules | | 3:48; 0:40 |
| Install, Windows PowerShell 5.1, `-Offline` | 33 stages | 1:17 |
| Second install, PowerShell 7 | nothing to do | 0:01 |
| `win.bat silent` | **33/33 Libraries stages SKIPPING**; ThirdParty built | 2:18 |
| Configure tdesktop | | 0:45 |
| Build tdesktop (Debug, `CL_MPCount=2`) | success | 52:35 |
| Smoke test | `Telegram.exe` 601.5 MiB, 40 imports, all from Windows; `Updater.exe` 1.4 MiB, 7 imports | 0:02 |

Free space on C: after the build: **5.8 GB** (D: 220 GB). This is the tightest
margin seen so far (§6).

### 4.1 Full build and validation in the recreated repository

Release run 48476853497 (2026-12-10, tdesktop `0daf093773c0`, full mode,
`finalize` off) built every stage from an empty store and validated the
result, 3 h 29 min end to end:

| Job | Time |
|---|---|
| plan; thirdparty; base | 1 min; 10 min; 39 min |
| misc; rust; media; qt; owt (after media) | 16; 12; 32; 76; 42 min |
| publish (33 draft store releases, draft profile) | 2 min |
| validate | 1 h 20 min |

All 33 package IDs equal those of the Phase 1 manifest built in the original
instance, so the IDs carry over between repositories and runs. Validation gave
the same results as above: install in 1:44, the second install changed
nothing, **33/33 stages SKIPPING** (188 s), the Debug build succeeded in
1:08:41, `Telegram.exe` 601.5 MiB with 40 imports from Windows only, and
5.9 GB free on C:.

## 5. Issues found and fixed

| Issue | Fix |
|---|---|
| First tdesktop build failed after 42 min with `C1060: compiler is out of heap space` on the largest translation units (`gen\scheme.h`, emoji resources, wallet code): four compilers at once exhaust 16 GB | `CL_MPCount=2` |
| `validate` was skipped when no build group ran: a skipped ancestor skips its dependents | `!cancelled()` in the `validate` and `finalize` conditions |
| A stored stage rebuilt in a run (`force`, same-group inputs) made the manifest describe the rebuilt archive, not the retained release | The manifest always uses the stored fragment of a stored stage |
| An interrupted upload left a release without its fragment, which counted as stored forever | Releases without their fragment are incomplete: the planner rebuilds them, `publish` replaces them |
| Mode-independent stages share one package across `full` and `skip-release`, but the manifest rejected a fragment of the other mode | The manifest accepts them; the cache key guarantees identical commands |

The last three were found by an automated review of the Phase 1 pull request.

## 6. Open points

- **Disk on C:** 5.8–5.9 GB were left after a Debug build of tdesktop.
  Validation now builds in `D:\tdesktop-out` through a junction at
  `C:\TBuild\tdesktop\out` (only `C:\TBuild\Libraries` and the tdesktop
  sources must stay on C:). Validation run 48506401609 with this layout passed
  (Debug build 1:09:12) and left **29.3 GB free on C:** instead of 5.9 GB.
- Release build of tdesktop (weekly or on demand) and starting the binary.
- Item 7 above; the first run with attestations (item 6). The licence policy (item 5) needs a human review of the
  stages listed in §3.2 before `finalize` is turned on.
