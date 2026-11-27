"""Score each reference patch through the same public CLI used for agent patches."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import subprocess
import sys
from tempfile import NamedTemporaryFile

from calibrate import inventory
from replay import ROOT


def score(task, output):
    directory = output / task["id"]
    repo = ROOT / "sources" / task["repo"].replace("/", "__")
    patch = subprocess.check_output(["git","-C",str(repo),"diff","--binary","--full-index",task["bad"],task["fix"]])
    with NamedTemporaryFile(suffix=".patch") as source:
        source.write(patch)
        source.flush()
        cmd = [sys.executable,str(ROOT / "replay.py"),task["id"],"--patch",source.name,
               "--logs",str(directory),"--repeats","3"]
        result = subprocess.run(cmd,capture_output=True,text=True)
    directory.mkdir(exist_ok=True)
    (directory / "terminal.txt").write_text(result.stdout + result.stderr)
    (directory / "exit.json").write_text(json.dumps({"code":result.returncode})+"\n")
    print(task["id"], "PASS" if result.returncode == 0 else "UNDETERMINED" if result.returncode==2 else f"FAIL ({result.returncode})",flush=True)
    return result.returncode


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output",type=Path,required=True,help="a fresh output directory")
    parser.add_argument("--parallel-tasks",type=int,default=4)
    parser.add_argument("--include-pending",action="store_true",help="score eligible tasks still calibrating")
    args = parser.parse_args()
    if args.output.exists() or args.parallel_tasks < 1:
        parser.error("use a new output directory and positive concurrency")
    registry=json.loads((ROOT/"candidate-registry.json").read_text())
    states=inventory(registry)
    eligible={"verified","running","pending"} if args.include_pending else {"verified"}
    tasks=[t for t in registry if states[t["id"]]["state"] in eligible]
    args.output.mkdir(parents=True)
    with ThreadPoolExecutor(args.parallel_tasks) as pool:
        codes=list(pool.map(lambda t:score(t,args.output.resolve()),tasks))
    return 1 if any(codes) else 0


if __name__=="__main__":
    sys.exit(main())
