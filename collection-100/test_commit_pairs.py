import unittest
from datetime import datetime, timedelta, timezone

from unittest.mock import patch
from commit_pairs import find_pairs, identity, screen
from gt_acceptance import scope_for_tree


class CommitPairTests(unittest.TestCase):
    def runs(self, sha, day, outcomes, branch='main', event='push', fork=1):
        timestamp=(datetime.now(timezone.utc)-timedelta(days=day)).isoformat()
        return [dict(id=day*10+i,head_sha=sha,head_branch=branch,event=event,head_repository={'id':fork},
                     path='.github/workflows/'+path+'.yml',conclusion=state,html_url='url',created_at=timestamp,
                     pull_requests=[{'number':7}]) for i,(path,state) in enumerate(outcomes.items())]

    def test_two_pairs_one_pr_and_nearest_joint_green(self):
        red={'a':'failure','b':'failure'}
        green={'a':'success','b':'success'}
        runs=self.runs('a',5,red)+self.runs('b',4,{'a':'success','b':'failure'})
        runs+=self.runs('c',3,green)+self.runs('d',2,red)+self.runs('e',1,green)
        pairs=find_pairs('owner/repo',runs)
        self.assertEqual([(p['parent'],p['child']) for p in pairs],[('a','c'),('d','e')])
        self.assertEqual({p['pr'] for p in pairs},{'https://github.com/owner/repo/pull/7'})
        self.assertEqual(len({identity(p['repo'],p['parent'],p['child']) for p in pairs}),2)

    def test_do_not_mix_refs_or_conflicting_retries(self):
        red=self.runs('a',3,{'a':'failure','b':'failure'})
        for kwargs in [dict(branch='other'),dict(fork=2)]:
            self.assertEqual(find_pairs('owner/repo',red+self.runs('b',1,{'a':'success','b':'success'},**kwargs)),[])
        mixed=red+self.runs('a',2,{'a':'success'})+self.runs('b',1,{'a':'success','b':'success'})
        self.assertEqual(find_pairs('owner/repo',mixed),[])

    def test_first_repository_green_includes_siblings_and_new_triggers(self):
        fault = self.runs('fault', 5, {'a':'failure','b':'failure','deploy':'success'})
        green = {'a':'success','b':'success','deploy':'success'}
        for changes in (dict(deploy='failure'),dict(deploy='cancelled'),dict(deploy='skipped'),
                        dict(extra='failure'),dict(deploy=None)):
            with self.subTest(changes=changes):
                mixed = {p:v for p,v in (green | changes).items() if v is not None}
                runs = fault + self.runs('intermediate', 4, mixed) + self.runs('repair', 3, green)
                children = [p['child'] for p in find_pairs('owner/repo',runs) if p['parent']=='fault']
                self.assertEqual(children,['intermediate','repair'] if changes=={'deploy':None} else ['repair'])

    def test_overlapping_failures_can_share_repair_commit(self):
        import current_history as history
        from contextlib import ExitStack

        for middle, expected in [
            ({'a':'failure','b':'success','c':'failure'}, 'existing_archive_for_scope_review'),
            ({'a':'failure','b':'failure','c':'success'}, 'nearer_failure_found'),
            ({'a':'failure','c':'failure'}, 'unconfirmed_workflow_transition'),
        ]:
            with self.subTest(middle=middle):
                runs = (self.runs('first',3,{'a':'failure','b':'failure','c':'success'})
                        + self.runs('middle',2,middle) + self.runs('green',1,dict.fromkeys('abc','success')))
                leads = find_pairs('owner/repo',runs)
                def snapshot(lead,sha):
                    by = {r['path']:[r] for r in runs if r['head_sha']==sha}
                    return by, {}, by
                def request(url,field):
                    if field=='stargazers_count':return {field:120}
                    return {field:[{'sha':{'green':'middle','middle':'first'}[url.rsplit('/',1)[1]]}]}
                with ExitStack() as mocks:
                    for name,options in [
                        ('retained',dict(side_effect=snapshot)), ('request',dict(side_effect=request)),
                        ('comparison',dict(side_effect=lambda repo,f,s:dict(status='ahead',merge_base_commit={'sha':f},
                                          files=[dict(filename='src/app.py')],ahead_by=2 if f=='first' else 1))),
                        ('executed_job',dict(return_value='executed')),
                        ('ARCHIVED',dict(new={('owner/repo',f,'green'):f for f in ('first','middle')},create=True))]:
                        mocks.enter_context(patch.object(history,name,**options))
                    decisions = {lead['parent']:history.verify(lead)['decision'] for lead in leads if lead['child']=='green'}
                    self.assertEqual(decisions['first'],expected)
                    self.assertEqual(decisions['middle'],'existing_archive_for_scope_review')

    def test_no_pr_and_different_triggers(self):
        red=self.runs('a',2,{'a':'failure','b':'failure'},event='schedule')
        green=self.runs('b',1,{'a':'success','b':'success'},event='workflow_dispatch')
        for run in red+green:run.pop('pull_requests')
        lead,=find_pairs('owner/repo',red+green)
        def api_response(endpoint,field):
            if endpoint=='repos/owner/repo':return dict(stargazers_count=120,language='Go')
            if '/compare/a...b?' in endpoint:return dict(status='ahead',merge_base_commit={'sha':'a'},files=[{}]*15,ahead_by=1)
            self.assertNotIn('event=',endpoint)
            self.assertIn('/actions/runs?',endpoint)
            return dict(total_count=2,workflow_runs=red if 'head_sha=a' in endpoint else green)
        with patch('commit_pairs.request',side_effect=api_response), patch('commit_pairs.executed_job',return_value='executed'):
            for url in (None,'https://github.com/owner/repo/pull/99'):
                status,row=screen(dict(lead,pr=url))
                self.assertEqual(status,'qualified')
                self.assertEqual(row['pair_changed_files'],15)
                self.assertEqual(row['runs']['repair'][0]['event'],'workflow_dispatch')
        _,missing,_=scope_for_tree({'w':{'on':['schedule'],'jobs':{}}},[dict(path='x',conclusion='success',event='schedule')])
        self.assertIn('w',missing)

    def test_push_only_unobserved_workflow_needs_review(self):
        _,unknown,_=scope_for_tree({'p':{'on':['push'],'jobs':{}}},[],'push')
        self.assertEqual(unknown,{'p'})
