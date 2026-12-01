"""Notify a tmux session when the number of distinct accepted repairs changes."""
from collections import Counter
from datetime import datetime
import fcntl
import json
from pathlib import Path
import subprocess
import sys
import time

from replay import ROOT, save

STATE = ROOT / "harvest" / "accepted-notifications"


def change(before, after):
    if len(before) == len(after):
        return None
    details = []
    for label, accounts, keys in (("新增", after, after.keys() - before.keys()),
                                  ("移出", before, before.keys() - after.keys())):
        counts = Counter(accounts[k] for k in keys)
        if counts:
            details.append(label + " " + "、".join(
                name if n == 1 else f"{name}（{n} 题）" for name, n in sorted(counts.items())))
    return f"HardCI 正式验收 {len(before)} → {len(after)}/300 题，" + "；".join(details)


def deliver(session, message):
    if not session:
        return False
    clients = subprocess.run(["tmux", "list-clients", "-t", session, "-F", "#{client_name}"],
                             capture_output=True, text=True)
    if clients.returncode or not clients.stdout.strip():
        return False
    result = subprocess.run(["tmux", "display-message", "-t", session + ":", "-d", "15000",
                             message], capture_output=True)
    return result.returncode == 0


def watch(session):
    path = STATE / "state.json"
    last_stamp = None
    state = json.loads(path.read_bytes()) if path.exists() else {"observed": None, "pending": []}
    source = ROOT / "accepted.json"
    while True:
        try:
            stamp = source.stat().st_mtime_ns
            if stamp != last_stamp:
                rows = json.loads(source.read_bytes())
                current = {t["right"]: t["repository"] for t in rows}
                before = state["observed"]
                message = change(before, current) if before is not None else None
                if message:
                    event = datetime.now().astimezone().isoformat(timespec="seconds") + " " + message
                    state["pending"].append(event)
                    print(event, flush=True)
                state["observed"] = current
                save(path, state)
                last_stamp = stamp
            if state["pending"] and deliver(session, state["pending"][0]):
                state["pending"].pop(0)
                save(path, state)
        except (OSError, ValueError, KeyError) as exc:
            print(datetime.now().isoformat(timespec="seconds"), type(exc).__name__, str(exc)[:150], flush=True)
        time.sleep(300)


if __name__ == "__main__":
    STATE.mkdir(parents=True, exist_ok=True)
    with (STATE / "watch.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        watch(sys.argv[1])
