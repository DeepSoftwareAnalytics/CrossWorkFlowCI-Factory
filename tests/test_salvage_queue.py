import json
import tempfile
import unittest
from pathlib import Path

from cwci import packager


class TestSalvageBuildReadyQueue(unittest.TestCase):
    def test_merges_and_deduplicates_salvage_rows(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = Path(tmp)
            row_a = {
                "repository": "org/repo-a",
                "wrong": "aaaa1111bbbb2222cccc3333dddd4444eeee5555",
                "right": "1111aaaa2222bbbb3333cccc4444dddd5555eeee",
                "workflows": [".github/workflows/ci.yml"],
            }
            row_b = {
                "repository": "org/repo-b",
                "wrong": "bbbb1111cccc2222dddd3333eeee4444ffff5555",
                "right": "2222bbbb3333cccc4444dddd5555eeee6666ffff",
                "workflows": [".github/workflows/test.yml"],
            }
            (store / "queue.json").write_text(json.dumps({"build_ready": [row_a]}))
            (store / "salvage_build_ready.json").write_text(json.dumps([row_a, row_b]))

            merged = packager._load_build_ready_rows(store)
            self.assertEqual(len(merged), 2)
            self.assertFalse(merged[0].get("salvage_override", False))
            self.assertEqual(merged[1]["repository"], "org/repo-b")
            self.assertTrue(merged[1]["salvage_override"])

    def test_missing_or_corrupt_salvage_file_falls_back(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = Path(tmp)
            row_a = {
                "repository": "org/repo-a",
                "wrong": "aaaa1111bbbb2222cccc3333dddd4444eeee5555",
                "right": "1111aaaa2222bbbb3333cccc4444dddd5555eeee",
                "workflows": [".github/workflows/ci.yml"],
            }
            (store / "queue.json").write_text(json.dumps({"build_ready": [row_a]}))
            self.assertEqual(len(packager._load_build_ready_rows(store)), 1)
            (store / "salvage_build_ready.json").write_text("{not-json")
            self.assertEqual(len(packager._load_build_ready_rows(store)), 1)


if __name__ == "__main__":
    unittest.main()
