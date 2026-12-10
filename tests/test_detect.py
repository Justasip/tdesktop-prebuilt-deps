import unittest

import helpers  # noqa: F401  (sys.path, env)
import detect

A, B, C = 'a' * 40, 'b' * 40, 'c' * 40


def run(sha, mode='full', status='completed', conclusion='success', rid=1):
    return {'id': rid, 'display_title': 'Release %s (%s)' % (sha, mode),
            'status': status, 'conclusion': conclusion}


def fp_from(table):
    calls = []
    def fp(shas):
        calls.append(list(shas))
        return {s: table[s] for s in shas}
    fp.calls = calls
    return fp


SAME = {'prepare_tree': 't1', 'sdk': '10.0.26100.0'}


class Decide(unittest.TestCase):
    def test_no_baseline_dispatches(self):
        action, _, base = detect.decide([], 'full', A, fp_from({}))
        self.assertEqual((action, base), ('dispatch', None))

    def test_manual_head_runs_are_not_a_baseline(self):
        runs = [{'id': 1, 'display_title': 'Release HEAD (full)', 'status': 'completed'}]
        self.assertEqual(detect.decide(runs, 'full', A, fp_from({}))[0], 'dispatch')

    def test_same_commit_needs_nothing_and_fetches_nothing(self):
        fp = fp_from({})
        self.assertEqual(detect.decide([run(A)], 'full', A, fp)[0], 'none')
        self.assertEqual(fp.calls, [])

    def test_unrelated_upstream_commit_needs_nothing(self):
        action, reason, base = detect.decide([run(A)], 'full', B, fp_from({A: SAME, B: dict(SAME)}))
        self.assertEqual((action, base['sha']), ('none', A))
        self.assertIn('unchanged', reason)

    def test_prepare_change_dispatches(self):
        action, reason, _ = detect.decide([run(A)], 'full', B,
                                          fp_from({A: SAME, B: dict(SAME, prepare_tree='t2')}))
        self.assertEqual(action, 'dispatch')
        self.assertIn('prepare_tree', reason)

    def test_sdk_change_dispatches(self):
        action, reason, _ = detect.decide([run(A)], 'full', B,
                                          fp_from({A: SAME, B: dict(SAME, sdk='10.0.26200.0')}))
        self.assertEqual(action, 'dispatch')
        self.assertIn('sdk', reason)

    def test_active_run_waits(self):
        runs = [run(B, status='in_progress', conclusion=None, rid=2), run(A)]
        self.assertEqual(detect.decide(runs, 'full', C, fp_from({}))[0], 'wait')

    def test_newest_run_of_the_mode_is_the_baseline(self):
        runs = [run(B, mode='skip-release', rid=3), run(A, rid=2), run(C, rid=1)]
        _, _, base = detect.decide(runs, 'full', A, fp_from({}))
        self.assertEqual((base['sha'], base['id']), (A, 2))

    def test_failed_baseline_is_not_retried(self):
        action, _, base = detect.decide([run(A, conclusion='failure')], 'full', A, fp_from({}))
        self.assertEqual((action, base['conclusion']), ('none', 'failure'))

    def test_sdk_line(self):
        text = 'Install **10.0.26100.0** SDK version and the rest'
        self.assertEqual(detect.sdk_version(text), '10.0.26100.0')
        self.assertIsNone(detect.sdk_version('nothing here'))


if __name__ == '__main__':
    unittest.main()
