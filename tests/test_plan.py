import copy
import unittest

import helpers
import plan as P


def built(p):
    return {s['name'] for s in p['stages'] if s.get('build')}


def libs(p):
    return {s['name'] for s in p['stages'] if s['location'] == 'Libraries'}


class PlanTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.keys, cls.graph, cls.tc = helpers.keys(), helpers.graph(), helpers.toolchain()
        cls.empty = P.make_plan(cls.keys, cls.graph, cls.tc, {'releases': []})
        cls.full_store = helpers.store_of(cls.empty)

    def make(self, keys=None, store=None, tc=None, graph=None, **kw):
        return P.make_plan(keys or self.keys, graph or self.graph, tc or self.tc,
                           self.full_store if store is None else store, **kw)

    def test_real_keys_pass_the_graph_check(self):
        groups, gstages = P.resolve_graph(self.graph, self.keys['qt'])
        P.check_graph(self.keys, groups, gstages)
        self.assertEqual(len(self.keys['stages']), 39)
        self.assertEqual(len(libs(self.empty)), 33)

    def test_empty_store_builds_everything(self):
        p = self.empty
        self.assertTrue(p['any_build'])
        self.assertEqual(built(p), libs(p))
        self.assertTrue(p['groups']['thirdparty']['build'])
        self.assertEqual(p['store_fetch'], [])
        self.assertEqual(p['groups']['owt']['restore_run_groups'], ['base', 'media'])

    def test_full_store_builds_nothing(self):
        p = self.make()
        self.assertFalse(p['any_build'])
        self.assertEqual(built(p), set())
        self.assertFalse(p['groups']['thirdparty']['build'])

    def test_missing_qt_restores_its_inputs_from_the_store(self):
        store = helpers.store_of(self.empty, libs(self.empty) - {'qt_6.12.1'})
        p = self.make(store=store)
        self.assertEqual(built(p), {'qt_6.12.1'})
        self.assertEqual(set(p['store_fetch']),
                         {'patches', 'qt6_windows7', 'zlib', 'mozjpeg', 'libwebp', 'liblcms2', 'tg_angle'})
        self.assertEqual(p['groups']['qt']['restore_run'], [])

    def test_key_change_rebuilds_downstream_and_same_group_inputs(self):
        p = self.make(keys=helpers.with_key(self.keys, 'zlib', '0' * 40))
        self.assertEqual(p['groups']['base']['stages'], ['patches', 'zlib', 'tg_angle'])
        self.assertEqual(p['groups']['qt']['stages'], ['qt_6.12.1'])
        self.assertEqual(p['groups']['misc']['stages'], ['tde2e'])
        self.assertFalse(p['groups']['media']['build'])
        self.assertIn('openssl3', p['groups']['misc']['restore_store'])
        self.assertIn('zlib', p['groups']['misc']['restore_run'])

    def test_toolchain_change_rebuilds_everything(self):
        tc = dict(self.tc, vc_tools_version='14.44.99999')
        self.assertEqual(built(self.make(tc=tc)), libs(self.empty))

    def test_runner_image_is_not_part_of_the_package_id(self):
        tc = dict(self.tc, runner_image='win25-vs2026/29991231.1.1')
        self.assertFalse(self.make(tc=tc)['any_build'])

    def test_force_stage_and_group(self):
        self.assertEqual(built(self.make(force=['qt_6.12.1'])), {'qt_6.12.1'})
        self.assertEqual(built(self.make(force=['misc'])), {'openal-soft', 'breakpad', 'tde2e'})
        self.assertEqual(built(self.make(force=['all'])), libs(self.empty))
        with self.assertRaises(P.PlanError):
            self.make(force=['no-such-stage'])

    def test_incomplete_release_counts_as_absent(self):
        store = copy.deepcopy(self.full_store)
        for r in store['releases']:
            if r['tag'].startswith('pkg/qt_'):
                r['complete'] = False
        p = self.make(store=store)
        self.assertEqual(built(p), {'qt_6.12.1'})
        qt = next(s for s in p['stages'] if s['name'] == 'qt_6.12.1')
        self.assertFalse(qt['stored'])

    def test_package_ids_are_stable(self):
        # Same keys, graph and toolchain as the Phase 1 build: same IDs as its manifest.
        manifest = {s['name']: s['package_id'] for s in helpers.fixture('manifest.json')['stages']}
        ours = {s['name']: s['package_id'] for s in self.empty['stages'] if 'package_id' in s}
        self.assertEqual(ours, manifest)

    def test_graph_check_catches_a_missing_local_installer(self):
        g = copy.deepcopy(self.graph)
        g['stages']['libjxl'].pop('installs_local')
        with self.assertRaises(P.PlanError):
            self.make(graph=g)

    def test_graph_check_catches_a_missing_input(self):
        g = copy.deepcopy(self.graph)
        g['stages']['tde2e']['inputs'].remove('openssl3')   # its commands read ..\\openssl3
        with self.assertRaises(P.PlanError):
            self.make(graph=g)


if __name__ == '__main__':
    unittest.main()
