from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from collect import load
from replay_timing import ReplayExcluded, ReplayTimeExceeded, timed_side, timeout_exclusion


class TestReplayTiming(TestCase):
    def setUp(self):
        workspace = TemporaryDirectory()
        self.addCleanup(workspace.cleanup)
        self.folder = Path(workspace.name)
        self.commits = {'fault': 'abc', 'repair': 'def'}
        self.clock = 0
        timer = patch('replay_timing.monotonic', side_effect=lambda: self.clock)
        timer.start()
        self.addCleanup(timer.stop)

    def run_side(self, side, durations, outcome='success', trial=1):
        durations = iter(durations)

        def execute(unit, dest, remaining):
            self.clock += next(durations)
            return {'outcome': outcome}
        return timed_side(self.folder, self.folder/'logs', self.commits, side, trial,
                          ['build', 'test'], 1, execute)

    def test_independent_sides_and_exact_limit(self):
        self.run_side('fault', [600, 600])
        self.run_side('patched', [600, 600])
        self.assertIsNone(timeout_exclusion(self.folder, self.commits))

    def test_both_sides_may_each_recover(self):
        for side in ('fault', 'patched'):
            self.run_side(side, [700, 501, 700, 500])
        self.assertIsNone(timeout_exclusion(self.folder, self.commits))
        self.assertEqual(len(list(self.folder.rglob('timing.json'))), 4)

    def test_two_timeouts_on_either_side_exclude_only_this_pair(self):
        self.run_side('fault', [100, 100])
        with self.assertRaises(ReplayTimeExceeded):
            self.run_side('patched', [620, 581, 600, 602])
        exclusion = timeout_exclusion(self.folder, self.commits)
        attempts = [load(self.folder/file) for file in exclusion['attempts']]
        self.assertEqual([row['seconds'] for row in attempts], [1201, 1202])
        self.assertEqual([row['side'] for row in attempts], ['patched', 'patched'])
        self.assertIsNone(timeout_exclusion(self.folder, dict(fault='abc', repair='different')))

    def test_infrastructure_issue_is_not_evidence_for_exclusion(self):
        with self.assertRaises(ReplayExcluded) as caught:
            self.run_side('fault', [700, 510] * 3, outcome='infrastructure')
        self.assertEqual(caught.exception.status, 'excluded_unstable_environment')
        marker = timeout_exclusion(self.folder, self.commits)
        self.assertEqual(len(marker['attempts']), 3)
        self.assertFalse((self.folder/'replay-time-exclusion.json').exists())
