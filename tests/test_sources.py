import os
import tempfile
import unittest

import helpers  # noqa: F401  (sys.path, env)
import sources

GPL3 = '''                    GNU GENERAL PUBLIC LICENSE
                       Version 3, 29 June 2007
'''
LGPL2 = '''                  GNU LIBRARY GENERAL PUBLIC LICENSE
                       Version 2, June 1991
 This license, the Library General Public License, applies to some
 ... the ordinary GNU General Public License ...
'''
BSD3 = '''Redistribution and use in source and binary forms, with or without
modification, are permitted ... Neither the name of the copyright holder'''


class Classify(unittest.TestCase):
    def test_gnu_titles(self):
        self.assertEqual(sources.classify(GPL3), ['GPL-3.0'])
        self.assertEqual(sources.classify(LGPL2), ['LGPL-2.0'])

    def test_bsd_variants(self):
        self.assertEqual(sources.classify(BSD3), ['BSD-3-Clause'])
        self.assertEqual(sources.classify('Redistribution and use in source and binary forms'),
                         ['BSD-2-Clause'])

    def test_public_domain_only_when_nothing_else(self):
        self.assertEqual(sources.classify('placed in the public domain'), ['LicenseRef-public-domain'])
        self.assertEqual(sources.classify(BSD3 + ' public domain'), ['BSD-3-Clause'])


class Spdx(unittest.TestCase):
    def test_ids(self):
        self.assertEqual(sources.spdx_ids('MIT OR Apache-2.0'), ['MIT', 'Apache-2.0'])
        self.assertEqual(sources.spdx_ids('MIT/Apache-2.0'), ['MIT', 'Apache-2.0'])
        self.assertEqual(sources.spdx_ids('(Apache-2.0 WITH LLVM-exception) AND ISC'),
                         ['Apache-2.0', 'ISC'])

    def test_allowed_variants(self):
        allow = {'LGPL-2.1', 'MIT'}
        self.assertTrue(sources.allowed('LGPL-2.1-or-later', allow))
        self.assertTrue(sources.allowed('LGPL-2.1+', allow))
        self.assertFalse(sources.allowed('GPL-2.0-only', allow))


def stage(commands, subs=None, **kw):
    s = {'name': 'x', 'commands': commands, 'sources': {'submodules': subs or []}}
    s.update(kw)
    return s


SUBS = [{'path': 'qtbase', 'commit': '1'}, {'path': 'qtsvg', 'commit': '2'},
        {'path': 'qtwebengine', 'commit': '3'}]


class Commands(unittest.TestCase):
    def test_recorded_initialisation_wins(self):
        subs = [dict(SUBS[0], initialized=True), dict(SUBS[1], initialized=False)]
        self.assertEqual([s['path'] for s in sources.initialized_submodules(stage('', subs))], ['qtbase'])

    def test_named_submodules(self):
        s = stage('git submodule update --init --recursive --progress qtbase qtsvg', SUBS)
        self.assertEqual([x['path'] for x in sources.initialized_submodules(s)], ['qtbase', 'qtsvg'])

    def test_all_or_none(self):
        self.assertEqual(len(sources.initialized_submodules(stage('git submodule update --init --recursive', SUBS))), 3)
        self.assertEqual(len(sources.initialized_submodules(stage('git clone -b v1 --recursive https://x', SUBS))), 3)
        self.assertEqual(sources.initialized_submodules(stage('git clone https://x', SUBS)), [])

    def test_patches_and_downloads(self):
        s = stage('cd zlib\ngit apply ../patches/minizip/0001.patch\n'
                  'curl -fL -o opus.tar.gz https://downloads.xiph.org/opus-1.6.1.tar.gz\n'
                  "if ((Get-FileHash opus.tar.gz).Hash -ne '%s')" % ('ab' * 32))
        self.assertEqual(sources.applied_patches(s), ['minizip/0001.patch'])
        self.assertEqual(sources.download(s), ('https://downloads.xiph.org/opus-1.6.1.tar.gz',
                                               'opus.tar.gz', 'ab' * 32))
        self.assertEqual(sources.sparse_cone(stage('git sparse-checkout set --cone include src')),
                         ['include', 'src'])

    def test_crlf_hashes(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, 'a.patch')
            with open(p, 'wb') as f:
                f.write(b'a\nb\n')
            import hashlib
            self.assertIn(hashlib.sha256(b'a\r\nb\r\n').hexdigest(), sources.hashes_any_eol(p))


class Policy(unittest.TestCase):
    def test_check_policy(self):
        m = {'stages': [{'name': 'a'}, {'name': 'b'}]}
        p = {'allow': ['MIT'], 'stages': {'a': {'license': 'MIT'}, 'b': {'license': 'GPL-2.0-only'},
                                          'gone': {'license': 'MIT'}}}
        errs = sources.check_policy(m, p)
        self.assertEqual(len(errs), 2)
        self.assertTrue(any(e.startswith('b:') for e in errs))
        self.assertTrue(any(e.startswith('gone:') for e in errs))



class SpdxExpressions(unittest.TestCase):
    def test_or_and_with(self):
        allow = {'MIT', 'Apache-2.0'}
        self.assertTrue(sources.spdx_ok('MIT OR GPL-2.0-only', allow))
        self.assertFalse(sources.spdx_ok('(MIT OR Apache-2.0) AND Unicode-3.0', allow))
        self.assertTrue(sources.spdx_ok('(MIT OR Apache-2.0) AND Unicode-3.0', allow | {'Unicode-3.0'}))
        self.assertTrue(sources.spdx_ok('Apache-2.0 WITH LLVM-exception OR MIT', allow))
        self.assertTrue(sources.spdx_ok('MIT/Apache-2.0', allow))
        self.assertFalse(sources.spdx_ok('', allow))
        self.assertFalse(sources.spdx_ok(None, allow))


if __name__ == '__main__':
    unittest.main()
