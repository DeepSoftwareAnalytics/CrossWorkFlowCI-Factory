import json
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

import harbor_intake


class HarborDifficultyTest(unittest.TestCase):
    def test_collection_registers_distinct_repairs_and_keeps_each_fault(self):
        rows = [dict(repository="org/repo", wrong=fault, right="s", workflows={"ci.yml": fault})
                for fault in ("f1", "f2")]
        reviews = {harbor_intake.pair_key(row): {"reason": row["wrong"]} for row in rows}
        index = harbor_intake.collected_tasks(rows, reviews)
        self.assertEqual(index["count"], 1)
        faults = index["tasks"]["org/repo@s"]["faults"]
        self.assertEqual(set(faults), {"f1", "f2"})
        self.assertEqual(faults["f2"]["review"], reviews[harbor_intake.pair_key(rows[1])])

    def test_concurrent_reviews_are_merged(self):
        with tempfile.TemporaryDirectory() as directory, patch.object(harbor_intake, "ROOT", Path(directory)):
            store = Path(directory) / "harbor-intake"
            store.mkdir()
            def submit(n):
                row = dict(repository="org/repo", wrong=str(n), right="s")
                review = dict(decision="needs_evidence", reason=f"Check job {n}")
                harbor_intake.record_review(row, review)
                return harbor_intake.pair_key(row)
            with ThreadPoolExecutor(max_workers=6) as pool:
                keys = set(pool.map(submit, range(24)))
            self.assertEqual(set(json.loads((store / "difficulty-reviews.json").read_bytes())), keys)

    def test_only_reviewed_pair_with_available_evidence_enters_build_queue(self):
        with tempfile.TemporaryDirectory() as directory, patch.object(harbor_intake, "ROOT", Path(directory)):
            root = Path(directory)
            store = root / "harbor-intake"
            store.mkdir()
            (store / "policy.json").write_text(json.dumps({
                "existing_pairs": [], "minimum_developer_effective_lines": 20,
            }))
            candidate = dict(repository="Org/Repo", wrong="f", right="s",
                             developer_effective_line_ceiling=25, workflows=[{"workflow": "ci.yml"}])
            path = root / "harvest/pairs/org/fs/candidate.json"
            path.parent.mkdir(parents=True)
            path.write_text(json.dumps(candidate))
            key = harbor_intake.pair_key(candidate)
            review = dict(decision="hard", reason="Two preserved constraints",
                          dependency_chain=["source", "mapper", "query"],
                          regression_constraint="Query retains the caller filter",
                          evidence={"failure": str(root / "failure.log"), "repair": str(root / "patch")})
            for name in ("failure.log", "patch"):
                (root / name).touch()
            reviews = store / "difficulty-reviews.json"
            for review_key, record, expected in (
                (key + "other", review, "pending_causal_review"),
                (key, dict(review, dependency_chain=["mapper"] * 3), "pending_causal_review"),
                (key, dict(review, decision="simple", sufficient_change="Mock one dependency"), "excluded_simple"),
                (key, review, "build_ready"),
            ):
                with self.subTest(expected=expected, key=review_key):
                    reviews.write_text(json.dumps({review_key: record}))
                    queues = harbor_intake.collect(publish=False)
                    self.assertEqual(queues["new_pairs"], 1)
                    self.assertEqual(len(queues[expected]), 1)
            (root / "patch").unlink()
            self.assertEqual(len(harbor_intake.collect(publish=False)["pending_causal_review"]), 1)


if __name__ == "__main__":
    unittest.main()
