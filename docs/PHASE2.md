# Phase 2: installer, validation, publishing

Status: **in progress**. The installer and validation are done and pass;
publishing is implemented but switched off until licence compliance (PLAN B3)
is in place.

| # | Item (PLAN §6) | State |
|---|---|---|
| 1 | Installer `installer/Install-TDesktopDeps.ps1` | done (§1) |
| 2 | Validation `validate.yml` | done, passes (§2, §4) |
| 3 | Publishing a validated profile (`finalize`) | implemented, off by default (§3) |
| 4 | `detect.yml` (cron every 6 h) | open |
| 5 | Licences and source bundles (B3) | open; gates the first public release |
| 6 | Attestations and SBOM | open |
| 7 | `gc.yml` | open |
| 8 | `INSTALL.md`, `BUILDING.md`, `SECURITY.md`, `LICENSES.md` | open |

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

Deviations from PLAN §3.9: attestation verification (`gh attestation verify`,
`-RequireAttestation`) waits for item 6; the optional local keycalc run and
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

- **Disk on C:** 5.8–5.9 GB left after a Debug build of tdesktop. If upstream
  grows, validation can run out of space; options are more cleanup or moving
  the tdesktop build tree (`out`) to D: (only `C:\TBuild\Libraries` and the
  tdesktop sources must stay on C:).
- Release build of tdesktop (weekly or on demand) and starting the binary.
- Items 4–8 above.
