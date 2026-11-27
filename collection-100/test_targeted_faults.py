import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

from targeted_faults import branches, focused
from developer_batch import BENCH
import sys
sys.path.insert(0,str(BENCH))
from patch_applicability import syntax


class TargetedDiscoveryTests(unittest.TestCase):
    def test_focus_retains_fork_and_rechecks_nearest_repair(self):
        start=datetime.now(timezone.utc)-timedelta(days=4)
        def runs(sha,days,verdicts,fork):
            return [dict(id=fork*100+days*3+i,created_at=(start+timedelta(days=days)).isoformat(),path=f'.github/workflows/{wf}.yml',
                         conclusion=s,head_sha=sha,head_branch='feature',head_repository={'id':fork},
                         html_url='url',event='pull_request') for i,(wf,s) in enumerate(zip('ab',verdicts))]
        bad=runs('bad',0,['failure','failure'],1)
        branch,=branches('sample/repo',bad)
        misleading=runs('other',1,['success','success'],2)
        partial=runs('partial',2,['success','failure'],1)
        good=runs('good',3,['success','success'],1)
        with patch('targeted_faults.commit_pairs.request',return_value={'workflow_runs':misleading+partial+good}):
            candidates,error=focused(branch)
        self.assertEqual(error,'')
        self.assertEqual([(r['parent'],r['child'],r['source']) for r in candidates],[('bad','good','focused_branch')])
        self.assertEqual(branches('sample/repo',bad[:1]+misleading[:1]),[])

    def test_jsonc_preserves_literals_and_token_boundaries(self):
        self.assertEqual(syntax('settings.jsonc',b'{"url":"https://host/*x*/",// line\n"n":/*c*/2}'),'jsonc')
        for data in (b'{"n":1/**/2}',b'{/*unclosed}',b'{"n":Infinity}'):
            with self.assertRaises(ValueError):
                syntax('settings.jsonc',data)
