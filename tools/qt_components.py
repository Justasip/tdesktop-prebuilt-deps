#!/usr/bin/env python3
"""Third-party components of a Qt build, from Qt's own SBOM generation.

Qt 6.8+ generates an SPDX SBOM by default for non-developer prefix builds
(qtbase/cmake/QtBuildOptionsHelpers.cmake, qt_internal_compute_sbom_default;
https://doc.qt.io/qt-6/sbom.html, https://wiki.qt.io/SBOM). The installed
documents (<prefix>/sbom/*.spdx) do not survive upstream's
prune_libraries.sh, but the per-package fragments the build writes from each
module's qt_attribution.json do: <build>/<module>/qt_sbom/SPDXRef-Package-*.cmake.
This reads those fragments from a qt_<version> build tree (as packed in the
store) and lists every third-party attribution package with its concluded
licence, the CMake targets carrying it and Qt's usage note.

    qt_components.py --build C:/TBuild/Libraries/win64/qt_6.12.1 --out components.json
"""
import argparse
import glob
import json
import os
import re


def field(text, key):
    m = re.search(r'^%s: (.*)$' % re.escape(key), text, re.M)
    return m.group(1).strip() if m else None


def category(targets, usage):
    if all(t.startswith(('Test_', 'TestInternalsPrivate_')) for t in targets):
        return 'test'      # Qt Test module only
    if usage and 'build system' in usage.lower():
        return 'build'     # CMake modules, not compiled
    return 'library'


def components(build):
    found = {}
    for f in sorted(glob.glob(os.path.join(build, '*', 'qt_sbom', 'SPDXRef-Package-*.cmake'))):
        text = open(f, encoding='utf-8', errors='replace').read()
        src = re.search(r'Information extracted from:\s*\n\s*(\S+)', text)
        if not src:
            continue   # Qt's own modules and tools, not third-party attribution
        ident = re.search(r'^\s+Id: (.*)$', text, re.M)
        usage = re.search(r'^\s+Qt usage: (.*)$', text, re.M)
        key = ident.group(1).strip() if ident else field(text, 'PackageName')
        c = found.setdefault(key, {
            'id': key, 'license': field(text, 'PackageLicenseConcluded'),
            'version': field(text, 'PackageVersion'),
            'attribution': src.group(1).replace('/src_dir/', ''),
            'usage': usage.group(1).strip() if usage else '',
            'modules': [], 'targets': []})
        module = os.path.basename(os.path.dirname(os.path.dirname(f)))
        if module not in c['modules']:
            c['modules'].append(module)
        c['targets'].append(field(text, 'PackageName'))
    out = []
    for c in sorted(found.values(), key=lambda c: c['id']):
        c['targets'] = sorted(set(c['targets']))
        c['category'] = category(c['targets'], c['usage'])
        out.append(c)
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--build', required=True, help='the qt_<version> build tree')
    ap.add_argument('--out', required=True)
    a = ap.parse_args()
    comps = components(a.build)
    if not comps:
        raise SystemExit('qt_components: no qt_sbom fragments under %s' % a.build)
    with open(a.out, 'w', encoding='utf-8', newline='\n') as f:
        json.dump({'generated_from': 'qt_sbom fragments of %s' % os.path.basename(os.path.normpath(a.build)),
                   'components': comps}, f, indent=1)
        f.write('\n')
    print('qt_components: %d components' % len(comps))


if __name__ == '__main__':
    main()
