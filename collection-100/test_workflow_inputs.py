from unittest import TestCase
from unittest.mock import patch
from hashlib import sha1
from base64 import b64encode
from pathlib import Path

import bundle_factory as f
import reusable_workflows as reuse
from checkout_evidence import project_checkouts


class CheckoutEvidence(TestCase):
    def segment(self, repo, revision):
        return f'##[group]Run actions/checkout@v4\nSyncing repository: {repo}\n[command]/usr/bin/git log -1 --format=%H\n{revision}\n'

    def test_project_not_tool_and_conflict_not_guessed(self):
        project=self.segment('org/App','a'*40)
        external=self.segment('vendor/tool','b'*40)
        self.assertEqual(project_checkouts(project+external,'org/app'),['a'*40])
        self.assertEqual(project_checkouts(external,'org/app'),[])
        self.assertEqual(project_checkouts(project+self.segment('org/app','c'*40),'org/app'),['a'*40,'c'*40])
        unrelated='##[group]Run echo diagnostic\n[command]/usr/bin/git log -1 --format=%H\n'+'f'*40
        self.assertEqual(project_checkouts(project+unrelated,'org/app'),['a'*40])

    def test_only_literal_signal_can_omit_checkout(self):
        j={'runs-on':'ubuntu-24.04','steps':[{'run':'true'}]}
        self.assertTrue(f.literal_signal(dict(j,needs='tests')))
        for change in ({'env':{'BASH_ENV':'setup'}},{'steps':[{'run':'true || false'}]},
                       {'steps':[{'uses':'org/composite@v1'}]}):
            self.assertFalse(f.literal_signal(dict(j,**change)))
        entry={'conclusion':'success','run':3,'attempt':1,'sha256':'f'*64}
        log='##[group]Run true\n##[endgroup]\nCleaning up orphan processes\n'
        obs={'developer':(entry,'m',{'conclusion':'success','steps':[{'name':'Run true','conclusion':'success'}]},log)}
        with patch.object(f,'local_image',return_value='pinned'):
            cell,_,_=f.compile_cell({'target_workflows':[]},'ci','signal',j,obs,None,None,{},False)
            self.assertEqual(cell['engine'],'literal_true')
            self.assertEqual(cell['observed']['developer']['exit'],0)


class WorkflowCalls(TestCase):
    rev='a'*40
    entry={'head':'h','run':7,'attempt':2,'path':'.github/workflows/ci.yml'}

    def test_named_ref_requires_matching_attempt_and_head(self):
        ref={'path':'org/lib/.github/workflows/test.yml@refs/heads/main','sha':self.rev}
        run=dict(id=7,run_attempt=2,head_sha='h',path=self.entry['path'],referenced_workflows=[ref])
        for item, valid in ((run,True),(dict(run,run_attempt=3),False),(dict(run,head_sha='old'),False)):
            with patch.object(reuse,'cached',side_effect=lambda route:{'workflow_runs':[item]} if '?' in route else None):
                if valid:
                    self.assertEqual(reuse.pinned_call('org/lib/.github/workflows/test.yml@main','org/app',self.entry)[2],self.rev)
                else:
                    with self.assertRaisesRegex(ValueError,'unambiguous'):
                        reuse.pinned_call('org/lib/.github/workflows/test.yml@main','org/app',self.entry)

    def test_pinned_child_is_archived_expanded_and_checked(self):
        raw=b'on: workflow_call\njobs:\n  compile: {runs-on: ubuntu-24.04, steps: [{run: true}]}\n  test: {needs: compile, runs-on: ubuntu-24.04, steps: [{run: true}]}\n'
        path='.github/workflows/test.yml'
        response=dict(type='file',encoding='base64',path=path,content=b64encode(raw).decode(),
                      sha=sha1(b'blob '+str(len(raw)).encode()+b'\0'+raw).hexdigest())
        caller={'uses':'org/lib/'+path+'@'+self.rev}
        doc={'jobs':{'ci':caller,'gate':{'needs':'ci','steps':[{'run':'true'}]}}}
        with patch.object(reuse,'cached',return_value=response):
            files={};proof={}
            jobs=reuse.expand_calls(doc,'org/app',Path('.'),self.entry,files,proof)['jobs']
            self.assertEqual(jobs['ci/test']['name'],'ci / test')
            self.assertEqual(jobs['ci/test']['needs'],['ci/compile'])
            self.assertEqual(jobs['gate']['needs'],['ci/compile','ci/test'])
            self.assertEqual(files[proof['ci']['path']],raw)
            caller['secrets']='inherit'
            with self.assertRaisesRegex(ValueError,'secrets'):
                reuse.expand_calls(doc,'org/app',Path('.'),self.entry,{}, {})
            response['sha']='f'*40
            with self.assertRaisesRegex(ValueError,'blob mismatch'):
                reuse.read_pinned('org/lib',path,self.rev,Path('.'),'org/app')
