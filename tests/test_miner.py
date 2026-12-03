# === [test_discovery_slot.py] ===
import tempfile
import unittest
from collections import deque
from concurrent.futures import Future
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import Mock, patch

from cwci import miner as harvest
from cwci import miner as scanner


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
                mocks.enter_context(patch("cwci.core.before_api_request"))
                executor = mocks.enter_context(patch.object(scanner, "ThreadPoolExecutor"))
                executor.return_value.__enter__.return_value = pool
                mocks.enter_context(patch.object(scanner, "wait", side_effect=tick))
                scanner.run_scanner()
                calls = [c.args[0] for c in pool.submit.call_args_list]
                self.assertEqual(calls.count(harvest.expand), searches)
                self.assertEqual(len(calls), jobs + searches)


# === [test_scan_resume.py] ===
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from cwci import miner as resume


class QuotaResumeTest(unittest.TestCase):
    def test_supervisor_resumes_each_quota_window_and_keeps_manual_pause(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = Path(tmp)
            pause = store / "pause.json"
            budget = store / "budget.json"
            responses = []
            quota = dict(account="tester", remaining=100, reason="核心 API 预留线")
            def scan():
                responses.append(pause.exists())
                record = quota if len(responses) == 1 else dict(account="tester", reason="user hold")
                pause.write_text(json.dumps(record))
                budget.write_text(json.dumps(dict(reset=90)))
            (store / "pause.json").write_text(json.dumps(quota))
            headers = b'HTTP/2.0 200 OK\r\nX-Ratelimit-Resource: core\r\nX-Ratelimit-Remaining: 4998\r\nX-Ratelimit-Reset: 180\r\n\r\n{"login":"tester"}'
            with patch.object(resume, "STORE", store), patch.object(resume, "ROOT", store), patch.object(resume, "ACCOUNT", "tester"), patch.object(resume, "run_scanner", scan), patch.object(resume.time, "sleep"), patch.object(resume.subprocess, "check_output", return_value=headers):
                with self.assertRaisesRegex(SystemExit, "separate review"):
                    resume.supervise(90)
            self.assertEqual(responses, [False, False])
            self.assertEqual(json.loads(pause.read_bytes())["reason"], "user hold")

    def test_capacity_never_spends_the_last_hundred(self):
        from cwci.miner import capacity
        self.assertEqual([capacity(n) for n in (99,100,101,105,107)],[0,0,1,5,6])



if __name__ == "__main__":
    import unittest
    unittest.main()
