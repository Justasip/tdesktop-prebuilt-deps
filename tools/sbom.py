#!/usr/bin/env python3
"""SPDX 2.3 SBOM of a profile (docs/PHASE2.md, item 6).

Built from what the pipeline already records: the profile manifest (every
stage's repository, commit, package ID, archive checksum and input packages)
and the licence report of every stage (tools/sources.py: the declared licence
and, for tdesktop_rust, every vendored crate).

  document  DESCRIBES   the profile (one package: tdesktop deps for a commit)
  profile   CONTAINS    each stage package (checksum = its archive's SHA-256)
  stage     DEPENDS_ON  the stage packages it was built against (manifest inputs)
  crate     CONTAINED_BY tdesktop_rust (vendored crates, build tools included)

Deterministic for the same inputs: the creation time is the manifest's
'generated' time and the namespace is derived from the manifest's SHA-256.

Usage: sbom.py --manifest manifest.json --licences DIR --tag <profile tag>
               [--repository owner/name] --out sbom.spdx.json
"""
import argparse
import hashlib
import json
import os
import re
import sys

TOOL = 'tdesktop-prebuilt-deps tools/sbom.py'
# Licence references used by licenses/policy.json that are not on the SPDX list.
EXTRACTED = {
    'LicenseRef-public-domain': 'The work is dedicated to the public domain by its authors '
                                '(for the LZMA SDK: DOC/lzma-sdk.txt in the source archive).',
    'LicenseRef-patches': 'Patches from desktop-app/patches, each distributed under the licence '
                          'of the project it modifies; see licenses/policy.json and LICENSES.md.',
}


def spdx_id(*parts):
    return 'SPDXRef-' + re.sub(r'[^A-Za-z0-9.-]+', '-', '-'.join(parts)).strip('-')


def expression(expr):
    """An SPDX licence expression from a policy or Cargo value, or NOASSERTION."""
    if not expr:
        return 'NOASSERTION'
    expr = ' OR '.join(p.strip() for p in expr.split('/')) if '/' in expr else expr
    return expr.strip()


def purl_for(url, commit):
    m = re.match(r'https://github\.com/([^/]+)/([^/]+?)(?:\.git)?/?$', url or '')
    if m:
        return 'pkg:github/%s/%s@%s' % (m.group(1).lower(), m.group(2).lower(), commit)
    return None


def stage_package(st, rep):
    src = st.get('sources') or {}
    pkg = {
        'SPDXID': spdx_id('Package', st['name']),
        'name': st['name'],
        'versionInfo': src.get('describe') or st.get('version') or 'NOASSERTION',
        'supplier': 'NOASSERTION',
        'downloadLocation': ('git+%s@%s' % (src['url'], src['commit'])) if src.get('url') else 'NOASSERTION',
        'filesAnalyzed': False,
        'checksums': [{'algorithm': 'SHA256', 'checksumValue': st['archive']['sha256']}],
        'licenseConcluded': 'NOASSERTION',
        'licenseDeclared': expression(rep.get('declared')),
        'copyrightText': 'NOASSERTION',
        'packageFileName': st['archive']['name'],
        'primaryPackagePurpose': 'LIBRARY',
        'comment': 'Package ID %s; prepare.py cache key %s; built for mode %s. '
                   'Complete corresponding source: %s-%s-src.tar.zst in release %s.'
                   % (st['package_id'], st['cache_key'], st.get('mode'), st['name'],
                      st['package_id'][:12], st['tag']),
        'externalRefs': [],
    }
    purl = purl_for(src.get('url'), src.get('commit'))
    if purl:
        pkg['externalRefs'].append({'referenceCategory': 'PACKAGE-MANAGER', 'referenceType': 'purl',
                                    'referenceLocator': purl})
    if not pkg['externalRefs']:
        del pkg['externalRefs']
    return pkg


def crate_package(stage, c):
    m = re.match(r'^(.+)-(\d+\.\d+\.\d+.*)$', c['crate'])
    name, version = (m.group(1), m.group(2)) if m else (c['crate'], 'NOASSERTION')
    pkg = {
        'SPDXID': spdx_id('Crate', stage, c['crate']),
        'name': name,
        'versionInfo': version,
        'supplier': 'NOASSERTION',
        'downloadLocation': ('https://crates.io/api/v1/crates/%s/%s/download' % (name, version)) if m else 'NOASSERTION',
        'filesAnalyzed': False,
        'licenseConcluded': 'NOASSERTION',
        'licenseDeclared': expression(c.get('license')),
        'copyrightText': 'NOASSERTION',
        'primaryPackagePurpose': 'LIBRARY',
    }
    if m:
        pkg['externalRefs'] = [{'referenceCategory': 'PACKAGE-MANAGER', 'referenceType': 'purl',
                                'referenceLocator': 'pkg:cargo/%s@%s' % (name, version)}]
    return pkg


def build(manifest, manifest_sha256, reports, tag, repository):
    td = manifest.get('tdesktop') or {}
    root_id = spdx_id('Package', 'profile')
    root = {
        'SPDXID': root_id,
        'name': 'tdesktop-deps-%s-%s' % (manifest.get('target'), manifest.get('mode')),
        'versionInfo': tag,
        'supplier': 'NOASSERTION',
        'downloadLocation': 'https://github.com/%s/releases/tag/%s' % (repository, tag),
        'filesAnalyzed': False,
        'licenseConcluded': 'NOASSERTION',
        'licenseDeclared': 'NOASSERTION',
        'copyrightText': 'NOASSERTION',
        'primaryPackagePurpose': 'INSTALL',
        'checksums': [{'algorithm': 'SHA256', 'checksumValue': manifest_sha256}],
        'comment': 'Prebuilt dependencies of Telegram Desktop %s (%s) for %s, built in %s by '
                   'upstream prepare.py (sha256 %s). Checksum: manifest.json.'
                   % (td.get('commit'), td.get('repo'), manifest.get('target'),
                      manifest.get('build_root'), td.get('prepare_py_sha256')),
    }
    packages, rels = [root], [{'spdxElementId': 'SPDXRef-DOCUMENT', 'relationshipType': 'DESCRIBES',
                               'relatedSpdxElement': root_id}]
    used = set()
    by_name = {s['name']: s for s in manifest['stages']}
    for st in manifest['stages']:
        rep = reports.get(st['name'])
        if rep is None:
            raise SystemExit('sbom: no licence report for %s' % st['name'])
        if rep.get('package_id') != st['package_id']:
            raise SystemExit('sbom: licence report of %s is for another package' % st['name'])
        pkg = stage_package(st, rep)
        packages.append(pkg)
        used.update(re.findall(r'LicenseRef-[A-Za-z0-9.-]+', pkg['licenseDeclared']))
        rels.append({'spdxElementId': root_id, 'relationshipType': 'CONTAINS', 'relatedSpdxElement': pkg['SPDXID']})
        for inp in st.get('inputs') or []:
            if inp['name'] in by_name:
                rels.append({'spdxElementId': pkg['SPDXID'], 'relationshipType': 'DEPENDS_ON',
                             'relatedSpdxElement': spdx_id('Package', inp['name'])})
        for c in rep.get('crates') or []:
            cp = crate_package(st['name'], c)
            packages.append(cp)
            used.update(re.findall(r'LicenseRef-[A-Za-z0-9.-]+', cp['licenseDeclared']))
            rels.append({'spdxElementId': cp['SPDXID'], 'relationshipType': 'CONTAINED_BY',
                         'relatedSpdxElement': pkg['SPDXID']})
    unknown = sorted(u for u in used if u not in EXTRACTED)
    if unknown:
        raise SystemExit('sbom: no text for %s (add it to EXTRACTED)' % ', '.join(unknown))
    doc = {
        'spdxVersion': 'SPDX-2.3',
        'dataLicense': 'CC0-1.0',
        'SPDXID': 'SPDXRef-DOCUMENT',
        'name': 'tdesktop-prebuilt-deps %s' % tag,
        'documentNamespace': 'https://github.com/%s/releases/tag/%s#sbom-%s' % (repository, tag, manifest_sha256),
        'creationInfo': {'created': manifest.get('generated'), 'creators': ['Tool: ' + TOOL,
                                                                            'Organization: NOASSERTION']},
        'packages': packages,
        'relationships': rels,
    }
    if used:
        doc['hasExtractedLicensingInfos'] = [{'licenseId': u, 'extractedText': EXTRACTED[u]} for u in sorted(used)]
    return doc


def load_reports(directory, manifest):
    out = {}
    for st in manifest['stages']:
        p = os.path.join(directory, '%s-%s-licenses.json' % (st['name'], st['package_id'][:12]))
        if os.path.exists(p):
            with open(p, encoding='utf-8') as f:
                out[st['name']] = json.load(f)
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--manifest', required=True)
    ap.add_argument('--licences', required=True, help='directory with <stage>-<id12>-licenses.json')
    ap.add_argument('--tag', required=True)
    ap.add_argument('--repository', default=os.environ.get('GITHUB_REPOSITORY', ''))
    ap.add_argument('--out', required=True)
    a = ap.parse_args()
    if not a.repository:
        sys.exit('sbom: --repository or GITHUB_REPOSITORY is required')
    with open(a.manifest, 'rb') as f:
        raw = f.read()
    manifest = json.loads(raw)
    doc = build(manifest, hashlib.sha256(raw).hexdigest(), load_reports(a.licences, manifest), a.tag, a.repository)
    with open(a.out, 'w', encoding='utf-8', newline='\n') as f:
        json.dump(doc, f, indent=1, sort_keys=False)
        f.write('\n')
    crates = sum(1 for p in doc['packages'] if p['SPDXID'].startswith('SPDXRef-Crate-'))
    print('sbom: %s: %d stage packages, %d crates, %d relationships'
          % (a.out, len(manifest['stages']), crates, len(doc['relationships'])))


if __name__ == '__main__':
    main()
