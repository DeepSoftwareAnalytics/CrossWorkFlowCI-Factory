from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import commit_pairs
from fast_archive import gt_has_reviewed_code_change
from repair_difficulty import comparison_lacks_project_code, lacks_project_code, simple_comparison
from replay_scope import all_jobs_allow_failure


class CollectionRules(unittest.TestCase):
    def test_tiny_replacements_stop_before_workflow_queries(self):
        files = [dict(status='modified',filename='src/a',changes=4,
                      patch='@@ -1,2 +1,2 @@\n-a\n-b\n+c\n+d')]
        with patch.object(commit_pairs,'comparison',return_value=dict(
                status='ahead',merge_base_commit={'sha':'bad'},files=files)), patch.object(
                commit_pairs,'request',return_value={'stargazers_count':300}), patch.object(
                commit_pairs,'inventory',side_effect=AssertionError):
            status, _ = commit_pairs.screen(dict(repo='o/r',parent='bad',child='good'))
            self.assertEqual(status,'excluded_simple')

    def test_noncode_commit_pair_stops_before_ci_collection(self):
        files = [dict(filename=p) for p in ('pyproject.toml', 'README.md')]
        compare = dict(status='ahead', merge_base_commit={'sha':'bad'}, files=files)
        with patch.object(commit_pairs, 'comparison', return_value=compare), patch.object(
                commit_pairs, 'request', return_value={'stargazers_count':300}) as request:
            status, paths = commit_pairs.screen(dict(repo='o/r', parent='bad', child='good'))
        self.assertEqual(status, 'excluded_no_code')
        self.assertEqual(set(paths), {'pyproject.toml', 'README.md'})
        self.assertEqual(request.call_count, 1)

    def test_mixed_and_ambiguous_paths_are_not_rejected_by_name(self):
        for path in ('src/main.py', 'Makefile', 'scripts/bootstrap'):
            self.assertFalse(lacks_project_code(['config.yaml', path]))
        self.assertFalse(comparison_lacks_project_code([dict(previous_filename='main.py', filename='README.md')]))
        self.assertFalse(comparison_lacks_project_code([{}]))

    def test_test_code_qualifies_but_test_data_alone_does_not(self):
        self.assertTrue(lacks_project_code(["tests/expected.json", "tests/README.md"]))
        for path in ('tests/test_env.py', 'src/main_test.go', 'src/app.test.ts', 'spec/model_spec.rb'):
            self.assertFalse(lacks_project_code([path, 'config.yaml']))
            self.assertFalse(lacks_project_code([path, 'src/main.py']))

    def test_acceptance_checks_the_actual_reference_diff(self):
        def diff(path):
            return f'diff --git a/{path} b/{path}\n--- a/{path}\n+++ b/{path}\n@@ -1 +1 @@\n-old\n+new\n'

        with TemporaryDirectory() as tmp:
            gt = Path(tmp)/'reference.patch'
            gt.write_text(diff('config.yaml'))
            self.assertFalse(gt_has_reviewed_code_change(gt, {'gt_code_paths':['main.py']}))
            self.assertFalse(gt_has_reviewed_code_change(gt, {'gt_code_paths':['config.yaml']}))
            gt.write_text(diff('tests/test_main.py'))
            self.assertFalse(gt_has_reviewed_code_change(gt, {'gt_code_paths':['tests/test_main.py']}))
            self.assertTrue(gt_has_reviewed_code_change(gt, {
                'gt_code_paths':['tests/test_main.py'], 'test_coverage_evidence':'reviewed assertion and coverage comparison'}))
            gt.write_text(diff('config.yaml') + diff('main.py'))
            self.assertTrue(gt_has_reviewed_code_change(gt, {'gt_code_paths':['main.py']}))

    def test_truncated_and_nontrivial_patches_need_review(self):
        for lines, count in [('-a\n+b',9), ('+a\n+b\n+c',3)]:
            self.assertIsNone(simple_comparison([dict(patch='@@ -1 +1 @@\n'+lines, changes=count)]))

    def test_mixed_jobs_and_conditional_matrix_are_not_whole_workflow_exemptions(self):
        optional = {'continue-on-error':'true'}
        self.assertTrue(all_jobs_allow_failure({'jobs':{'one':optional,'two':optional}}))
        for job in [{}, {'continue-on-error':'${{ matrix.optional }}'}]:
            self.assertFalse(all_jobs_allow_failure({'jobs':{'one':optional,'two':job}}))
