import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from cwci import core, miner


class TestAntiBanMinerV750(unittest.TestCase):
    def test_etag_304_returns_cached_body_without_quota_loss(self):
        with tempfile.TemporaryDirectory() as td:
            orig_root = core.ROOT
            try:
                core.ROOT = Path(td)
                core._GH_GONE_CACHE.clear()
                calls = []

                class FakeResp:
                    def __init__(self, status_code, payload=None, headers=None):
                        self.status_code = status_code
                        self._payload = payload
                        self.content = json.dumps(payload).encode() if payload is not None else b""
                        self.headers = headers or {}
                        self.text = self.content.decode()

                    def json(self):
                        return self._payload

                def fake_req(endpoint, *, token, method=None, data=None, accept=None, if_none_match=None, timeout=60):
                    calls.append(if_none_match)
                    if if_none_match == '"v1-etag"':
                        return FakeResp(304, None)
                    return FakeResp(200, {"workflow_runs": [{"id": 42}]}, {"ETag": '"v1-etag"'})

                with mock.patch.dict(os.environ, {"CWCI_FAST_GH_HTTP": "1", "CWCI_GH_ETAG_CACHE": "1"}):
                    with mock.patch.object(core, "get_active_gh_token", return_value="ghp_test"):
                        with mock.patch.object(core, "fast_gh_http_request", side_effect=fake_req):
                            r1 = core.api("repos/org/repo/actions/runs?per_page=10")
                            r2 = core.api("repos/org/repo/actions/runs?per_page=10")
                self.assertEqual(r1, {"workflow_runs": [{"id": 42}]})
                self.assertEqual(r2, {"workflow_runs": [{"id": 42}]})
                self.assertEqual(calls, [None, '"v1-etag"'])
            finally:
                core.ROOT = orig_root

    def test_410_negative_cache_stops_repeat_requests(self):
        with tempfile.TemporaryDirectory() as td:
            orig_root = core.ROOT
            try:
                core.ROOT = Path(td)
                core._GH_GONE_CACHE.clear()
                hit_count = [0]

                class Fake410:
                    status_code = 410
                    content = b"expired"
                    text = "expired"
                    headers = {}

                def fake_req(*args, **kwargs):
                    hit_count[0] += 1
                    return Fake410()

                with mock.patch.dict(os.environ, {"CWCI_FAST_GH_HTTP": "1"}):
                    with mock.patch.object(core, "get_active_gh_token", return_value="ghp_test"):
                        with mock.patch.object(core, "fast_gh_http_request", side_effect=fake_req):
                            with self.assertRaises(RuntimeError):
                                core.api("repos/org/repo/actions/jobs/999/logs", raw=True)
                            with self.assertRaises(RuntimeError):
                                core.api("repos/org/repo/actions/jobs/999/logs", raw=True)
                self.assertEqual(hit_count[0], 1)
            finally:
                core.ROOT = orig_root

    def test_blobless_git_range_computes_diff_locally_with_zero_api_calls(self):
        with tempfile.TemporaryDirectory() as td:
            repo_dir = Path(td) / "work"
            bare_dir = Path(td) / "bare.git"
            repo_dir.mkdir()
            env = dict(
                os.environ,
                GIT_AUTHOR_NAME="t",
                GIT_AUTHOR_EMAIL="t@t",
                GIT_COMMITTER_NAME="t",
                GIT_COMMITTER_EMAIL="t@t",
            )
            subprocess.run(["git", "init", "-q"], cwd=repo_dir, check=True, env=env)
            (repo_dir / "a.py").write_text("x = 1\n")
            (repo_dir / "b.py").write_text("y = 1\n")
            subprocess.run(["git", "add", "."], cwd=repo_dir, check=True, env=env)
            subprocess.run(["git", "commit", "-q", "-m", "base"], cwd=repo_dir, check=True, env=env)
            wrong = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=repo_dir, text=True).strip()

            (repo_dir / "a.py").write_text("\n".join(f"x_{i} = {i}" for i in range(40)) + "\n")
            (repo_dir / "b.py").write_text("\n".join(f"y_{i} = {i}" for i in range(40)) + "\n")
            subprocess.run(["git", "add", "."], cwd=repo_dir, check=True, env=env)
            subprocess.run(["git", "commit", "-q", "-m", "fix core logic"], cwd=repo_dir, check=True, env=env)
            right = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=repo_dir, text=True).strip()

            subprocess.run(["git", "clone", "--bare", "-q", str(repo_dir), str(bare_dir)], check=True, env=env)

            with mock.patch.object(miner, "_ensure_blobless_mirror", return_value=bare_dir):
                res = miner._blobless_git_range("org/repo", wrong, right)
            self.assertIsNotNone(res)
            compare, reason = res
            self.assertIsNone(reason)
            self.assertEqual(compare["_source"], "local_blobless_git")
            self.assertEqual(len(compare["files"]), 2)
            self.assertIn("diff --git a/a.py b/a.py", compare["_raw_patch"])

    def test_graphql_batch_fix_prs_filters_non_success_before_rest(self):
        fake_gql = {
            "data": {
                "repository": {
                    "pullRequests": {
                        "nodes": [
                            {
                                "title": "fix(ci): resolve deadlock",
                                "mergedAt": "2026-12-05T10:00:00Z",
                                "baseRefOid": "aaa",
                                "headRefOid": "bbb",
                                "commits": {"nodes": [{"commit": {"statusCheckRollup": {"state": "SUCCESS"}}}]},
                            },
                            {
                                "title": "fix(ci): still red",
                                "mergedAt": "2026-12-05T10:00:00Z",
                                "baseRefOid": "ccc",
                                "headRefOid": "ddd",
                                "commits": {"nodes": [{"commit": {"statusCheckRollup": {"state": "FAILURE"}}}]},
                            },
                        ]
                    }
                }
            }
        }
        with mock.patch.object(miner, "cached", return_value=fake_gql):
            prs = miner._graphql_batch_fix_prs("org/repo", "2026-11-01")
        self.assertEqual(len(prs), 1)
        self.assertEqual(prs[0]["head"]["sha"], "bbb")


if __name__ == "__main__":
    unittest.main()
