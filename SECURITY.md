# Security

## Reporting a problem

Report vulnerabilities privately through GitHub: **Security → Report a
vulnerability** in this repository. Please do not open a public issue for
something that could harm users before it is fixed: a package that does not
match its manifest or source, a way to make the installer run or overwrite
something it should not, or a workflow that could be abused to publish
tampered packages.

Problems in the dependencies themselves (Qt, FFmpeg, OpenSSL and so on) belong
to those projects; once upstream Telegram Desktop updates a pin, a new profile
follows within hours (`detect.yml`). Tell us if a published profile contains a
version with a known vulnerability that upstream has already moved past.

## What you can rely on

- **Packages are built only by this repository's GitHub Actions workflows**, on
  GitHub-hosted `windows-2025` runners, from upstream's unmodified `prepare.py`
  at the tdesktop commit the profile names. No package is built or uploaded by
  hand.
- **Every file is checked by SHA-256.** The profile manifest lists the size and
  SHA-256 of every package part and archive; the installer refuses anything
  that does not match, and checks that each archive contains the cache key the
  manifest expects before installing it.
- **The installer runs nothing it downloads.** It uses only Windows' own
  `curl.exe` and `tar.exe`, makes no change before all checks pass, and writes
  only under the build root (`C:\TBuild\Libraries`) and a temporary folder.
- **Every profile is validated before it is published**: installed on a fresh
  runner, upstream's `prepare.py` must skip every packaged stage, Telegram
  Desktop must build against the packages, and its binaries may import only
  Windows DLLs.
- **Complete corresponding source** is published next to every package
  (LICENSES.md), so a package can be compared with, or rebuilt from, the
  source it claims.
- **Signed build provenance.** Every package file, source archive and profile
  file built since attestations were added (docs/PHASE2.md, item 6) has a
  GitHub artifact attestation (Sigstore-signed SLSA provenance) naming the
  workflow, commit and run that produced it. Check one with
  `gh attestation verify <file> --repo Justasip/tdesktop-prebuilt-deps`; the
  installer does it for the manifest with `-VerifyAttestation`, and the
  manifest pins every part by SHA-256.
- **SBOM.** Each profile release carries `sbom.spdx.json` (SPDX 2.3): every
  package with its source revision, archive checksum, declared licence and
  inputs, and every vendored Rust crate. It is attested against the profile's
  `manifest.json`.
- Workflows pin every third-party action to a full commit SHA and use the
  least token permissions each job needs; only the jobs that write releases
  can write.

## Limits

- The manifest and its `.sha256` come from the same release, so they protect
  against corruption, not against someone who can change this repository's
  releases; an attestation does. It proves which workflow run of this
  repository built a file, not that the workflow or its inputs are free of
  faults: trust still rests on this repository's workflows, upstream's
  sources and GitHub's runners.
- Packages built before attestations were added have none; a profile that
  reuses them fails a per-file check for those files. The manifest of a newer
  profile is attested and pins them by SHA-256.
- Builds are not bit-for-bit reproducible: upstream fetches some sources by
  branch or tag, and timestamps differ. Package identity follows upstream's
  cache keys plus the toolchain (docs/PLAN.md, B6).
- Upstream's own downloads during the build (git clones, release archives,
  MSYS2 packages) are trusted as upstream trusts them; `prepare.py` verifies
  some of them by hash, not all.
