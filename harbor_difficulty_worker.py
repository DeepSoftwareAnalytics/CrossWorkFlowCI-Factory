"""Identify evidence and candidate dependency chains for the semantic reviewer."""
import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
import fcntl
import gzip
import hashlib
import json
import logging
from pathlib import Path
import re
import time

import dependency_review
from difficulty import assess
from harbor_intake import pair_key
from harbor_review_queue import STORE, directory, read
from patch_size import effective_lines, patch_summary, SKIP
from replay import save


def decide(row, packet, minimum):
    if packet["pair"] != pair_key(row):
        raise ValueError("packet identity mismatch")
    candidates = {str(Path(v)) for v in row["workflows"].values()}
    if not candidates.issubset(packet["inputs"]):
        return "waiting_for_evidence", None
    for source in sorted(candidates):
        t = read(Path(source))
        if pair_key(t) != packet["pair"]:
            raise ValueError("candidate identity mismatch")
        patch = Path(t["patch"])
        diff = patch.read_text(errors="replace")
        if effective_lines(patch_summary(diff)) < minimum:
            continue  # A short excerpt is insufficient to decide the full patch size.
        if SKIP.search(diff) or assess(t).get("level") == "suppression_review_required":
            continue
        for check in packet["checks"]:
            wf = next((w for w in t["workflows"] if w["workflow"] == check["workflow"]
                       and w["wrong_run"] == check["wrong_run"] and w["right_run"] == check["right_run"]), None)
            if not wf:
                continue
            target = t["target_job"]
            if not any(j["id"] == target["right_job"] and j["conclusion"] == "success" for j in wf.get("repair_jobs", [])):
                continue
            job = next((j for j in wf.get("fault_jobs", []) if j["id"] == target["wrong_job"] and j["conclusion"] == "failure"), None)
            if not job:
                continue
            key = job["name"]+"/"+str(job["id"])
            matches = set(check["matched_fragments"].get(key, []))
            if not t["signatures"] or not all(matches.intersection(group) for group in t["signatures"]):
                continue
            diagnostic = " ".join(sorted(matches))
            # Compiler notes and short tracebacks often name the actual missing contract
            # immediately after the archived headline. Keep the context local to that error.
            snippets=[]
            detailed=[m for m in matches if len(m)>15]
            after=0
            with gzip.open(job["log"],"rt",errors="replace") as stream:
                for line in stream:
                    if any(m in line for m in detailed):
                        after=3
                    if after:
                        snippets.append(line[:700])
                        after-=1
                    if len(snippets)>=18: break
            chain = dependency_review.review(diff, diagnostic+"\n"+"".join(snippets))
            if not chain:
                # Reuse only the existing analysis that establishes a named definition and its importing caller.
                result = assess(dict(t, signatures=[sorted(matches)]))
                facts = result.get("difficulty_evidence", {})
                if result.get("level") == "evidence_rule_reviewed" and facts.get("caller") and facts.get("matching_regression_identifiers"):
                    chain = ([facts["caller"], facts["implementation"], *facts["changed_lines"]],
                             diagnostic + " | " + ", ".join(facts["matching_regression_identifiers"]))
            if chain:
                return "hard", dict(decision="hard", reason="Historical failure matched a changed dependency and its regression check.",
                    dependency_chain=chain[0], regression_constraint=chain[1], diagnostic=diagnostic,
                    evidence=dict(failure=job["log"], repair=str(patch)), reviewer="harbor_difficulty_worker")
    return "multi_hop_not_established", None


def process(row, minimum):
    folder = directory(row, "review-packets")
    packet_file = folder / "evidence.json"
    if not packet_file.exists():
        return "waiting_for_evidence"
    packet = read(packet_file)
    signature = hashlib.sha256(json.dumps([VERSION, minimum, sorted(row["workflows"].items()), packet["inputs"]],
                                         sort_keys=True).encode()).hexdigest()
    receipt = folder / "difficulty.json"
    if receipt.exists():
        previous = read(receipt)
        if previous["signature"] == signature and previous["state"] != "waiting_for_evidence":
            return previous["state"]
    state, verdict = decide(row, packet, minimum)
    if verdict is not None:
        state = "static_chain_found"
    save(receipt, dict(pair=pair_key(row), state=state, signature=signature,
                       suggested_chain=verdict, updated=time.time()))
    return state


VERSION = hashlib.sha256(Path(__file__).read_bytes() + Path(assess.__code__.co_filename).read_bytes() + Path(dependency_review.__file__).read_bytes()).hexdigest()


def run(follow):
    with ThreadPoolExecutor(max_workers=6) as pool:
        while True:
            q = STORE / "queue.json"
            if q.exists():
                rows = read(q)["pending_causal_review"]
                min_lines = read(STORE / "policy.json")["minimum_developer_effective_lines"]
                futures = {pool.submit(process, row, min_lines): pair_key(row) for row in rows}
                states, errors = Counter(), {}
                for future, key in futures.items():
                    try:
                        states[future.result()] += 1
                    except Exception as exc:
                        errors[key] = str(exc)
                        logging.exception("Could not review %s", key)
                save(STORE/"difficulty-worker-status.json", dict(updated=time.time(), workers=6, states=states, errors=errors))
            if not follow:
                return
            time.sleep(10)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--follow", action="store_true")
    args = parser.parse_args()
    with (STORE / "difficulty-worker.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        run(args.follow)
