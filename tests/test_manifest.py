import copy
import json
import os
import tempfile
import unittest

import helpers
import manifest as M
import plan as P

SCHEMA = os.path.join(helpers.ROOT, 'schemas', 'manifest.schema.json')


class ManifestTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.plan = P.make_plan(helpers.keys(), helpers.graph(), helpers.toolchain(), {'releases': []})
        cls.fragments = {s['package_id']: s for s in helpers.fixture('manifest.json')['stages']}

    def assemble(self, fragments=None):
        return M.assemble(self.plan, helpers.toolchain(), 'https://github.com/telegramdesktop/tdesktop.git',
                          '0daf093773c00f0b6d499df536ec555edc17b67c', fragments or self.fragments)

    def test_assembled_manifest_is_valid(self):
        m = self.assemble()
        self.assertEqual(len(m['stages']), 33)
        self.assertEqual(M.structural_errors(m), [])
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, 'manifest.json')
            with open(path, 'w', encoding='utf-8') as f:
                json.dump(m, f)
            self.assertEqual(M.validate(SCHEMA, [path]), 0)

    def test_missing_fragment_fails(self):
        frags = dict(self.fragments)
        frags.pop(next(iter(frags)))
        with self.assertRaises(SystemExit):
            self.assemble(frags)

    def test_fragment_with_another_key_fails(self):
        frags = copy.deepcopy(self.fragments)
        next(iter(frags.values()))['cache_key'] = '0' * 40
        with self.assertRaises(SystemExit):
            self.assemble(frags)

    def test_mode_shared_fragment_is_accepted(self):
        frags = copy.deepcopy(self.fragments)
        patches = next(f for f in frags.values() if f['name'] == 'patches')
        patches['mode'] = 'skip-release'
        self.assertEqual(M.structural_errors(self.assemble(frags)), [])

    def test_wrong_input_package_is_rejected(self):
        m = self.assemble()
        tg_angle = next(s for s in m['stages'] if s['name'] == 'tg_angle')
        tg_angle['inputs'][0]['package_id'] = 'f' * 64
        self.assertTrue(M.structural_errors(m))

    def test_later_directory_wins(self):
        # publish passes `pkgs frags`: a stored fragment replaces this run's rebuild.
        frag = next(iter(self.fragments.values()))
        rebuilt = dict(frag, archive=dict(frag['archive'], sha256='0' * 64))
        with tempfile.TemporaryDirectory() as pkgs, tempfile.TemporaryDirectory() as frags:
            for d, data in ((pkgs, rebuilt), (frags, frag)):
                with open(os.path.join(d, 'f.json'), 'w', encoding='utf-8') as f:
                    json.dump(data, f)
            found = M.find_fragments([pkgs, frags])
        self.assertEqual(found[frag['package_id']]['archive']['sha256'], frag['archive']['sha256'])


if __name__ == '__main__':
    unittest.main()
