import os
import tempfile
import unittest

import helpers  # noqa: F401  (sets up sys.path)
import package as K


class FilesUnderTests(unittest.TestCase):
    def test_links_are_skipped_and_reported(self):
        with tempfile.TemporaryDirectory() as root:
            os.makedirs(os.path.join(root, 'stage', 'sub', '.git'))
            for p in ('stage/a.lib', 'stage/sub/b.h', 'stage/sub/.git/config'):
                with open(os.path.join(root, p), 'w') as f:
                    f.write('x')
            skipped = []
            try:
                os.symlink('nowhere', os.path.join(root, 'stage', 'sub', 'dangling'))
                linked = True
            except (OSError, NotImplementedError):
                linked = False
            files = K.files_under(root, 'stage', skipped)
            self.assertEqual(sorted(files), ['stage/a.lib', 'stage/sub/b.h'])
            self.assertEqual(skipped, ['stage/sub/dangling'] if linked else [])


class SplitTests(unittest.TestCase):
    def test_parts_rejoin_to_the_original(self):
        data = os.urandom(5 * K.CHUNK + 123)
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, 'x.tar.zst')
            with open(path, 'wb') as f:
                f.write(data)
            parts = K.split_file(path, 2 * K.CHUNK)
            self.assertEqual(len(parts), 3)
            self.assertTrue(all(p.startswith(path + '.part') for p in parts))
            joined = b''.join(open(p, 'rb').read() for p in parts)
            self.assertEqual(joined, data)
            self.assertEqual([os.path.getsize(p) for p in parts], [2 * K.CHUNK, 2 * K.CHUNK, K.CHUNK + 123])


if __name__ == '__main__':
    unittest.main()
