"""Regression coverage for archive/replay handoff and persistent retry decisions."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
import unittest
from unittest.mock import patch

import replay_dispatch as dispatch
from collect import save


class TestDispatch(unittest.TestCase):
    def test_blocked_and_slow_pr_do_not_hold_ready_pr(self):
        with TemporaryDirectory() as workspace, ThreadPoolExecutor(2) as pool:
            root = Path(workspace)
            ids = {'a-slow','b-blocked','c-fast'}
            for name in ids:
                folder = root/'tasks'/name
                save(folder/'task.json', dict(commits=dict(fault='a',repair='b')))
                (folder/'developer-fix.patch').write_bytes(b'test patch')
            def plan(folder, *args):
                return ('needs_runner','no runner') if folder.name=='b-blocked' else ('schema','ready')
            release = Event()
            def run(folder, adapter):
                if folder.name=='a-slow':
                    if not release.wait(timeout=10): raise TimeoutError()
                return dict(status='partial_replay',reason='diagnostic')
            with patch.object(dispatch,'ROOT',root), patch.object(dispatch,'STATE',root/'queue.json'), patch.object(
                    dispatch,'plan',side_effect=plan), patch.object(dispatch,'run',side_effect=run):
                q = dispatch.Queue(pool)
                jobs = {name:f for f,name in q.dispatch(ids,set()).items()}
                try:
                    jobs['c-fast'].result(timeout=2)
                    q.finish('c-fast',jobs['c-fast'])
                    self.assertFalse(jobs['a-slow'].done())
                    self.assertEqual(q.rows['b-blocked']['status'],'needs_runner')
                    self.assertEqual(q.dispatch(ids,set()),{})
                finally:
                    release.set()
                q.finish('a-slow',jobs['a-slow'])
                self.assertEqual(dispatch.Queue(pool).dispatch(ids,set()),{})
                retries=dispatch.Queue(pool,retry=True).dispatch(ids,{'c-fast'})
                self.assertEqual(set(retries.values()),{'a-slow'})
                for future in retries: future.result(timeout=2)

    def test_no_success_queries_when_workflows_have_no_joint_failure(self):
        import workflow_pair_discovery as discover
        with TemporaryDirectory() as temp, patch.object(discover,'ROOT',Path(temp)), patch.object(
                discover,'dated_workflow_runs',return_value=[]) as query:
            self.assertEqual(discover.collect_project(('test/repo','a.yml','b.yml'),enrich=False),[])
            self.assertEqual([call.args[2] for call in query.call_args_list],['failure','failure'])


if __name__=='__main__': unittest.main()
