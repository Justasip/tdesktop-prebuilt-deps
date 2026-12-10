# Phase 1: planner and builder

> Run numbers in this document refer to the repository's original instance; its
> workflow run history was not carried over when the repository was recreated
> on 2026-12-10. The results are recorded here in full.

Status: **complete**. All three acceptance runs passed (§4): a full build into
draft store releases, a no-op rerun, and a forced `qt` rebuild from store
inputs.

Scope (PLAN §6): upstream profile, full mode; `keycalc.py` with keys proven
equal to the real ones, `snapshot.py`, `package.py`, `graph/win64.json` with an
automatic graph check, the reusable `build.yml`, the manifest schema. Output:
draft store releases.

## 1. Components

| File | Role |
|---|---|
| `graph/win64.json` | Job groups, curated build inputs per stage, stages that write `local/`, stages the upstream prune deletes (`keep_unpruned`), extra tools (rust) |
| `tools/keycalc.py` | Executes the pinned upstream `prepare.py` with `runStages()` replaced by a hook. Materialises only key inputs (`patches`, `qt6_windows7`, the Python venv, `cache_keys/opus`) and writes every stage key, its command text and its `depends:` file hashes to `keys.json` |
| `tools/plan.py` | Graph check, package IDs, store lookup, build set and restore lists per group; GitHub outputs and a step summary |
| `tools/snapshot.py` | Before/after snapshots, ownership diffs (top-level entries and `local/` files), resolved source revisions |
| `tools/package.py` | Upstream prune, per-stage `tar.zst`, split at 1.9 GiB, SHA-256s, manifest fragment; `restore` verifies and unpacks packages in prepare order |
| `tools/store.py` | Store index, fetch of draft assets, draft store releases, draft profile release (stdlib only) |
| `tools/manifest.py` | Assembles `manifest.json` from fragments and validates it against `schemas/manifest.schema.json` |
| `ci/build/*.ps1` | Runner preparation, toolchain fingerprint, stage builder with the key check |
| `.github/workflows/build.yml` | Reusable: builds one group, packs each built stage |
| `.github/workflows/release.yml` | Orchestrator (dispatch only in Phase 1) |

## 2. Rules

- **Package ID** = `sha256` of a canonical JSON object: format version, stage
  name, upstream stage key, package IDs of the graph inputs, ThirdParty stage
  keys of the tools used (msys64, python, NuGet, jom, gyp, plus rust for the
  rust group), and the toolchain fingerprint (VC tools version, Windows SDK,
  CMake, Python). The runner image version is recorded in each fragment but not
  hashed: image updates alone do not rebuild everything.
- **Build set**: stages whose `pkg/<stage>/<id12>` tag is absent, plus
  everything downstream (IDs chain), plus names given in `force`.
- **Restore**: within a group the builder rebuilds the same-group inputs of
  any built stage; inputs from other groups are restored, transitively, from
  this run's `pkg-<group>` artifacts or from store packages fetched by an
  ubuntu job. ThirdParty is built in-run whenever anything builds and passed as
  a one-day artifact; it is never released.
- **Key check**: after each stage, `cache_keys/<stage>` must equal the planned
  key (exit code 98), and `package.py` checks it again when packing and
  restoring. This is the continuous form of the requirement that keycalc's keys
  equal the real keys.
- **Prune**: the exact `find` arguments of upstream's `win.yml` prune step,
  except that `keep_unpruned` stages (gas-preprocessor, qt6_windows7, which the
  prune deletes entirely but later stages read) are kept.

## 3. Deviations from PLAN §3

| PLAN | Phase 1 | Reason |
|---|---|---|
| Separate `plan.yml` | Plan job inside `release.yml` | One run carries the plan to the builders as an artifact |
| Profile tag `win64/<profile>/<sha12>` | `win64/<profile>/<mode>/<sha12>` | Full and skip-release profiles of one commit coexist |
| Runner image in the fingerprint | Recorded only | Weekly image updates would rebuild everything; the VC/SDK/CMake/Python versions are what change outputs |
| Store reads from the Windows jobs | Separate ubuntu `index`/`fetch`/`publish` jobs | Draft releases are visible only with push access; Windows build jobs keep `contents: read` |
| Restore unpruned in-run outputs | Every package is pruned, in-run and stored alike | One restore path; the first runs show whether pruned inputs suffice |

## 4. Results

Upstream `telegramdesktop/tdesktop` at `0daf093773c0` (Qt 6.12.1), mode `full`,
`windows-2025` runners, MSVC 14.44.35207, SDK 10.0.26100.0.

### 4.1 Full build (run 48374248479)

| Job | Wall time | Notes |
|---|---|---|
| plan | 0:52 | keycalc: 39 stage keys in ~15 s |
| thirdparty | 12:35 | |
| base | 35:59 | 14 stages |
| qt | 48:23 | build step 41:17 |
| media | 28:04 | 7 stages |
| misc | 11:49 | |
| rust | 11:27 | |
| owt | 48:03 | after media |
| publish | 2:52 | 33 drafts + profile |
| **total** | **2:08:50** | after the run left the queue |

- Every stage's written `cache_keys/<stage>` equalled keycalc's key (checked by
  the builder and again by the packer): **keycalc reproduces the real keys.**
- 33 draft store releases, 1.27 GiB in total, no archive needed splitting.
  Largest: `qt_6.12.1` 661 MiB (3.6 GiB unpacked, 14 197 files), `tg_angle`
  157 MiB, `tg_owt` 111 MiB, `libjxl` 76 MiB.
- Draft profile release `win64/upstream/full/0daf093773c0` with
  `manifest.json` (valid against the schema) and its `.sha256`.
- Pruned in-run packages were sufficient inputs for every downstream group
  (qt, media, misc, rust, owt).
- libjxl contains 13 symbolic links (brotli's `research/dictionary.bin`, 12
  benchmark scripts). They are not packed and are listed as fragment warnings.

### 4.2 No-op rerun (runs 48405284930, 48422508288, 48422952631)

Plan found all 33 package IDs stored; no build job ran; publish rebuilt the
manifest from the stored fragments in under 2 minutes. Package IDs were
identical to 4.1 although the runner image had moved from 20261129.326.1 to
20261207.335.1 between the runs, confirming that image updates alone do not
trigger rebuilds.

### 4.3 Forced `qt` rebuild from store inputs (run 48405775182)

`force=qt` built only `qt_6.12.1`; its 7 inputs came from the draft store via
the `fetch` job (14 s) and unpacked in 63 s. The build step took 68:30 (41:17
in 4.1, 49–50 min in Phase 0: runner speed varies by up to ~65 %; the job
still fits the 6 h limit with a wide margin). The rebuilt package got the same
package ID, so publish kept the stored release.

### 4.4 Issues found and fixed

| Issue | Fix |
|---|---|
| keycalc: `prepare.py` imports sibling modules (`msvc`) | Put its directory first on `sys.path`, as `python prepare.py` does |
| Graph check: libjxl installs into `local/` | Marked `installs_local` (the check worked as intended) |
| Packing: dangling symbolic link in libjxl's brotli | Pack regular files only; record skipped links |
| A failed group discarded the packages of the groups that succeeded | Publish stores every finished group's packages; the manifest still needs all groups |
| A cancel request left a reusable-workflow job running and holding the `store` concurrency slot | Force-cancel (operational note) |
| Recreating the profile draft once failed with 403 "Resource not accessible by integration" | Drafts no longer set `target_commitish`; deleting a missing draft is not an error. Replace path verified twice afterwards; the root cause of the single 403 is not established |

### 4.5 Open points for Phase 2

- `release.yml` is dispatch-only; `detect.yml` (cron) dispatches it.
- Validation by a tdesktop build from these packages (B3), installer,
  licences, attestations, publishing the drafts.
- A second full run on a later upstream commit would show the incremental
  path for a real upstream change (only stages with new keys rebuild).
