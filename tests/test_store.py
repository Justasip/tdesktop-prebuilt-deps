import argparse
import json
import os
import tempfile
import unittest
from unittest import mock

import helpers
import store as S


class CompletenessTests(unittest.TestCase):
    def test_pkg_release_needs_its_fragment(self):
        tag = 'pkg/qt_6.12.1/214309c7ae02'
        self.assertFalse(S.is_complete(tag, []))
        self.assertFalse(S.is_complete(tag, [{'name': 'qt_6.12.1-214309c7ae02.tar.zst'}]))
        self.assertTrue(S.is_complete(tag, [{'name': 'qt_6.12.1-214309c7ae02.tar.zst'},
                                            {'name': 'qt_6.12.1-214309c7ae02.json'}]))

    def test_profile_release_is_always_complete(self):
        self.assertTrue(S.is_complete('win64/upstream/full/0daf093773c0', []))


class PublishTests(unittest.TestCase):
    def setUp(self):
        self.frag = next(s for s in helpers.fixture('manifest.json')['stages'] if s['name'] == 'zlib')
        self.dir = tempfile.TemporaryDirectory()
        with open(os.path.join(self.dir.name, 'zlib.json'), 'w', encoding='utf-8') as f:
            json.dump(self.frag, f)
        for a in self.frag['assets']:
            open(os.path.join(self.dir.name, a['name']), 'wb').close()

    def tearDown(self):
        self.dir.cleanup()

    def publish(self, releases):
        store = os.path.join(self.dir.name, 'store.json')
        with open(store, 'w', encoding='utf-8') as f:
            json.dump({'releases': releases}, f)
        with mock.patch.object(S, 'request') as req, \
                mock.patch.object(S, 'create_draft', return_value={'id': 99}) as draft, \
                mock.patch.object(S, 'upload_asset') as up:
            S.cmd_publish(argparse.Namespace(store=store, dir=self.dir.name))
        return req, draft, up

    def test_new_package_is_drafted_fragment_last(self):
        req, draft, up = self.publish([])
        draft.assert_called_once()
        uploaded = [os.path.basename(c.args[1]) for c in up.call_args_list]
        self.assertEqual(uploaded[-1], 'zlib.json')
        self.assertEqual(len(uploaded), len(self.frag['assets']) + 1)
        req.assert_not_called()

    def test_complete_package_is_kept(self):
        req, draft, up = self.publish([{'tag': self.frag['tag'], 'id': 5, 'complete': True}])
        draft.assert_not_called()
        up.assert_not_called()

    def test_incomplete_package_is_replaced(self):
        req, draft, up = self.publish([{'tag': self.frag['tag'], 'id': 5, 'complete': False}])
        self.assertEqual(req.call_args.args[0], 'DELETE')
        self.assertTrue(req.call_args.args[1].endswith('/releases/5'))
        draft.assert_called_once()


if __name__ == '__main__':
    unittest.main()


class SourcesTests(unittest.TestCase):
    def setUp(self):
        self.st = next(s for s in helpers.fixture('manifest.json')['stages'] if s['name'] == 'zlib')
        self.base = 'zlib-%s' % self.st['package_id'][:12]
        self.dir = tempfile.TemporaryDirectory()
        self.manifest = os.path.join(self.dir.name, 'manifest.json')
        with open(self.manifest, 'w', encoding='utf-8') as f:
            json.dump({'stages': [self.st]}, f)

    def tearDown(self):
        self.dir.cleanup()

    def release(self, names):
        return [{'tag_name': self.st['tag'], 'id': 7, 'draft': True,
                 'assets': [{'name': n, 'id': i, 'state': 'uploaded'} for i, n in enumerate(names)]}]

    def test_report_is_uploaded_last_and_old_assets_replaced(self):
        out = os.path.join(self.dir.name, 'out')
        os.makedirs(out)
        for suffix in ('-src.tar.zst.part00', '-src.tar.zst.part01', '-NOTICES.txt', '-licenses.json'):
            open(os.path.join(out, self.base + suffix), 'wb').close()
        rels = self.release([self.base + '-NOTICES.txt'])
        with mock.patch.object(S, 'list_releases', return_value=rels), \
                mock.patch.object(S, 'request') as req, mock.patch.object(S, 'upload_asset') as up:
            S.cmd_attach_sources(argparse.Namespace(manifest=self.manifest, dir=out))
        names = [os.path.basename(c.args[1]) for c in up.call_args_list]
        self.assertEqual(names[-1], self.base + '-licenses.json')
        self.assertEqual(names[:2], [self.base + '-src.tar.zst.part00', self.base + '-src.tar.zst.part01'])
        self.assertEqual([c.args[0] for c in req.call_args_list], ['DELETE'])

    def gate(self, names, report=None):
        def fake_download(asset_id, dest):
            with open(dest, 'w', encoding='utf-8') as f:
                json.dump(report or {}, f)
        live = {r['tag_name']: r for r in self.release(names)}
        with mock.patch.object(S, 'download_asset', side_effect=fake_download):
            return S.licence_gate(live, {'stages': [self.st]}, self.dir.name)

    def test_gate_needs_a_clean_report(self):
        self.assertEqual(len(self.gate([])), 1)
        self.assertEqual(len(self.gate([self.base + '-licenses.json'], {'errors': ['x']})), 1)
        self.assertEqual(self.gate([self.base + '-licenses.json'], {'errors': []}), [])
        self.assertEqual(len(self.gate([self.base + '-licenses.json'], {'errors': [], 'reviews': ['ask']})), 1)
