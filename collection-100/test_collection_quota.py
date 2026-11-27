from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
import commit_pairs
from unittest import TestCase
from unittest.mock import patch
import subprocess

from collect import github_read, run_metadata
import audit
import replay_preflight


class TestQuota(TestCase):
    def test_old_first_page_and_separate_second_page(self):
        with TemporaryDirectory() as d, patch.object(audit,'REST',Path(d)):
            key='repos/a/b/actions/runs/99/jobs?per_page=100'
            audit.cache_paths(key)[1].write_text('{"p":1}')
            audit.cache_paths(key+'&page=2')[0].write_text('{"p":2}')
            with patch.object(github_read,'json_response',side_effect=AssertionError):
                self.assertEqual(audit.api(key),{'p':1})
                self.assertEqual(audit.api(key+'&page=1'),{'p':1})
                self.assertEqual(audit.api(key+'&page=2'),{'p':2})

    def test_simultaneous_aliases_share_request(self):
        enter,release=Event(),Event()
        def fetch(*args,**kwargs):
            enter.set()
            self.assertTrue(release.wait(3))
            return subprocess.CompletedProcess([],0,'{"ok":true}','')
        with TemporaryDirectory() as d, patch.object(audit,'REST',Path(d)), patch.object(
                github_read,'json_response',side_effect=fetch) as network, ThreadPoolExecutor(8) as pool:
            key='repos/a/b/actions/runs/99/jobs?per_page=100'
            futures=[pool.submit(audit.api,key+('&page=1' if i%2 else '')) for i in range(8)]
            self.assertTrue(enter.wait(2))
            release.set()
            self.assertTrue(all(f.result()=={'ok':True} for f in futures))
            self.assertEqual(network.call_count,1)

    def test_preflight_parallel_jobs_and_absent_runner(self):
        row=dict(repo='other/project',id='synthetic',fault='f',repair='r',runs={})
        for side in ('fault','repair'):
            row['runs'][side]=[dict(workflow='ci'+str(i),run_id=i,conclusion='failure' if side=='fault' else 'success')
                               for i in (1,2)]
        job=dict(id=1,name='test',labels=['ubuntu-24.04'],conclusion='success',
                 started_at='2026-10-01T00:00:00Z',completed_at='2026-10-01T00:16:00Z')
        with patch.object(replay_preflight,'cached',return_value=dict(total_count=1,jobs=[job])):
            report=replay_preflight.assess(row)
        self.assertEqual((report['historical_job_seconds'],report['estimated_wall_lower_seconds']),(3840,1920))
        self.assertEqual(report['status'],'needs_runner')

    def test_cooldown_cache_miss_and_metadata_fallback(self):
        with patch.object(subprocess,'run',side_effect=AssertionError):
            with self.assertRaises(github_read.CacheMiss):
                github_read.cached_only(lambda _:github_read.run(['gh','api','test']),None)
        row={'repo':'a/b','run_metadata':{'5':dict(status='completed',run_attempt=1,head_sha='a')}}
        with patch('collect.api',return_value={'head_commit':'full'}) as api:
            self.assertEqual(run_metadata(row,5,['head_sha'])['head_sha'],'a')
            self.assertEqual(run_metadata(row,5,['head_commit']),{'head_commit':'full'})
            self.assertEqual(api.call_count,1)

    def test_quota_feedback_and_out_of_order_headers(self):
        with patch.object(github_read,'_quota',{}):
            for value in [500,225,300]:
                github_read.observe({'x-ratelimit-resource':'core','x-ratelimit-remaining':value,'x-ratelimit-reset':2000})
            self.assertEqual(github_read._quota['core'],(225,2000))
            self.assertGreaterEqual(github_read.interval('core',1000),5)
            self.assertEqual(github_read.interval('core',2100),github_read.MIN_REQUEST_INTERVAL)

    def test_local_git_comparison_reuses_linear_commits(self):
        with TemporaryDirectory() as d:
            root=Path(d)
            repo=root/'benchmark/sources/sample__repo'
            repo.mkdir(parents=True)
            def git(*args):
                return subprocess.check_output(['git','-C',str(repo),'-c','user.name=Test','-c','user.email=test@example.invalid',*args],
                                               text=True).strip()
            git('init','-q')
            file=repo/'test.txt'
            shas=[]
            for v in ('red','partial','green'):
                file.write_text(v)
                git('add','test.txt')
                git('commit','-qm',v)
                shas.append(git('rev-parse','HEAD'))
            with patch.object(commit_pairs,'ROOT',root/'collection-100'):
                data=commit_pairs.local_comparison('sample/repo',shas[0],shas[-1])
                self.assertEqual([c['sha'] for c in data['commits']],shas[1:])
                self.assertEqual(data['files'],[{'filename':'test.txt'}])
                self.assertIsNone(commit_pairs.local_comparison('sample/repo',shas[-1],shas[0]))
