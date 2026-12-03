"""Resume collection after a confirmed quota reset, respecting other pause reasons."""
import argparse
import fcntl
import json
import os
import subprocess
import sys
import time

from scan_workflow_runs import ACCOUNT, RESERVE, ROOT, STORE, run
from replay import save


def release_pause(reset):
    pause = STORE / "pause.json"
    snapshot = pause.read_bytes()
    record = json.loads(snapshot)
    if (record.get("account") != ACCOUNT or not isinstance(record.get("remaining"), int)
            or record["remaining"] > record.get("reserve", RESERVE) or "预留线" not in record.get("reason", "")):
        raise SystemExit("Pause requires separate review")
    if record["remaining"] > RESERVE:
        live = json.loads(subprocess.check_output(["gh","api","rate_limit"],timeout=40))["resources"]["core"]
        reset = 0 if live["remaining"] > RESERVE else live["reset"]
    for attempt in range(3):
        time.sleep(max(0, reset + 5 - time.time()))
        if not pause.exists() or pause.read_bytes() != snapshot:
            return
        backoff = ROOT / "api-backoff.json"
        if backoff.exists():
            until = json.loads(backoff.read_bytes()).get("until", 0)
            if until > time.time():
                reset = max(reset, until)
                continue
        raw = subprocess.check_output(["gh", "api", "--include", "user"], timeout=40)
        head, _, body = raw.replace(b"\r\n", b"\n").partition(b"\n\n")
        headers = dict(line.lower().split(b": ", 1) for line in head.splitlines() if b": " in line)
        if json.loads(body)["login"] != ACCOUNT or headers.get(b"x-ratelimit-resource") != b"core":
            return
        remaining = int(headers[b"x-ratelimit-remaining"])
        reset = int(headers[b"x-ratelimit-reset"])
        if remaining <= RESERVE:
            if reset <= time.time():
                return
            continue
        with (STORE / "budget.lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            if not pause.exists() or pause.read_bytes() != snapshot:
                return
            save(STORE / "budget.json", dict(remaining=remaining, reset=reset, sampled=time.time()))
            pause.rename(STORE / f"quota-pause-{time.time_ns()}.record")
        print(f"Resuming {ACCOUNT}, {remaining} core requests at last check", flush=True)
        return True


def supervise(reset=None):
    if not ACCOUNT:
        raise SystemExit("Set HARDCI_OWNER to the authenticated GitHub account.")
    STORE.mkdir(parents=True, exist_ok=True)
    with (STORE / "scanner.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        from harbor_intake import campaign_target_reached
        while True:
            if campaign_target_reached():
                return
            pause = STORE / "pause.json"
            if pause.exists():
                if reset is None:
                    budget = json.loads((STORE / "budget.json").read_bytes())
                    reset = budget["reset"]
                if not release_pause(reset):
                    return
            reset = None
            run()
            if not pause.exists():
                return


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("reset", type=int, nargs="?")
    parser.add_argument("--follow", action="store_true")
    args = parser.parse_args()
    if args.follow:
        supervise(args.reset)
    elif args.reset is None:
        parser.error("specify --follow or a reset timestamp")
    elif release_pause(args.reset):
        os.execl(sys.executable, sys.executable, "-u", str(__file__).replace("resume_quota_scan.py", "scan_workflow_runs.py"))
