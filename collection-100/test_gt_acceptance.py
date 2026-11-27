import hashlib
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from collect import save
import gt_acceptance as gate
import developer_batch as batch


class TestFullGT(unittest.TestCase):
    def test_only_error_type_is_optional(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder=Path(tmp)
            (folder/'ci.yml').write_text('workflow')
            (folder/'developer-fix.patch').write_text('test patch')
            (folder/'failed.log').write_text('failure')
            task=dict(commits=dict(fault='bad',repair='good'),coverage=dict.fromkeys(gate.MATERIALS,'present'),repository=dict(
                repo='a/b',pr='p',stars=150,merged_at='date'),workflows=dict(
                fault={'a':'ci.yml'},repair={'a':'ci.yml'}),execution_counts={'1':dict(jobs=1,steps=1,failed_jobs=1,failed_steps=1,complete=True)},
                workflow_runs=[dict(id=1,jobs_complete=True,conclusion='failure',jobs=[
                    dict(conclusion='failure',steps=[dict(name='test',conclusion='failure')])])],
                execution_logs=[dict(source='github_failed_job',file='failed.log',run_id=1)])
            self.assertEqual(gate.material_gaps(folder,task),[])
            (folder/'failed.log').unlink()
            self.assertIn('original_failure_log',gate.material_gaps(folder,task))
            del task['coverage']['execution_counts']
            self.assertIn('execution_counts',gate.material_gaps(folder,task))

    def test_green_sibling_needs_its_own_patched_run(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);folder=root/'case';folder.mkdir()
            cfg={w:{'on':'pull_request','jobs':{'job':{}}} for w in ['a','b','c','unobserved']}
            cfg['nightly']={'on':'schedule','jobs':{'job':{}}}
            seen,unknown,excluded=gate.scope_for_tree(cfg,[dict(path=w,conclusion='success') for w in 'abc'])
            self.assertEqual(unknown,{'unobserved'})
            self.assertIn('nightly',excluded)
            needed={w:{w+'-job'} for w in seen}
            doc={'workflows':{}}
            def record(w):
                log=folder/(w+'.log');log.write_text('patched run '+w)
                doc['workflows'][w]=dict(outcome='success',log=log.name,log_sha256=hashlib.sha256(log.read_bytes()).hexdigest())
            def covered():
                save(folder/'developer-replay.json',doc)
                with patch.object(gate,'ROOT',root/'collection'):
                    return gate.verified_workflows(folder,{'evidence':'case/developer-replay.json'},cfg,needed)
            record('a');record('b')
            self.assertEqual(covered(),{'a','b'})
            record('c');self.assertEqual(covered(),seen)
            (folder/'c.log').write_text('different evidence')
            self.assertNotIn('c',covered())

    def test_public_acceptance_gate_rejects_partial_or_history_only(self):
        with patch.object(batch,'candidate_replay',return_value=None):
            self.assertIsNone(batch.replay_evidence(Path('candidate')))
        with patch.object(batch,'candidate_replay',return_value={'workflows':['a','b']}), patch.object(
                gate,'review',return_value={'status':'incomplete'}):
            self.assertIsNone(batch.replay_evidence(Path('candidate')))


if __name__=='__main__':unittest.main()
