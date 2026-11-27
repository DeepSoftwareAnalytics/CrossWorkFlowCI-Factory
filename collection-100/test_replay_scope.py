import hashlib
import tempfile
import unittest
from pathlib import Path
from collect import save
from replay_scope import excluded, exclusions, retained_failures


class TestReplayScope(unittest.TestCase):
    def test_mixed_workflow_preserves_local_fault(self):
        path='.github/workflows/ci.yml'
        units=[dict(workflow=path, job='linux', step='Upload report'),
               dict(workflow=path, job='experimental')]
        def fault(job,step):
            return dict(name=job,conclusion='failure',steps=[dict(name=step,conclusion='failure')])
        run=dict(phase='fault',workflow=path,conclusion='failure',
                 jobs=[fault('linux','Upload report'),fault('experimental','Tests')])
        self.assertEqual(retained_failures(dict(workflow_runs=[run]),units),set())
        run['jobs'].append(fault('linux','Tests'))
        self.assertEqual(retained_failures(dict(workflow_runs=[run]),units),{path})
        self.assertFalse(excluded(units,path))

    def test_cross_platform_exemption_only_covers_reviewed_siblings(self):
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)
            commits = dict(fault='before', repair='after')
            red = '.github/workflows/red.yml'
            sibling = '.github/workflows/matrix.yml'
            units = [dict(kind='cross_platform', workflow=w, reason='Mandatory macOS matrix',
                          fault_blob='blob1', repair_blob='blob2') for w in (red, sibling)]
            save(folder/'full-ci-scope.json', {'replay_exclusions': dict(commits, units=units)})
            save(folder/'ground-truth.json', dict(commits, all_runs_inventoried=True,
                 failing_workflows_with_job_evidence=[red], all_pr_runs={'fault': [
                     dict(path=red, conclusion='failure'), dict(path=sibling, conclusion='cancelled')]}))
            self.assertEqual(exclusions(folder, commits), [])
            self.assertEqual(exclusions(folder, commits, target_faults=True), [units[1]])

    def test_scope_bound_to_original_pair(self):
        with tempfile.TemporaryDirectory() as d:
            folder=Path(d)
            unit=dict(workflow='.github/workflows/deploy.yml',kind='external_service',
                      reason='Only pushes an already verified artifact',fault_blob='a',repair_blob='b')
            proof = folder/'review.txt'
            proof.write_text('The only command publishes the artifact; build and tests run separately.')
            unit['regression_evidence'] = dict(file=proof.name,sha256=hashlib.sha256(proof.read_bytes()).hexdigest())
            save(folder/'full-ci-scope.json',dict(replay_exclusions=dict(fault='bad',repair='fix',units=[unit])))
            self.assertEqual(exclusions(folder,dict(fault='bad',repair='other')),[])
            self.assertEqual(exclusions(folder,dict(fault='bad',repair='fix')),[unit])
            proof.write_text('Scope has changed')
            self.assertEqual(exclusions(folder,dict(fault='bad',repair='fix')),[])
