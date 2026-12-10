import os
import unittest

import helpers
import qt_components


class QtComponents(unittest.TestCase):
    def test_fragments(self):
        comps = qt_components.components(os.path.join(helpers.ROOT, 'tests', 'fixtures', 'qt_sbom'))
        self.assertEqual([c['id'] for c in comps], ['catch2', 'md5'])   # qtbase itself is not third-party
        md5 = comps[1]
        self.assertEqual(md5['license'], 'CC0-1.0')
        self.assertEqual(md5['category'], 'library')
        self.assertEqual(md5['attribution'], 'qtbase/src/3rdparty/md5/qt_attribution.json')
        self.assertEqual(md5['modules'], ['qtbase'])
        self.assertEqual(comps[0]['category'], 'test')

    def test_committed_list_is_consistent(self):
        import json
        with open(os.path.join(helpers.ROOT, 'licenses', 'qt_6.12.1-components.json'), encoding='utf-8') as f:
            comps = json.load(f)['components']
        ids = [c['id'] for c in comps]
        self.assertEqual(ids, sorted(set(ids)))
        self.assertTrue(all(c['license'] and c['category'] in ('library', 'test', 'build') for c in comps))


if __name__ == '__main__':
    unittest.main()
