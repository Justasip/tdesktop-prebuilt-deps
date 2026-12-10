# How the packages are built

Everything runs in GitHub Actions on free runners; there is nothing to build
by hand. This page explains the pipeline, how to run it, and how to build in a
fork. The design and its reasoning are in [docs/PLAN.md](docs/PLAN.md); the
phase reports (docs/PHASE0–2.md) record measurements and decisions.

## Pipeline

```
detect.yml (every 6 h) ── upstream prepare inputs changed? ──> release.yml
release.yml:
  setup, index ─> plan ─> fetch ─> thirdparty ─> base ─> qt | media | misc | rust ─> owt
             ─> publish ─> validate (validate.yml)
                       └─> sources (sources.yml) ─> finalize (off by default)
```

| Step | What it does |
|---|---|
| **plan** (Windows) | Checks out tdesktop at the commit, computes every stage's cache key with upstream's own `prepare.py` code without building (`tools/keycalc.py`), turns keys, inputs and the toolchain into package IDs, and compares them with the store (`tools/plan.py`). Only stages whose package is missing are built |
| **build groups** (`build.yml`, Windows) | Restore the input packages a group needs, run upstream's `win.bat` for the group's stages, snapshot what each stage produced and pack it (`tools/snapshot.py`, `tools/package.py`). Groups follow `graph/win64.json` and run in parallel where the graph allows; Qt takes about 75 minutes, a full build from scratch about 2 h |
| **publish** (Linux) | Attests every new package file (build provenance), uploads new packages as draft releases `pkg/<stage>/<id12>` (the manifest fragment last, which marks a package complete), assembles the profile manifest (`tools/manifest.py`), attests it and drafts the profile release `win64/upstream/<mode>/<sha12>` with the installer |
| **validate** | Installs the draft profile on a fresh runner, requires `win.bat` to skip every packaged stage, builds Telegram Desktop (Debug) and checks its imports |
| **sources** (Linux) | Attaches complete corresponding source, notices and a licence report to every package (`tools/sources.py`, LICENSES.md), attested; writes the profile's SPDX SBOM (`tools/sbom.py`), validates it with `spdx-tools` and attests it against the manifest |
| **finalize** | Publishes the store releases (as prereleases) and the profile (as latest). Refuses unless every package has a clean licence report |

Packages are content-addressed: a package ID depends only on the stage's
upstream cache key, its input packages, the ThirdParty tools and the
toolchain. A new tdesktop commit that changes nothing a stage depends on
reuses its package, so most new profiles rebuild only a few stages or none.

## Running it

**Actions → Release → Run workflow**, with:

| Input | Default | Meaning |
|---|---|---|
| `tdesktop_repo` | upstream | Repository to build for (a fork works, see below) |
| `tdesktop_ref` | `HEAD` | Branch, tag or commit; `detect.yml` passes exact commits |
| `mode` | `full` | `full` (Debug and Release) or `skip-release` (Debug only) |
| `force` | | Stages or groups to rebuild although stored; `all` for everything |
| `publish` | on | Create the draft releases |
| `validate` | on | Validate the draft profile |
| `finalize` | **off** | Publish after validation |

Other workflows: **Detect** (`detect.yml`, with a dry-run option),
**Validate** and **Sources** (both for an existing profile tag), **Tests**
(`tests.yml`, unit tests of `tools/`; run locally with
`python3 -m unittest discover -s tests`).

## Building in a fork

1. Fork this repository (public, so runners are free) and enable Actions.
2. Run **Release** with `tdesktop_repo` set to your tdesktop fork if needed.
   A fork with its own `prepare.py` changes gets its own keys and packages.
   Its graph (`graph/win64.json`) must still match: the plan job's graph check
   fails with a clear message if a stage is missing or its inputs changed.
3. Install with `-Repository <you>/tdesktop-prebuilt-deps`.

The build root `C:\TBuild` and the MSVC 14.44 toolset are fixed (docs/PLAN.md,
B1 and B5). The workflows install nothing that a GitHub-hosted runner does not
have, apart from what upstream's `prepare.py` itself downloads.

## Reproducing one package locally

Each package's `_build/BUILD.txt` (inside its source archive) records the
repository, commit, submodules, patches and the exact commands. To rebuild a
stage the same way: set up `C:\TBuild` as in INSTALL.md with the profile's
tdesktop commit, install the stage's input packages (the manifest's `inputs`)
with `-Stage`, and run `win.bat` for that stage. Its cache key in
`C:\TBuild\Libraries\win64\cache_keys` should equal the manifest's.
