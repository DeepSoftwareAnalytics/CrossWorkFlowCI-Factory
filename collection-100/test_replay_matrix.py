import hashlib
import json
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from zipfile import ZipFile

from current_pelican_trial import pest_signature
from replay_matrix import original_jobs


class MatrixSelection(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.actions = self.folder/'actions'
        self.actions.mkdir()
        self.path = '.github/workflows/lint.yaml'
        self.entries = []
        self.row = dict(repository='pelican/panel', fault='a'*40, success='b'*40, target_workflows=[
            dict(workflow=self.path,run=41,failed_jobs=[dict(name='PHPStan (8.4)',steps=['PHPStan']),
                                                       dict(name='PHPStan (8.5)',steps=['PHPStan'])])])

    def archive(self,side,run,action_failure=False):
        path = self.actions/f'{run}.zip'
        jobs={}
        with ZipFile(path,'w') as z:
            for n,version in enumerate(('8.4.27','8.5.12')):
                minor=version.rsplit('.',1)[0]
                member=f'{n if side=="fault" else n+3}_PHPStan ({minor}).txt'
                log=f'Installed PHP {version}\nAdded composer 2.11.2\n'
                if side=='fault':
                    log+=("##[error]The process '/some/bundle' failed with exit code 6\n" if action_failure
                          else "##[error]Process completed with exit code 1.\n")
                    if minor=='8.5':
                        log+='##[error]The operation was canceled.'
                z.writestr(member,log)
                jobs[member]={}
        self.entries.append(dict(side=side,run=run,attempt=1,head=self.row['fault' if side=='fault' else 'success'],
                                 path=self.path,conclusion='failure' if side=='fault' else 'success',
                                 archive=path.name,jobs=jobs,sha256=hashlib.sha256(path.read_bytes()).hexdigest()))
        (self.actions/'manifest.json').write_text(json.dumps(self.entries))

    def test_select_completed_matched_cell(self):
        self.archive('fault',99)
        self.archive('fault',41)
        self.archive('repair',42)
        jobs,holds=original_jobs(self.folder,self.row)
        self.assertEqual([(job['key'], job['version']) for job in jobs],[('phpstan-8.4','8.4.27')])
        self.assertEqual(jobs[0]['bindings']['fault']['entry']['run'],41)
        self.assertEqual(jobs[0]['bindings']['repair']['member'],'3_PHPStan (8.4).txt')
        self.assertEqual(holds[0]['job'],'PHPStan (8.5)')

    def test_action_process_exit_is_a_failure(self):
        self.archive('fault',41,action_failure=True)
        self.archive('repair',42)
        jobs,holds=original_jobs(self.folder,self.row)
        self.assertEqual([j['key'] for j in jobs],['phpstan-8.4'])
        self.assertEqual(len(holds),1)

    def test_missing_repair_is_pending(self):
        self.archive('fault',41)
        jobs,holds=original_jobs(self.folder,self.row)
        self.assertFalse(jobs)
        self.assertEqual(holds[0]['side'],'repair')

    def test_truncated_pest_title_retains_failing_file_and_assertion(self):
        summary, evidence=pest_signature('FAILED App\\Tests\\Integration\\Api\\CreateServ…\n'
            'Failed asserting that 422 is identical to 200.\n at tests/Api/CreateTest.php:92\nTests:  1 failed')
        self.assertEqual(summary,['1 failed'])
        self.assertIn('tests/Api/CreateTest.php',evidence)
        self.assertIn('Failed asserting that 422 is identical to 200.',evidence)

class LegacyRunIdentity(unittest.TestCase):
    def test_requires_consistent_recorded_runs_on_both_heads(self):
        path=Path(__file__).parent/'current-review/image-tools/capture_target_runs.py'
        spec=spec_from_file_location('capture_target_runs_test',path)
        capture=module_from_spec(spec)
        spec.loader.exec_module(capture)
        task=dict(repository={},commits={'fault':'a'*40,'repair':'b'*40},workflow_runs=[])
        inventories={}
        for i,(phase,sha) in enumerate(task['commits'].items(),1):
            task['workflow_runs'].append(dict(id=i,workflow='ci.yml',phase=phase,head_sha=sha))
            inventories[phase]=dict(workflow_runs=[dict(id=i,path='ci.yml',head_sha=sha,head_branch='work',
                                                         head_repository={'id':42})])
        self.assertEqual(capture.bind_head_repository(task,inventories,'work'),42)
        inventories['repair']['workflow_runs'][0]['head_repository']['id']=43
        with self.assertRaises(ValueError):
            capture.bind_head_repository(task,inventories,'work')
