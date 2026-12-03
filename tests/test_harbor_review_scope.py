from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import harbor_review_queue as queue


class SourceScopeTest(unittest.TestCase):
    def test_existing_source_scoped_once_and_revisited_when_evidence_changes(self):
        with TemporaryDirectory() as tmp, ThreadPoolExecutor(max_workers=1) as pool:
            root = Path(tmp)
            candidate = root/"candidate.json"
            candidate.write_text("{}")
            (root/"source-status.json").write_text("{}")
            row = dict(repository="one/project",wrong="a"*40,right="b"*40,workflows={"ci.yml":str(candidate)})
            dispatcher = queue.ScopeQueue(pool)
            def freeze(*args):
                (root/"workflow-scope.json").write_text('{"fingerprint":"test"}')
                return True
            with patch.object(queue,"directory",return_value=root), patch.object(dispatcher,"freeze",side_effect=freeze) as run:
                dispatcher.observe(row)
                dispatcher.running[queue.pair_key(row)][0].result()
                dispatcher.observe(row)
                dispatcher.observe(row)
                self.assertEqual(run.call_count,1)
                candidate.write_text('{"updated": true}')
                dispatcher.observe(row)
                dispatcher.running[queue.pair_key(row)][0].result()
                self.assertEqual(run.call_count,2)

    def test_one_shot_new_checkout_produces_scope(self):
        with TemporaryDirectory() as tmp:
            root=Path(tmp)
            candidate=root/"source.json"
            candidate.write_text("{}")
            row = dict(repository="one/project",wrong="a"*40,right="b"*40,workflows={"ci.yml":str(candidate)})
            (root/"queue.json").write_text(json.dumps(dict(build_ready=[row],updated=1,pending_causal_review=[])))
            def stage(_):
                (root/"source-status.json").write_text(json.dumps(dict(state="sources_ready",pair=queue.pair_key(row),
                                                                       workflows=["ci.yml"])))
            with patch.object(queue,"STORE",root),patch.object(queue,"directory",return_value=root),patch.object(queue,"stage",stage),patch("workflow_scope.load_or_build",return_value={"context":{"wrong":[{}],"right":[{}]}}) as scope:
                queue.run(False)
            scope.assert_called_once()
