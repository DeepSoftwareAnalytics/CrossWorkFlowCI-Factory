"""Check out the learner's fault snapshot without the reference fix in its local history."""
import argparse
import json
from pathlib import Path
import subprocess

from replay import ROOT


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("task")
    parser.add_argument("directory", type=Path)
    args = parser.parse_args()
    problem_file = ROOT / "tasks" / args.task / "problem.json"
    if not problem_file.is_file() or "/" in args.task:
        parser.error("choose a verified task from catalog.tsv")
    if args.directory.exists():
        parser.error("choose a new output directory")
    problem = json.loads(problem_file.read_text())
    directory = args.directory.resolve()
    directory.mkdir(parents=True)
    def git(*argv):
        return subprocess.check_output(["git", "-C", str(directory), *argv], text=True).strip()
    source = ROOT / "sources" / problem["repo"].replace("/", "__")
    git("init", "-q")
    git("fetch", "--quiet", "--no-tags", "--depth=1", source.as_uri(), problem["fault_commit"])
    git("checkout", "-q", "--detach", "FETCH_HEAD")
    if git("rev-parse", "HEAD^{tree}") != problem["fault_tree"]:
        raise RuntimeError("fault tree checksum mismatch")
    print(directory, git("rev-parse", "HEAD"))


if __name__ == "__main__":
    main()
