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
| libheif | LGPL-3.0-or-later | The C++ wrapper header `heif_cxx.h` is MIT |
| openal-soft | LGPL-2.0-or-later | |
| gas-preprocessor | GPL-2.0-or-later | A build tool (Perl script); nothing of it is linked |
| Vendored Rust crates | MPL-2.0 (uniffi, unicode-linebreak) | File-level copyleft; their source is in the `tdesktop_rust` source archive |

Everything else is under permissive licences (MIT, BSD, Apache-2.0, Zlib,
BSL-1.0, IJG, ISC, Unicode-3.0) or in the public domain (LZMA SDK).
Qt's own bundled third-party code (FreeType, HarfBuzz, PCRE2, SQLite and
others) is listed with its licences in
[licenses/qt_6.12.1-components.json](licenses/qt_6.12.1-components.json).

## Where the source is

Every package release `pkg/<stage>/<id12>` carries, next to the package:

| File | Contents |
|---|---|
| `<stage>-<id12>-src.tar.zst` | The complete corresponding source: the stage's sources at the exact commit it was built from (with the submodules it used), the patch files and build commands (`_build/BUILD.txt`), and for `tdesktop_rust` every vendored crate and the Rust standard library source |
| `<stage>-<id12>-NOTICES.txt` | The licence texts |
| `<stage>-<id12>-licenses.json` | The declared licence, the licences found per file and per crate, and the check result |

Each profile release carries `THIRD_PARTY_NOTICES.txt`, the notices of all its
packages in one file, and `sbom.spdx.json`, an SPDX 2.3 bill of materials
listing every package and vendored crate with its source revision and declared
licence. The archives are made by `tools/sources.py`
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

Three scopes are kept apart. *Compiled code* is what the package's libraries
contain, and so what a program linked with them contains. *Also in the
package* covers files the package carries without compiling them in, such as
headers kept from a build tree. Licences found only in the source archive
(tests, docs, parts not built) are listed in the policy as `also_present`.

| Package | Compiled code (SPDX) | Also in the package, not compiled | Review |
|---|---|---|---|
| patches | `LicenseRef-patches` |  |  |
| lzma | `LicenseRef-public-domain` |  |  |
| zlib | `Zlib` |  |  |
| mozjpeg | `IJG AND BSD-3-Clause AND Zlib` |  |  |
| openssl3 | `Apache-2.0` |  |  |
| opus | `BSD-3-Clause` |  |  |
| rnnoise | `BSD-3-Clause` |  |  |
| gas-preprocessor | `GPL-2.0-or-later` |  |  |
| dav1d | `BSD-2-Clause` |  |  |
| openh264 | `BSD-2-Clause` |  |  |
| libavif | `BSD-2-Clause AND BSD-3-Clause` | `IJG` |  |
| libwebp | `BSD-3-Clause` |  |  |
| libjxl | `BSD-3-Clause AND MIT AND (Apache-2.0 OR BSD-3-Clause)` | `IJG`, `Zlib`, `libpng-2.0`, `Apache-2.0` |  |
| libvpx | `BSD-3-Clause` |  |  |
| liblcms2 | `MIT` |  |  |
| nv-codec-headers | `MIT` |  |  |
| regex | `BSL-1.0` |  |  |
| ffmpeg | `LGPL-2.1-or-later` |  |  |
| libheif | `LGPL-3.0-or-later` | `MIT` |  |
| openal-soft | `LGPL-2.0-or-later` |  |  |
| breakpad | `BSD-3-Clause` |  |  |
| qt6_windows7 | `LGPL-3.0-only AND BSD-3-Clause` |  | yes |
| tg_angle | `BSD-3-Clause` |  | yes |
| qt_6.12.1 | `LGPL-3.0-only` |  | yes |
| tg_owt | `BSD-3-Clause` |  |  |
| tde2e | `BSL-1.0` |  |  |
| tlottie | `MIT` |  |  |
| wallet-engine | `MIT OR Apache-2.0` |  |  |
| tinyasr | `GPL-3.0-or-later` |  |  |
| tinylid | `GPL-3.0-or-later` |  | yes |
| tmath | `MIT` |  |  |
| tmarkdown | `MIT` |  |  |
| tdesktop_rust | `GPL-3.0-or-later` |  |  |

## Licence evidence

The policy records, per package, the sources a licence decision rests on and
what kind of evidence each is: *explicit* (a statement by the rights holder or
the project), *inferred* (a conclusion from conduct or context, not a
permission), *provenance* (who wrote the code and where it came from) or
*build* (checked in this build's packages and source archives). Each stage's
`-NOTICES.txt` and `-licenses.json` repeat them.

| Package | Evidence | Status |
|---|---|---|
| tinylid | [tinylid#2](https://github.com/dkaraush/tinylid/issues/2): GPL-3.0 projects asked (2026-12-02 to 12-04) for a licence to integrate and redistribute it; the owner closed the issue as completed on 2026-12-07, the day the GPL-3.0 `LICENSE` was added (`3aa39d3`). That the licence answers the requests is inferred; the owner wrote nothing. No statement covers revisions before `3aa39d3`, and the question about `dc720ee` (#3) was closed as a duplicate | **Open**: Telegram Desktop pins `dc720ee`, which has no licence |
| desktop-app/patches | [patches#135](https://github.com/desktop-app/patches/issues/135): provenance only. Most patches are by john-preston, some by ilya-fedin; one was submitted to Qt (Gerrit 343628) and stalled. No licence statement. Licence inferred from the authors distributing Telegram Desktop (GPL-3.0) built with them | Accepted by the maintainer on 2026-12-10 (a decision on inferred licensing) |
| qt6_windows7_patches | Per its README at `b62c36f`: `0001` comes from [qr243vbi/qt6windows7](https://github.com/qr243vbi/qt6windows7), whose README says it shares Qt Community Edition terms (GPL and LGPL); `0004` and `0006` come from [dimula73/qtbase `for-krita/6.11.0`](https://github.com/dimula73/qtbase/tree/for-krita/6.11.0), a qtbase fork with Qt's `LICENSES` (LGPL-3.0-only and others). Files the patches add carry Qt's SPDX header; `FindEGL.cmake` (KDE, BSD-3-Clause) keeps its notice, and the BSD-3-Clause text is added to the source archive. The patches record no upstream commit | **Open**: desktop-app's own patches (`0002`, `0003`, `0005`, `0007`–`0021`) have no licence statement; upstream commits of the imported ones requested |
| tg_angle | Code from ANGLE: BSD-3-Clause under ANGLE's own licence, whose text is taken from ANGLE. desktop-app's changes (trimming, CMake build): no licence statement and no explicit permission found | **Open**, kept separate from ANGLE's code |
| libavif | [libavif#316](https://github.com/AOMediaCodec/libavif/issues/316): the author intends plain BSD-2-Clause. [libavif#709](https://github.com/AOMediaCodec/libavif/issues/709): libyuv's scaling code copied into libavif. Build: with `-DAVIF_LIBYUV=OFF`, `CMakeLists.txt` compiles `third_party/libyuv` (BSD-3-Clause), and `avif.lib` contains those objects | Resolved by build evidence: compiled code is `BSD-2-Clause AND BSD-3-Clause` |
| libjxl | [CHANGELOG](https://github.com/libjxl/libjxl/blob/main/CHANGELOG.md): BSD-3-Clause since 0.5; skcms bundled in the static library since 0.6. [libjxl#512](https://github.com/libjxl/libjxl/issues/512): an LGPL concern in the GDK-Pixbuf plugin, since rewritten. Plugins are off here. Build: the package's libraries are jxl, jxl_cms (with skcms), jxl_threads, brotli (MIT) and highway (Apache-2.0 OR BSD-3-Clause); lcms, libpng, zlib and libjpeg-turbo are not compiled, only their headers are kept | Resolved by build evidence |
| libheif | [libheif#778](https://github.com/strukturag/libheif/issues/778): the library is LGPL, the examples are MIT. [libheif#789](https://github.com/strukturag/libheif/issues/789): the C++ header-only wrapper and the Go wrapper were relicensed to MIT in 2025. Build: the headers say LGPL-3.0 "or any later version"; the package carries `heif_cxx.h` (MIT, header-only); examples are off | Resolved by build evidence: `LGPL-3.0-or-later`, plus an MIT header |
| Qt 6.12.1 | Qt's native SBOM generation ([docs](https://doc.qt.io/qt-6/sbom.html), [wiki](https://wiki.qt.io/SBOM)) is on by default for this kind of build. Its installed documents are removed by upstream's `prune_libraries.sh`, but the per-package fragments it builds from each `qt_attribution.json` stay in the build tree. [licenses/qt_6.12.1-components.json](licenses/qt_6.12.1-components.json) lists the 52 third-party components they name (`tools/qt_components.py`): 45 on Qt library or plugin targets, 5 Qt Test only and 2 build system only. Compiled bundles confirmed in the package: FreeType, HarfBuzz, libpng, PCRE2, glslang and SPIRV-Cross, plus the qsqlite (SQLite) and qtiff (libtiff) plugins | **Open**: a maintainer decision on compiled components whose licences are outside the allowlist (FTL, libtiff, Libpng, blessing, Imlib2, X11, HPND, the PCRE2 exception, Khronos, ICC, Wintab and others; the full list is in the policy) |

## Patents

Licences cover copyright, not patents. The packages include decoders for
patent-encumbered formats, notably **H.264** (OpenH264 and FFmpeg's decoder)
and **HEVC/H.265**, **AAC** and **AC-3/E-AC-3** (FFmpeg). Cisco's OpenH264
patent licence covers only binaries that Cisco itself distributes, not ones
built from source like these. Whether you need a patent licence depends on
where and how you distribute or use a program built with them. This is not
legal advice.
