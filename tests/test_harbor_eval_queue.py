from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
import harbor_eval_queue as queue


class HarborEvaluationTest(unittest.TestCase):
    def test_task_change_invalidates_receipt(self):
        with TemporaryDirectory() as tmp:
            task = Path(tmp)
            script = task / "test.sh"
            script.write_text("original")
            original = queue.package_key(task)
            script.write_text("changed")
            self.assertNotEqual(original, queue.package_key(task))

    def test_finished_trial_is_recorded_without_a_duplicate_run(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            jobs = root / "evidence"
            queue.save(jobs / "oracle/trial/result.json", {
                "finished_at": "2026-12-02", "exception_info": None,
                "verifier_result": {"rewards": {"reward": 1}}})
            with patch.object(queue.subprocess, "run") as launch:
                queue.execute(root, "oracle", jobs, "harbor")
                queue.execute(root, "oracle", jobs, "harbor")
            launch.assert_not_called()
            self.assertEqual(queue.read(jobs / "oracle.json")["state"], "scored")

    def test_wrong_repair_job_cannot_prove_recovery(self):
        from harbor_admission import job_expectations
        candidate = dict(target_job=dict(wrong_job=1,right_job=12),workflows=[dict(
            workflow="ci.yml",fault_jobs=[dict(name="check",id=1,conclusion="failure")],
            repair_jobs=[dict(name="check",id=13,conclusion="success")])])
        with self.assertRaisesRegex(ValueError,"historical repair job"):
            job_expectations([], [candidate])

    def test_restarted_scheduler_counts_only_existing_harbor_controls_from_campaign(self):
        with TemporaryDirectory() as tmp:
            root=Path(tmp)
            proc=root/"proc"
            campaign=root/"campaign"
            jobs=campaign/"evidence"/"some-task"/"evaluations"/"key"
            for i,(binary,where,role) in enumerate([("harbor",jobs,"nop"),("other",jobs,"oracle"),
                                                       ("harbor",root/"different"/"evidence","oracle")], 1):
                pid=proc/str(i)
                pid.mkdir(parents=True)
                (pid/"cmdline").write_bytes("\0".join(["python","/bin/"+binary,"run","-p","task",
                       "--jobs-dir",str(where),"--job-name",role,""]).encode())
            self.assertEqual(queue.running_controls(campaign,proc),{(jobs,"nop")})

    def test_assess_side_gates_repairs_when_nop_fails_diagnostic(self):
        from harbor_admission import assess_side, finalize
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            task = root / "task"
            jobs = root / "jobs"
            verifier_dir = jobs / "nop/trial/verifier"
            task.mkdir()
            verifier_dir.mkdir(parents=True)
            plan = [dict(path="ci.yml", job="test", name="test", matrix={}, steps=[
                dict(kind="checkout", name="checkout"),
                dict(kind="run", name="pytest", command="pytest"),
            ])]
            queue.save(task / "workflow-plan.json", plan)
            cfg = dict(repository="org/repo", fault="a"*40, repair="b"*40, image="sha256:1",
                       coverage=dict(required=["ci.yml"]), developer_patch_sha256="c"*64,
                       failures={"0": dict(step=1, fragments=[["expected specific failure"]])})
            (verifier_dir / "job-0.exit").write_text("1\n")
            (verifier_dir / "job-0.last-step").write_text("1\n")
            (verifier_dir / "job-0-step-1.log").write_text("unrelated error\n")
            queue.save(jobs / "nop.json", dict(state="scored", reward=0, result=str(verifier_dir.parent / "result.json")))
            self.assertEqual(assess_side("nop", 0, plan, jobs, cfg), "historical_diagnostic_mismatch")
            finalize(task, jobs, cfg, root / "campaign")
            self.assertEqual(queue.read(jobs / "admission.json")["status"], "historical_diagnostic_mismatch")
            (verifier_dir / "job-0-step-1.log").write_text("expected specific failure\n")
            self.assertEqual(assess_side("nop", 0, plan, jobs, cfg), "ok")
            cfg["failures"]["0"]["fragments"] = [["AssertionError: runtime for chat 3911c547-1374-455a-b116-1daab8d75970 never accepted steering"]]
            (verifier_dir / "job-0-step-1.log").write_text(
                "AssertionError: runtime for chat f9235bbc-59de-49db-ab55-28135ffd24e0 never accepted steering\n")
            self.assertEqual(assess_side("nop", 0, plan, jobs, cfg), "ok")

    def test_cleanup_orphaned_containers_keeps_active_and_reaps_stale(self):
        from subprocess import CompletedProcess
        with TemporaryDirectory() as tmp:
            jobs = Path(tmp) / "jobs"
            (jobs / "nop" / "repo-a__live123").mkdir(parents=True)
            ps_out = "\n".join([
                "cid_live\trepo-a__live123__env-main-1\tUp 10 minutes",
                "cid_old\trepo-b__dead999__env-main-1\tUp 2 hours",
                "cid_fresh\trepo-c__new0001__env-main-1\tUp 10 seconds",
                "cid_exited\trepo-d__exit111__env-sidecar-1\tExited (0) 5 seconds ago",
                "cid_other\tnon-harbor-service\tUp 5 days",
            ])
            calls = []
            def fake_run(cmd, **kwargs):
                calls.append(cmd)
                if cmd[:2] == ["docker", "ps"]:
                    return CompletedProcess(cmd, 0, ps_out, "")
                if cmd[:2] == ["docker", "inspect"]:
                    cid = cmd[-1]
                    if cid == "cid_old":
                        return CompletedProcess(cmd, 0, "2020-01-01T00:00:00Z\n", "")
                    return CompletedProcess(cmd, 0, "2099-01-01T00:00:00Z\n", "")
                return CompletedProcess(cmd, 0, "", "")
            with patch.object(queue.subprocess, "run", side_effect=fake_run):
                reaped = queue.cleanup_orphaned_containers({(jobs, "nop")}, grace_sec=180)
            self.assertEqual(reaped, ["cid_old", "cid_exited"])
            rm_calls = [c for c in calls if c[:2] == ["docker", "rm"]]
            self.assertEqual(rm_calls, [["docker", "rm", "-f", "cid_old", "cid_exited"]])
            self.assertTrue(any(c[:3] == ["docker", "network", "prune"] for c in calls))
