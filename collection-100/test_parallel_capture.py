from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Barrier, Event
import unittest
from unittest.mock import patch

import current_capture_queue as capture
from collect import load, save


class CaptureWorkers(unittest.TestCase):
    def test_failures_release_slots_and_receipts_survive_shutdown(self):
        with TemporaryDirectory() as tmp:
            root=Path(tmp)
            state=root/'captures'
            save(root/'accepted.json',[])
            save(root/'github-budget.json',{'resume_at':0})
            tasks=tuple("abcdefgh")
            synchronize=Barrier(len(tasks),timeout=5)
            def choose(active):
                options=[{'id':key} for key in tasks if key not in active and
                         not (state/key/'status.json').exists()]
                return options,{},[]
            def run(row, key):
                synchronize.wait()
                if row['id']=='a':
                    raise ValueError('missing original run')
                if row['id']=='c':
                    save(root/'accepted.json',list(range(100)))
            with patch.multiple(capture,STATE=state,OUT=root,choose=choose,capture_one=run,use_cli_account=lambda _:None):
                capture.main()
            self.assertEqual([load(state/key/'status.json')['status'] for key in tasks],
                             ['held']+['archived']*7)

    def test_slow_pair_does_not_block_replacement(self):
        with TemporaryDirectory() as tmp:
            root=Path(tmp)
            state=root/'captures'
            save(root/'accepted.json',[])
            save(root/'github-budget.json',{'resume_at':0})
            replacement_started=Event()
            def choose(active):
                return ([{'id':t} for t in ('slow','fast','next') if t not in active and
                         not (state/t/'status.json').exists()],{},[])
            def run(row,key):
                if row['id']=='slow' and not replacement_started.wait(5):
                    raise RuntimeError('queue stalled behind a slow pair')
                if row['id']=='next':
                    save(root/'accepted.json',list(range(100)))
                    replacement_started.set()
            with patch.multiple(capture,STATE=state,OUT=root,choose=choose,capture_one=run,
                                PARALLEL_CAPTURES=2,use_cli_account=lambda _:None):
                capture.main()
            self.assertEqual(load(state/'slow/status.json')['status'],'archived')
            self.assertEqual(load(state/'next/status.json')['status'],'archived')
