"""SBOM structure. tests.yml also checks the same document with the official
SPDX validator (spdx-tools): `python3 tests/test_sbom.py --write FILE`."""
import hashlib
import json
import re
import sys
import unittest

import helpers
import sbom

TAG = 'win64/upstream/full/0daf093773c0'
CRATES = [{'crate': 'aead-0.5.2', 'license': 'MIT OR Apache-2.0'},
          {'crate': 'unicode-ident-1.0.18', 'license': '(MIT OR Apache-2.0) AND Unicode-3.0'},
          {'crate': 'old-style-1.0.0', 'license': 'MIT/Apache-2.0'},
          {'crate': 'nolicence-0.1.0', 'license': None}]


def fixture_sbom():
    manifest = helpers.fixture('manifest.json')
    with open(helpers.os.path.join(helpers.ROOT, 'licenses', 'policy.json'), encoding='utf-8') as f:
        policy = json.load(f)
    reports = {}
    for st in manifest['stages']:
        reports[st['name']] = {'package_id': st['package_id'],
                               'declared': policy['stages'][st['name']]['license'],
                               'crates': CRATES if st['name'] == 'tdesktop_rust' else []}
    raw = json.dumps(manifest).encode()
    return manifest, sbom.build(manifest, hashlib.sha256(raw).hexdigest(), reports, TAG, 'owner/repo')


class SbomTests(unittest.TestCase):
    def setUp(self):
        self.manifest, self.doc = fixture_sbom()
        self.pkgs = {p['SPDXID']: p for p in self.doc['packages']}

    def test_document(self):
        d = self.doc
        self.assertEqual((d['spdxVersion'], d['dataLicense'], d['SPDXID']), ('SPDX-2.3', 'CC0-1.0', 'SPDXRef-DOCUMENT'))
        self.assertTrue(d['documentNamespace'].startswith('https://github.com/owner/repo/releases/tag/' + TAG))
        self.assertNotIn('#', d['documentNamespace'])   # SPDX: a URI without fragment
        self.assertEqual(d['creationInfo']['created'], self.manifest['generated'])

    def test_ids_are_unique_and_valid(self):
        ids = [p['SPDXID'] for p in self.doc['packages']]
        self.assertEqual(len(ids), len(set(ids)))
        for i in ids:
            self.assertRegex(i, r'^SPDXRef-[A-Za-z0-9.-]+$')

    def test_every_relationship_points_at_a_package(self):
        known = set(self.pkgs) | {'SPDXRef-DOCUMENT'}
        for r in self.doc['relationships']:
            self.assertIn(r['spdxElementId'], known)
            self.assertIn(r['relatedSpdxElement'], known)

    def test_stages_checksums_and_dependencies(self):
        qt = self.pkgs['SPDXRef-Package-qt-6.12.1']
        st = next(s for s in self.manifest['stages'] if s['name'] == 'qt_6.12.1')
        self.assertEqual(qt['checksums'][0]['checksumValue'], st['archive']['sha256'])
        self.assertEqual(qt['licenseDeclared'], 'LGPL-3.0-only')
        self.assertTrue(qt['downloadLocation'].startswith('git+https://github.com/qt/qt5.git@'))
        deps = {r['relatedSpdxElement'] for r in self.doc['relationships']
                if r['spdxElementId'] == qt['SPDXID'] and r['relationshipType'] == 'DEPENDS_ON'}
        self.assertIn('SPDXRef-Package-zlib', deps)
        self.assertEqual(sum(1 for r in self.doc['relationships'] if r['relationshipType'] == 'CONTAINS'),
                         len(self.manifest['stages']))

    def test_crates(self):
        crates = [p for p in self.doc['packages'] if p['SPDXID'].startswith('SPDXRef-Crate-')]
        self.assertEqual(len(crates), len(CRATES))
        by = {p['name']: p for p in crates}
        self.assertEqual(by['old-style']['licenseDeclared'], 'MIT OR Apache-2.0')
        self.assertEqual(by['nolicence']['licenseDeclared'], 'NOASSERTION')
        self.assertEqual(by['aead']['externalRefs'][0]['referenceLocator'], 'pkg:cargo/aead@0.5.2')

    def test_licence_refs_are_declared(self):
        refs = set()
        for p in self.doc['packages']:
            refs.update(re.findall(r'LicenseRef-[A-Za-z0-9.-]+', p['licenseDeclared']))
        declared = {x['licenseId'] for x in self.doc.get('hasExtractedLicensingInfos', [])}
        self.assertEqual(refs, declared)

    def test_report_for_another_package_is_refused(self):
        manifest = helpers.fixture('manifest.json')
        reports = {s['name']: {'package_id': 'x', 'declared': 'MIT'} for s in manifest['stages']}
        with self.assertRaises(SystemExit):
            sbom.build(manifest, '0' * 64, reports, TAG, 'owner/repo')


if __name__ == '__main__':
    if len(sys.argv) == 3 and sys.argv[1] == '--write':
        with open(sys.argv[2], 'w', encoding='utf-8') as f:
            json.dump(fixture_sbom()[1], f, indent=1)
    else:
        unittest.main()
