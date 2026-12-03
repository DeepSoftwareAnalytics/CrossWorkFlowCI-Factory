import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import harbor_image_queue as worker
from workflow_plan import required_workflows
from test_harbor_auto_review import WORKFLOW


class ImageQueueTest(unittest.TestCase):
    def test_build_and_reuse_identical_receipt(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp); wf=".github/workflows/test.yml"
            row=dict(repository="example/previously-unseen",wrong="f",right="s",workflows={wf:str(root/"source.json")})
            worker.save(root/"source.json", {"workflows":[]})
            worker.save(root/"source-status.json",dict(pair=worker.pair_key(row),state="sources_ready",
                        workflows=[wf],trees=dict(wrong="x",right="y")))
            for side in ("wrong","right"):
                p=root/side/wf;p.parent.mkdir(parents=True);p.write_text(WORKFLOW)
            builds=[]
            def execute(args,**kwargs):
                if args[:2]==["docker","build"]:
                    builds.append(args)
                    Path(args[args.index("--iidfile")+1]).write_text("sha256:fixture")
            with patch.object(worker.harbor_dependencies,"inventory",return_value={"files":{}, "native":[]}),patch.object(worker.harbor_admission,"job_expectations",return_value={}),patch.object(worker,"directory",return_value=root),patch.object(worker,"base",return_value="python@sha256:pinned"),patch.object(worker.subprocess,"check_output",return_value=b"file.py\0"),patch.object(worker.subprocess,"run",side_effect=execute):
                worker.build(row);worker.build(row)
            self.assertEqual(len(builds),1)
            self.assertEqual(json.loads((root/"workflow-build/status.json").read_text())["state"],"image_ready")
            self.assertEqual(len(json.loads((root/"workflow-build/workflow-plan.json").read_text())),2)

    def test_keeps_other_applicable_workflows(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            for side in ("wrong","right"):
                d=root/side/".github/workflows";d.mkdir(parents=True)
                (d/"regression.yml").write_text("on: [push]\n")
                (d/"docs.yml").write_text("on: {push: {paths: ['docs/**']}}\n")
            paths,excluded=required_workflows(root,{"workflows":["fault.yml"]},["core/units.py"])
            self.assertIn(".github/workflows/regression.yml",paths)
            self.assertNotIn(".github/workflows/docs.yml",paths)
            self.assertTrue(excluded)

    def test_scope_review_protects_faults_changed_files_and_new_workflow_versions(self):
        import hashlib
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            path = ".github/workflows/gate.yml"
            original = b"on: push\njobs: {}\n"
            for side in ("wrong", "right"):
                file = root/side/path
                file.parent.mkdir(parents=True)
                file.write_bytes(original)
            digest = hashlib.sha256(original).hexdigest()
            review = {path: dict(category="repository_metadata", reason="Checks PR milestone",
                                  wrong_sha256=digest, right_sha256=digest)}
            def required(observed=(), changed=()):
                return required_workflows(root, {"workflows":observed}, changed, review)[0]
            self.assertNotIn(path, required())
            self.assertIn(path, required([path]))
            self.assertIn(path, required(changed=[path]))
            (root/"right"/path).write_bytes(original + b"# new version\n")
            self.assertIn(path, required())
