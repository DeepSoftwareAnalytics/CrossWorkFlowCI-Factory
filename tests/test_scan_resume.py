import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import resume_quota_scan as resume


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
            with patch.object(resume, "STORE", store), patch.object(resume, "ROOT", store), patch.object(resume, "ACCOUNT", "tester"), patch.object(resume, "run", scan), patch.object(resume.time, "sleep"), patch.object(resume.subprocess, "check_output", return_value=headers):
                with self.assertRaisesRegex(SystemExit, "separate review"):
                    resume.supervise(90)
            self.assertEqual(responses, [False, False])
            self.assertEqual(json.loads(pause.read_bytes())["reason"], "user hold")

    def test_capacity_never_spends_the_last_hundred(self):
        from scan_workflow_runs import capacity
        self.assertEqual([capacity(n) for n in (99,100,101,105,107)],[0,0,1,5,6])
