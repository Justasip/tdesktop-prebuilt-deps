# Licences

This repository's own code (workflows, tools, installer, docs) is under the
MIT licence in [LICENSE](LICENSE). The **packages** it publishes are builds of
third-party projects, each under its own licence, which the MIT licence does
not change. This page says what they are, where the
corresponding source is, and what that means for you.

## Copyleft parts

| Component | Licence | Why it matters |
|---|---|---|
| tinyasr, tinylid (in `tdesktop_rust.lib`) | GPL-3.0-or-later | Statically linked: whoever distributes a program built with them must offer its complete corresponding source under the GPL. Telegram Desktop itself is GPL-3.0 (with an OpenSSL exception) |
| Qt 6 (qtbase, qtsvg, qtimageformats, qtshadertools) | LGPL-3.0-only | Linked statically, so the LGPL's relinking requirement applies to anything distributed with it; Telegram Desktop meets it by being open source |
| FFmpeg | LGPL-2.1-or-later | Configured without `--enable-gpl`, `--enable-version3` and `--enable-nonfree` (`patches/build_ffmpeg_win.sh`) |
| libheif | LGPL-3.0 | |
| openal-soft | LGPL-2.0-or-later | |
| gas-preprocessor | GPL-2.0-or-later | A build tool (Perl script); nothing of it is linked |
| Vendored Rust crates | MPL-2.0 (uniffi, unicode-linebreak) | File-level copyleft; their source is in the `tdesktop_rust` source archive |

Everything else is under permissive licences (MIT, BSD, Apache-2.0, Zlib,
BSL-1.0, IJG, ISC, Unicode-3.0) or in the public domain (LZMA SDK).

## Where the source is

Every package release `pkg/<stage>/<id12>` carries, next to the package:

| File | Contents |
|---|---|
| `<stage>-<id12>-src.tar.zst` | The complete corresponding source: the stage's sources at the exact commit it was built from (with the submodules it used), the patch files and build commands (`_build/BUILD.txt`), and for `tdesktop_rust` every vendored crate and the Rust standard library source |
| `<stage>-<id12>-NOTICES.txt` | The licence texts |
| `<stage>-<id12>-licenses.json` | The declared licence, the licences found per file and per crate, and the check result |

Each profile release carries `THIRD_PARTY_NOTICES.txt`, the notices of all its
packages in one file. The archives are made by `tools/sources.py`
(docs/PHASE2.md §3.2); extract them with `tar --zstd -xf` (or `zstd -d` then
`tar -xf`).

If you redistribute a program built with these packages, you take on the
obligations above yourself: passing on these source archives (or offering
them) is the simplest way to meet them.

## Per package

The declared licence is checked against the allowlist in
[licenses/policy.json](licenses/policy.json) for every package before a
profile can be published. A package marked *review* has an open question,
and **no profile is published while any remains**.

| Package | Licence (SPDX) | Review |
|---|---|---|
| patches | `LicenseRef-patches` | |
| lzma | `LicenseRef-public-domain` |  |
| zlib | `Zlib` |  |
| mozjpeg | `IJG AND BSD-3-Clause AND Zlib` |  |
| openssl3 | `Apache-2.0` |  |
| opus | `BSD-3-Clause` |  |
| rnnoise | `BSD-3-Clause` |  |
| gas-preprocessor | `GPL-2.0-or-later` |  |
| dav1d | `BSD-2-Clause` |  |
| openh264 | `BSD-2-Clause` |  |
| libavif | `BSD-2-Clause` | yes |
| libwebp | `BSD-3-Clause` |  |
| libjxl | `BSD-3-Clause` | yes |
| libvpx | `BSD-3-Clause` |  |
| liblcms2 | `MIT` |  |
| nv-codec-headers | `MIT` |  |
| regex | `BSL-1.0` |  |
| ffmpeg | `LGPL-2.1-or-later` |  |
| libheif | `LGPL-3.0-only` | yes |
| openal-soft | `LGPL-2.0-or-later` |  |
| breakpad | `BSD-3-Clause` |  |
| qt6_windows7 | `LGPL-3.0-only` | yes |
| tg_angle | `BSD-3-Clause` | yes |
| qt_6.12.1 | `LGPL-3.0-only` | yes |
| tg_owt | `BSD-3-Clause` |  |
| tde2e | `BSL-1.0` |  |
| tlottie | `MIT` |  |
| wallet-engine | `MIT OR Apache-2.0` |  |
| tinyasr | `GPL-3.0-or-later` |  |
| tinylid | `GPL-3.0-or-later` | yes |
| tmath | `MIT` |  |
| tmarkdown | `MIT` |  |
| tdesktop_rust | `GPL-3.0-or-later` |  |

Open questions (docs/PLAN.md B3):

- **tinylid**: Telegram Desktop pins `dc720ee`, which has no licence file. The
  author added the GPL-3.0 licence in `3aa39d3` (2026-12-07) and the Cargo
  licence field in `64739ce`; confirmation that it covers the pinned revision
  has been requested.
- **tg_angle**, **qt6_windows7_patches**: no licence file. The patches are
  treated as under the licence of the project they modify; tg_angle as
  ANGLE's BSD-3-Clause, whose text the source archive carries. A licence
  statement has been requested from desktop-app.
- **desktop-app/patches** has no licence file either. It is accepted as is:
  Telegram Desktop's developers write these patches and apply them in the
  Telegram Desktop builds they distribute, so they are under the licence of
  the project each one modifies.

## Patents

Licences cover copyright, not patents. The packages include decoders for
patent-encumbered formats, notably **H.264** (OpenH264 and FFmpeg's decoder)
and **HEVC/H.265**, **AAC** and **AC-3/E-AC-3** (FFmpeg). Cisco's OpenH264
patent licence covers only binaries that Cisco itself distributes, not ones
built from source like these. Whether you need a patent licence depends on
where and how you distribute or use a program built with them. This is not
legal advice.
