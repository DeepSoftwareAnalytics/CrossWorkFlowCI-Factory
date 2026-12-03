import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import harbor_repo_health as health


class HarborRepoHealthTest(unittest.TestCase):
    def test_flaky_circuit_breaker_rules_and_accepted_protection(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            hi = root / "harbor-intake"
            rp = hi / "review-packets"
            c100 = hi / "campaign-100"

            def put_sem(repo, idx, state):
                p = rp / repo.replace("/", "__") / f"pair{idx}" / "semantic.json"
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_text(json.dumps({"state": state}))

            def put_adm(repo, idx, status):
                p = c100 / "evidence" / f"task-{repo.replace('/', '-')}-{idx}" / "evaluations" / "sig" / "admission.json"
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_text(json.dumps({"repository": repo, "wrong": f"w{idx}", "right": f"r{idx}", "status": status}))

            # 1. Pure flaky semantic sink: 3 outside_scope, 0 hard -> blocked
            for i in range(3):
                put_sem("org/flaky-only", i, "outside_scope")

            # 2. High-ratio flaky repo: 8 outside_scope, 2 hard -> blocked
            for i in range(8):
                put_sem("org/mteb-like", i, "outside_scope")
            for i in range(2):
                put_sem("org/mteb-like", 10 + i, "hard")

            # 3. Repeated offline eval failure repo: 3 failed pairs, 0 accepted -> blocked
            for i in range(3):
                put_adm("org/eval-broken", i, "nop_unexpected_job_outcome")

            # 4. Accepted repo must NEVER be auto-blocked even with noise
            for i in range(6):
                put_sem("org/proven-good", i, "outside_scope")
            acc = c100 / "accepted" / "org__proven-good" / "abc.json"
            acc.parent.mkdir(parents=True, exist_ok=True)
            acc.write_text(json.dumps({"repository": "org/proven-good"}))

            # 5. Healthy repo with 2 outside_scope and 1 hard -> NOT blocked
            put_sem("org/healthy", 0, "outside_scope")
            put_sem("org/healthy", 1, "outside_scope")
            put_sem("org/healthy", 2, "hard")

            # 6. Manual override allow/block
            (hi / "blocked-repos.json").write_text(json.dumps({
                "block": ["org/manual-ban"],
                "allow": ["org/eval-broken"],
            }))

            tripped = health.evaluate_flaky_repos(root)
            self.assertIn("org/flaky-only", tripped)
            self.assertIn("org/mteb-like", tripped)
            self.assertIn("org/manual-ban", tripped)
            self.assertNotIn("org/eval-broken", tripped)   # allowed by override
            self.assertNotIn("org/proven-good", tripped)   # protected by accepted >= 1
            self.assertNotIn("org/healthy", tripped)
            self.assertTrue((hi / "flaky-repo-breaker.json").is_file())


if __name__ == "__main__":
    unittest.main()
