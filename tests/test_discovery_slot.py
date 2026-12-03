import tempfile
import unittest
from collections import deque
from concurrent.futures import Future
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import Mock, patch

import harvest
import scan_workflow_runs as scanner


class RepositoryDiscoverySlotTest(unittest.TestCase):
    def test_only_one_search_in_a_spare_slot(self):
        for jobs, searches in ((0, 1), (1, 1), (5, 1), (6, 0)):
            with self.subTest(jobs=jobs), tempfile.TemporaryDirectory() as path, ExitStack() as mocks:
                store = Path(path)
                pool = Mock()
                pool.submit.side_effect = lambda *args: Future()
                # Exercise a second scheduling pass while every submitted job is still running.
                ticks = []
                def tick(*args, **kwargs):
                    ticks.append(1)
                    if len(ticks) == 2:
                        (store / "pause.json").touch()
                queue = deque(("archive", f"org/repo{i}", -1) for i in range(jobs))
                mocks.enter_context(patch.object(scanner, "STORE", store))
                mocks.enter_context(patch.object(scanner, "ROOT", store))
                mocks.enter_context(patch.object(scanner, "ACCOUNT", "tester"))
                mocks.enter_context(patch.object(scanner, "schedule", return_value=([], queue)))
                mocks.enter_context(patch.object(scanner.subprocess, "check_output", return_value="tester"))
                mocks.enter_context(patch.object(scanner, "request", return_value=({"login":"tester"}, 5000)))
                mocks.enter_context(patch.object(scanner, "reserve_request"))
                mocks.enter_context(patch("replay.before_api_request"))
                executor = mocks.enter_context(patch.object(scanner, "ThreadPoolExecutor"))
                executor.return_value.__enter__.return_value = pool
                mocks.enter_context(patch.object(scanner, "wait", side_effect=tick))
                scanner.run()
                calls = [c.args[0] for c in pool.submit.call_args_list]
                self.assertEqual(calls.count(harvest.expand), searches)
                self.assertEqual(len(calls), jobs + searches)
