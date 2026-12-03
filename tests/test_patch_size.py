import unittest

from patch_size import effective_lines, patch_summary


class PatchSizeTest(unittest.TestCase):
    def test_plain_and_git_diffs_give_same_counts(self):
        a = "--- a/src/a.py\n+++ b/src/a.py\n"
        b = "--- a/src/b.py\n+++ b/src/b.py\n"
        edit = "@@ -1 +1,2 @@\n-old_value\n+new_value\n+extra_value\n"
        for patch in (
            a + edit + b + edit,
            "diff --git a/src/a.py b/src/a.py\n" + a + edit + "diff --git a/src/b.py b/src/b.py\n" + b + edit,
            "diff --git a/src/a.py b/src/a.py\n" + edit + "diff --git a/src/b.py b/src/b.py\n" + edit,
        ):
            with self.subTest(patch=patch):
                self.assertEqual(patch_summary(patch), {"src/a.py": 3, "src/b.py": 3})

    def test_header_like_code_in_a_hunk(self):
        patch = "--- a/a.py\n+++ b/a.py\n@@ -1 +1 @@\n--- old_variable\n+++ new_variable\n"
        self.assertEqual(patch_summary(patch), {"a.py": 2})

    def test_new_deleted_and_ignored_files(self):
        patch = (
            "--- /dev/null\n+++ b/new name.py\t2026-11-30\n@@ -0,0 +1 @@\n+new_value\n"
            "--- a/old.py\t2026-11-30\n+++ /dev/null\n@@ -1 +0,0 @@\n-old_value\n"
            "--- a/vendor/dependency.py\n+++ b/vendor/dependency.py\n@@ -0,0 +1 @@\n+some_value\n"
            "--- a/Makefile\n+++ b/Makefile\n@@ -0,0 +1 @@\n+ignored_value\n"
        )
        self.assertEqual(patch_summary(patch), {"new name.py": 1, "old.py": 1})

    def test_quoted_path_whitespace_and_generated_code(self):
        patch = (
            '--- "a/with\\tname.py"\n+++ "b/with\\tname.py"\n@@ -1 +1,2 @@\n'
            '-value = other\n+value=other\n+third_value\n'
            '--- a/protocol_pb2.py\n+++ b/protocol_pb2.py\n@@ -0,0 +1 @@\n+generated_value\n'
        )
        counts = patch_summary(patch)
        self.assertEqual(counts["with\tname.py"], 1)
        self.assertEqual(effective_lines(counts), 1)
