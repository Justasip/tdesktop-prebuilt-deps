# Phase 0 – feasibility spike

> Run numbers in this document refer to the repository's original instance; its
> workflow run history was not carried over when the repository was recreated
> on 2026-12-10. The results are recorded here in full.

Goal: decide blocker **B2** of [PLAN.md](PLAN.md). Can upstream's own
dependency build for Windows x64 run on **free standard GitHub-hosted
runners** (4 vCPU, 16 GB RAM, 6 h per job), and how much disk, memory and
package space does it need? The main question is about **Qt** and **tg_owt**.

Decisions that apply to this phase (maintainer, 2026-12-09):

- Both Debug and Release will be supported. Phase 0 measures **Debug only**
  (`win.bat skip-release`, the mode upstream CI uses) first. The `full` mode is
  a second run of the same workflow.
- `C:\TBuild` is the mandatory build root for v1.
- Production will track upstream's **default branch** (`dev`; the `master`
  branch is stale and still selects Qt 5.15.17) every 6 h and rebuild only when
  dependency inputs change. Phase 0 resolves the default branch to one commit.

Priorities (maintainer, 2026-12-09, after packaged mode was rejected):

1. Preserve upstream's Qt patches and static-runtime (`/MT`) compatibility.
   Packages are built only by upstream's unmodified `prepare.py`.
2. Measure cold build time, peak disk and peak memory, especially for Qt and
   tg_owt.
3. Maximise compatibility with the unmodified preparation scripts.
4. Show that downloaded packages are reused without recompilation: every
   stage reports `SKIPPING`. The groups already restore earlier jobs' outputs
   at the same path; Phase 2 validation turns this into a hard assertion.
5. Zero infrastructure cost: standard free GitHub-hosted runners only.

Reference point (not a runner measurement): the maintainer's local
`prepare.py` run, including the new Qt, took about 32 min on an i7-12700F
(8 parallel jobs, 32 GB). By a naive 2–3× scaling, a 4-vCPU runner would need
about 1–1.5 h. This is a hypothesis for Phase 0 to confirm.

## What runs

Workflow: [`.github/workflows/phase0-feasibility.yml`](../.github/workflows/phase0-feasibility.yml).
It starts on a push that touches the Phase 0 files, or manually through
`workflow_dispatch` once the workflow is on the default branch. It uses the
`tdesktop_ref` and `mode` inputs.

```
setup (ubuntu: resolve commit, Qt version, SDK)
  └─ thirdparty   msys64 python NuGet jom gyp rust
       └─ base    patches lzma zlib mozjpeg openssl3 opus rnnoise regex gas-preprocessor
                  nv-codec-headers libwebp liblcms2 qt6_windows7 tg_angle
            ├─ qt      qt_<QT>
            ├─ media   dav1d openh264 libvpx libavif libjxl ffmpeg libheif
            │    └─ owt  tg_owt
            ├─ misc    openal-soft breakpad tde2e
            └─ rust    tlottie wallet-engine tinyasr tinylid tmath tmarkdown tdesktop_rust
reuse (windows, after all groups: clean runner + ThirdParty + every pruned package →
       unmodified `win.bat skip-release silent`; every stage should print SKIPPING)
asset-limit (ubuntu, independent: 1.95 / 2.05 GiB uploads to a draft release, then deleted)
summary (ubuntu: report)
```

On win64, `xz`, `libiconv`, `stackwalk` and `crashpad` have no Windows
commands, so they are not stages.

Each Windows job ([`phase0-group.yml`](../.github/workflows/phase0-group.yml)) does the following:

1. Frees disk with upstream's own cleanup list, creates `C:\TBuild` as a real
   directory (prepare.py keys hash `realpath`), and checks out tdesktop at the
   pinned commit together with its `cmake` submodule.
2. Applies the same `Windows-MSVC.cmake` Debug-flag patch as upstream, then sets
   up an x64 Native Tools environment with MSVC **14.44** and the SDK from
   `docs/building-win.md`.
3. Restores the outputs of earlier jobs (`.tar.zst` or `.tar.gz` workflow
   artifacts, extracted to the same absolute path).
4. Builds each stage separately with
   `win.bat skip-release silent <stage>`. This is upstream's script, run
   unchanged. Meanwhile `Monitor.ps1` samples C:/D: free space, physical
   memory, commit charge, pagefile, CPU and the largest process every 10 s.
5. Measures the size of the job's outputs. It then applies **upstream's prune
   command, read verbatim from the checked-out `win.yml`**, measures again, and
   packs the pruned result, which is the would-be release asset.

A stage killed by the 320-minute step timeout is still reported, because events
are written as they happen.

## Exit criteria (go/no-go)

| Criterion | Threshold |
|---|---|
| Every group's build step, Debug mode | < 5 h (1 h headroom under the 6 h job limit) |
| Peak disk | ≥ 5 GB free on C: at all times |
| Peak commit charge | < commit limit; pagefile growth noted |
| Largest pruned package | measured; split into < 1.9 GiB parts if needed |
| Release asset limit | the 1.95 GiB upload succeeds; record the 2.05 GiB result |
| Reuse without recompilation | every Libraries stage reports `SKIPPING` from the pruned packages; deviations from upstream's prune rule needed to achieve this are recorded |

If Qt or tg_owt does not meet the criteria, the fallbacks in PLAN.md §3.4
are evaluated in this order: the resumable executor, then a split of the
Debug and Release modes.

## Results

Filled in from the `phase0-report` artifact of each run.

| Run | Mode | tdesktop | Outcome |
|---|---|---|---|
| 48241896475 | skip-release | `1044202c` (dev) | thirdparty ✔ (~2.2 min of stages, 0.28 GiB `.tar.zst`); asset limit ✔ (1.95 GiB accepted, 2.05 GiB rejected); **base ✘ at openssl3**: `jom` missing, see B11 in PLAN.md. Fixed in the runner; rerun. |
| 48244263903 | skip-release | `1044202c` (dev) | **all groups ✔**. Whole graph 76 min wall (06:30–07:46 UTC); critical path thirdparty → base → qt. Details below. |
| 48254897541 | skip-release | `1044202c` (dev) | **all groups ✔, reuse ✔** (37/39 stages SKIPPING, 2 source-only stages re-cloned, nothing compiled). Second timing sample: qt 24.6 min, tg_owt 12.2, base 14.8, media 12.6. |
| 48268376319 | full (Debug + Release) | `1044202c` (dev) | qt ✔ 50.0 min, owt ✔ 19.2 min, base/media/rust ✔; **misc ✘ at breakpad**: Release builds `dump_syms`, which needs ATL (B13). Fixed with upstream's `SKIP_DUMPSYMS=1`; reuse skipped. |
| 48288581896 | full (Debug + Release) | `1044202c` (dev) | **all groups ✔, reuse ✔**. qt 49.3 min (34.4 GB disk growth, C: ≥ 15.6 GB free, 5.6 GB RAM), tg_owt 19.2 min, base 24.6, media 25.2, misc 7.0 (breakpad ✔ with `SKIP_DUMPSYMS=1`). Reuse: unmodified `win.bat silent` exit 0 in 4 s, 37/39 SKIPPING, the same two source-only stages re-cloned. Whole graph 113 min. |

## Verdict

Phase 0 is **go** for both Debug and Debug + Release on free standard
runners. Every exit criterion is met:

| Criterion | Debug | Debug + Release |
|---|---|---|
| Build step < 5 h | ✔ 24.6–30.9 min max (Qt) | ✔ 49.3–50.0 min max (Qt) |
| ≥ 5 GB free on C: | ✔ ≥ 31.6 GB | ✔ ≥ 15.2 GB (Qt; the only tight spot) |
| Commit charge | ✔ ≤ 5.3 GB | ✔ ≤ 6.0 GB |
| Largest package | ✔ 0.42 GiB | ✔ 0.65 GiB; no splitting needed |
| Release asset limit | ✔ 1.95 GiB accepted, 2.05 GiB rejected | – |
| Reuse without recompilation | ✔ 37/39 skipped, 0 compiled | ✔ 37/39 skipped, 0 compiled |

Carried into Phase 1:

1. Packaging keeps `gas-preprocessor` and `qt6_windows7`, which upstream's
   prune rule deletes, so an install is fully offline.
2. Builds set `SKIP_DUMPSYMS=1` (B13) and run prepare.py with the Windows
   PowerShell module path (B11).
3. Qt's disk margin in Debug + Release (≈ 15 GB) is watched per build; the
   remedy is a larger runner cleanup.

### Run 48268376319 (Debug + Release)

| Group | Build (min) | Peak disk growth (GB) | Min C: free (GB) | Peak RAM used (GB) | Peak commit (GB) | Pagefile peak (MB) | Pruned package (`.tar.zst`, GiB) |
|---|---:|---:|---:|---:|---:|---:|---:|
| thirdparty | 3.4 | 1.2 | 55.8 | 3.6 | 3.1 | – | 0.28 |
| base | 34.8 | 4.2 | 51.8 | 4.2 | 4.3 | 456 | 0.20 |
| media | 19.5 | 3.3 | 46.7 | 3.8 | 3.9 | 658 | 0.16 |
| rust | 4.0 | 1.5 | 48.5 | 4.4 | 4.6 | – | 0.04 |
| misc | ✘ (breakpad) | 0.7 | 52.2 | 4.4 | 4.1 | 212 | – |
| **qt** | **50.0** | **34.6** | **15.2** | **5.3** | **5.8** | 710 | **0.65** (31.5 → 1.82 GiB pruned) |
| **owt** | **19.2** | 1.7 | 46.2 | **5.0** | 4.9 | 435 | 0.11 (1.84 → 0.91 GiB pruned) |

Debug + Release roughly doubles the long stages (tg_angle 10.7 → 22.7 min,
openssl3 4.3 → 8.4) and Qt's disk use (19.7 → 34.6 GB growth). Qt is the only
group where disk matters: C: stayed at ≥ 15.2 GB free, above the 5 GB
threshold but with a third of the margin of Debug. If a future Qt grows, the
first remedy is a more aggressive runner cleanup before the build (D: cannot
be used because `C:\TBuild` is fixed).

### Run 48244263903 (Debug, Qt 6.12.1)

Per group. Build time is the `Build stages` step only; each job also spends
4–6 min on runner cleanup and checkout and ≤ 1.4 min unpacking inputs.
Samples are every 10 s, so stages shorter than that have no resource figures.

| Group | Build (min) | Peak disk growth (GB) | Min C: free (GB) | Peak RAM used (GB, of 16) | Peak commit (GB) | Pagefile peak (MB) | New output unpruned → pruned (GiB) | Pruned package (`.tar.zst`, GiB) |
|---|---:|---:|---:|---:|---:|---:|---|---:|
| thirdparty | 2.6 | 0.5 | 53.5 | 2.9 | 2.7 | 0 | 0.96 → (not pruned) | 0.28 |
| base | 17.5 | 1.9 | 54.1 | 4.5 | 4.2 | 102 | 2.47 → 0.75 | 0.11 |
| media | 14.6 | 2.9 | 51.1 | 4.0 | 4.0 | 398 | 2.79 → 0.55 | 0.14 |
| misc | 5.4 | 0.8 | 53.3 | 4.5 | 3.9 | 270 | 0.81 → 0.22 | 0.03 |
| rust | 5.5 | 1.4 | 52.4 | 4.8 | 4.6 | 204 | 1.47 → 0.18 | 0.04 |
| **qt** (qt_6.12.1) | **30.9** | **19.7** | **34.3** | **4.6** | **5.3** | 645 | 17.87 → 1.31 | **0.42** |
| **owt** (tg_owt) | **13.4** | 0.6 | 51.5 | **5.5** | 5.0 | 185 | 1.23 → 0.57 | 0.07 |

Longest single stages: qt 30.8 min, tg_owt 13.4, tg_angle 10.7, ffmpeg 6.1,
tdesktop_rust 5.3, openssl3 4.3. The largest process was `link` during Qt
(1.9 GB working set); `cl` processes never exceeded 0.5 GB.

Against the exit criteria (Debug):

| Criterion | Result |
|---|---|
| Build step < 5 h | ✔ longest 30.9 min (Qt) |
| ≥ 5 GB free on C: | ✔ minimum 34.3 GB (Qt); D: unused |
| Commit charge | ✔ peak 5.3 GB on a 16 GB machine; pagefile ≤ 645 MB |
| Largest pruned package | ✔ Qt 0.42 GiB compressed; no splitting needed in Debug |
| Release asset limit | ✔ 1.95 GiB accepted (HTTP 201, 60 s); 2.05 GiB rejected (HTTP 422) |
| Reuse without recompilation | ✔ in run 48254897541 (see below) |

Observations:

- Upstream's prune rule removes `gas-preprocessor` and `qt6_windows7`
  entirely (pruned size "–"). Both are source-only stages (a `git clone` of
  scripts and patches); the reuse run below shows the consequence.
- Resource limits are far from binding in Debug. Release (`full` mode) roughly
  doubles the Qt and tg_owt work and is the next measurement; Qt in Release
  plus Debug is expected to stay well under 2 h on one runner.
- All Debug pruned packages together are about 1.1 GiB compressed
  (0.81 GiB Libraries + 0.28 GiB ThirdParty).

Runner facts from the first run: image `win25-vs2026` 20261129.326.1, 4 CPU / 16 GB.
MSVC 14.44.35207 (cl 19.44.35230) is present alongside VS 2026, with SDK
10.0.26100.0, CMake 4.5.0 and Python 3.12.10. C: has 26.7 GB free at start and
54.2 GB after upstream's cleanup; D: has 220 GB free. Windows' built-in `tar`
supports `--zstd`.

### Reuse check (run 48254897541)

A clean runner restored `thirdparty` and all six `pruned-*` packages
(1.1 GiB compressed, unpacked in about 1.5 min) into `C:\TBuild` and ran the
unmodified `win.bat skip-release silent` with no stage names. prepare.py
exited 0 after 4 seconds:

- All 6 ThirdParty stages and 31 of 33 Libraries stages printed `SKIPPING`,
  including `qt_6.12.1`, `tg_owt`, `tg_angle`, `ffmpeg` and `tdesktop_rust`.
  The cache keys computed on the consumer runner matched the producer's.
- `gas-preprocessor` and `qt6_windows7` were re-cloned from GitHub, because
  upstream's prune rule deletes their directories. Nothing was compiled, and
  no later stage was invalidated (`depends:` does not cover them).

Conclusion: the pruned packages are reusable by the unmodified prepare
scripts. For a fully offline install, the packaging step should keep these two
small source directories that the prune rule drops (a recorded deviation from
upstream's rule, adding a few MB). The second run also shows run-to-run
variation of roughly 10–20% in build times (Qt 30.9 → 24.6 min).

