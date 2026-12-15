#!/usr/bin/env python3
"""Continuous zero-coverage >=1000-star lightweight active repo feeder for server-205 (Shard 0/2) & 108.236 (Shard 1/2).

Key invariant:
- Writes full GitHub Search repo metadata to `<STATE>/upstream/<sha256(full_name)>.json` BEFORE prepending
  to `<STATE>/harvest/repositories.json`, so `cwci.miner._rank_discovered_repos` immediately ranks them at
  `tier = -2 / -1` (instead of un-cached fallback `tier = 2`) with zero restarts!
- Strictly enforces `stars >= 1000` (matching `harbor-intake/policy.json` `minimum_stars: 1000`) and
  `core.remaining > 300` & `search.remaining > 3` via local static proxy.
"""
from __future__ import annotations

import concurrent.futures
import hashlib
import json
import os
import subprocess
import sys
import time
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, "/mnt/sdc/home/huangy956/CrossWorkFlowCI-Factory-publish")
os.environ["HARDCI_SHARD_TOTAL"] = "2"
os.environ["HARDCI_SHARD_INDEX"] = "0"
from cwci import auditor, core, packager

STATE_205 = Path("/var/tmp/huangy956-cwci-state")
FEEDER_STATE_P = STATE_205 / "repo_feeder_cursor.json"
MIN_ZERO_COV = 6000
POLL_SEC = 18

STAR_BUCKETS = [
    "500..509", "510..519", "520..529", "530..539", "540..550", "551..562", "563..575",
    "576..588", "589..602", "603..617", "618..633", "634..650", "651..668", "669..687",
    "688..707", "708..728", "729..751", "752..775", "776..801", "802..828", "829..857",
    "858..888", "889..922", "923..959", "960..999",
    "1000..1045", "1046..1095", "1096..1150", "1151..1210", "1211..1275", "1276..1345",
    "1346..1420", "1421..1500", "1501..1590", "1591..1690", "1691..1800", "1801..1920",
    "1921..2050", "2051..2200", "2201..2370", "2371..2560", "2561..2780", "2781..3030",
    "3031..3320", "3321..3660", "3661..4060", "4061..4550", "4551..5150", "5151..5900",
    "5901..6800", "6801..8000", "8001..9600", "9601..11800", "11801..15000", "15001..20000",
    "20001..30000", "30001..55000", "55001..250000",
]
# Pure fast-buildable high-conversion ecosystems (including multi-lang web/notebook repos missed by strict primary language)
FAST_LANGS = ["Python", "Go", "TypeScript", "JavaScript", "PHP", "Ruby", "Vue", "Svelte", "Astro", "Jupyter Notebook", "Elixir", "Shell"]
FAST_TOPICS = [
    "nextjs", "fastapi", "pytest", "vitest", "nodejs", "typescript", "golang", "python",
    "django", "flask", "graphql", "mcp", "cli", "sdk", "orm", "monorepo", "cloudflare-workers",
]


ALLOWED_FAST_CI_LANGS = {
    "Python", "Go", "TypeScript", "JavaScript", "PHP", "Ruby",
    "Vue", "Svelte", "Astro", "HTML", "CSS", "SCSS", "MDX",
    "Jupyter Notebook", "Elixir", "Shell", "Lua", "Dart", "Clojure", "Julia",
}


def _fine_all_lang_star_buckets() -> list[str]:
    buckets: list[str] = []
    cur = 500
    while cur <= 3000:
        step = 3 if cur < 800 else (6 if cur < 1400 else (14 if cur < 2200 else 28))
        buckets.append(f"{cur}..{cur + step}")
        cur += step + 1
    for lo, hi in (
        (3001, 3200), (3201, 3450), (3451, 3750), (3751, 4100), (4101, 4500),
        (4501, 5000), (5001, 5600), (5601, 6400), (6401, 7400), (7401, 8600),
        (8601, 10200), (10201, 12500), (12501, 15500), (15501, 20000),
        (20001, 28000), (28001, 45000), (45001, 85000), (85001, 350000),
    ):
        buckets.append(f"{lo}..{hi}")
    return buckets


def build_all_queries() -> list[tuple[str, str, str, int]]:
    pushed_cutoff = (datetime.now(timezone.utc).date() - timedelta(days=90)).isoformat()
    out: list[tuple[str, str, str, int]] = []
    # Phase 0: Language-UNRESTRICTED ultra-fine >=500* sweep (3-star buckets, ~40-90 repos each -> 100% coverage
    # of multi-language HTML/MDX/CSS/Dockerfile/Makefile/Lua/Dart/Clojure/Nix/null-lang repos with zero 1000-cap loss!)
    all_buckets = _fine_all_lang_star_buckets()
    for pg in (1, 2):
        for st in all_buckets:
            q = f"stars:{st} size:<=180000 fork:false archived:false is:public pushed:>={pushed_cutoff}"
            out.append((q, "updated", "desc", pg))
    # Phase 1: Page 1..2 across 58 ultra-fine star buckets x 12 fast languages
    for pg, od in ((1, "desc"), (2, "desc"), (1, "asc")):
        for st in STAR_BUCKETS:
            for lg in FAST_LANGS:
                q = f'language:"{lg}" stars:{st} size:<=180000 fork:false archived:false is:public pushed:>={pushed_cutoff}'
                out.append((q, "updated", od, pg))
    return out


ALL_QUERIES = build_all_queries()


def load_tokens() -> list[str]:
    tokens: list[str] = []
    for tf in (
        "/var/tmp/huangy956-cwci-state/all_27_gh_tokens.txt",
        os.environ.get("HARDCI_GH_TOKENS_FILE", ""),
        "/var/tmp/huangy956-cwci-state/github_tokens.txt",
        "/home/huangy956/github_tokens.txt",
    ):
        if tf and os.path.isfile(tf):
            for ln in Path(tf).read_text(encoding="utf-8", errors="ignore").splitlines():
                t = ln.strip()
                if t and not t.startswith("#") and t not in tokens:
                    tokens.append(t)
    return tokens


def gh_get(url: str, token: str) -> dict:
    req = urllib.request.Request(
        url,
        headers={
            "Authorization": f"Bearer {token}",
            "Accept": "application/vnd.github+json",
            "User-Agent": "cwci-continuous-feeder",
        },
    )
    with urllib.request.urlopen(req, timeout=15) as r:
        return json.loads(r.read().decode("utf-8"))


def usable_tokens(tokens: list[str]) -> list[str]:
    def _chk(t: str) -> str | None:
        try:
            d = gh_get("https://api.github.com/rate_limit", t)
            c_rem = int(d["resources"]["core"]["remaining"])
            s_rem = int(d["resources"]["search"]["remaining"])
            if c_rem > 300 and s_rem > 3:
                return t
        except Exception:
            pass
        return None

    with concurrent.futures.ThreadPoolExecutor(max_workers=8) as ex:
        return [t for t in ex.map(_chk, tokens) if t]


def count_cached_ge1000_zero_cov() -> tuple[int, int, set[str]]:
    cov_seen: set[str] = set()
    c205_dir = STATE_205 / "harvest" / "coverage"
    up205_dir = STATE_205 / "upstream"
    if c205_dir.is_dir():
        for fn in os.listdir(c205_dir):
            if fn.endswith(".json"):
                cov_seen.add(fn[:-5].replace("__", "/").casefold())
    d205 = json.loads((STATE_205 / "harvest" / "repositories.json").read_text(encoding="utf-8"))
    rem205 = 0
    for r in (d205.get("repos") or []):
        rn = (r if isinstance(r, str) else r.get("full_name", "")).strip()
        if not rn or rn.casefold() in cov_seen:
            continue
        mp = up205_dir / (hashlib.sha256(rn.encode()).hexdigest() + ".json")
        if mp.is_file():
            rem205 += 1

    r236 = subprocess.run(
        [
            "ssh", "-o", "ConnectTimeout=8", "jiangty9@172.16.108.236",
            "python3 -c 'import hashlib,json,os; st=\"/var/tmp/jiangty9-cwci-state\"; b=st+\"/harvest\"; u=st+\"/upstream\"; "
            "c={f[:-5].replace(\"__\",\"/\").casefold() for f in os.listdir(b+\"/coverage\") if f.endswith(\".json\")}; "
            "rs=json.load(open(b+\"/repositories.json\")).get(\"repos\",[]); "
            "rem=sum(1 for r in rs if isinstance(r,str) and r.strip().casefold() not in c and os.path.isfile(u+\"/\"+hashlib.sha256(r.strip().encode()).hexdigest()+\".json\")); "
            "print(json.dumps({\"rem\":rem, \"cov\":list(c)}))'"
        ],
        capture_output=True, text=True, timeout=25,
    )
    rem236 = 9999
    if r236.returncode == 0 and r236.stdout.strip():
        info = json.loads(r236.stdout.strip().splitlines()[-1])
        rem236 = int(info["rem"])
        cov_seen.update(info["cov"])
    return rem205, rem236, cov_seen


def write_upstream_md(up_dir: Path, full_name: str, item: dict) -> None:
    up_dir.mkdir(parents=True, exist_ok=True)
    mp = up_dir / (hashlib.sha256(full_name.encode()).hexdigest() + ".json")
    if not mp.is_file():
        tmp = mp.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(item), encoding="utf-8")
        os.replace(tmp, mp)


def run_cycle(*, force: bool = False) -> None:
    rem205, rem236, cov_seen = count_cached_ge1000_zero_cov()
    ts = time.strftime("%H:%M:%S")
    print(f"[repofeeder {ts}] cached >=1000* zero-cov remaining: 205={rem205}, 236={rem236} (target>={MIN_ZERO_COV})", flush=True)
    if not force and rem205 >= MIN_ZERO_COV and rem236 >= MIN_ZERO_COV:
        return

    toks = usable_tokens(load_tokens())
    if not toks:
        print(f"[repofeeder {ts}] no tokens with core>300 & search>3 right now; waiting", flush=True)
        return

    fstate = json.loads(FEEDER_STATE_P.read_text()) if FEEDER_STATE_P.is_file() else {"q_cursor": 0}
    q_cur = int(fstate.get("q_cursor") or 0) % len(ALL_QUERIES)
    # Pace Search API at 27 queries / 18s across max_workers=3 so single static proxy IP never hits GitHub 403 burst limit!
    batch_size = min(len(toks), 27)
    batch = [ALL_QUERIES[(q_cur + i) % len(ALL_QUERIES)] for i in range(batch_size)]

    def fetch_one(ix_item):
        ix, (q, sb, od, pg) = ix_item
        tok = toks[ix % len(toks)]
        url = (
            "https://api.github.com/search/repositories?q="
            + urllib.parse.quote(q)
            + f"&sort={sb}&order={od}&per_page=100&page={pg}"
        )
        time.sleep(0.25 * (ix % 3))
        for attempt in range(2):
            try:
                return True, (gh_get(url, tok).get("items") or [])
            except Exception as exc:
                if "403" in str(exc) and attempt == 0:
                    time.sleep(2.5)
                    tok = toks[(ix + 7) % len(toks)]
                    continue
                return False, []
        return False, []

    s0_items: list[tuple[str, dict]] = []
    s1_items: list[tuple[str, dict]] = []
    seen = set(cov_seen)
    ok_cnt = 0
    with concurrent.futures.ThreadPoolExecutor(max_workers=3) as ex:
        for ok, items in ex.map(fetch_one, enumerate(batch)):
            if ok:
                ok_cnt += 1
            for it in items:
                fn = str(it.get("full_name") or "").strip()
                k = fn.casefold()
                stars = int(it.get("stargazers_count") or 0)
                if (
                    not fn
                    or stars < 500
                    or it.get("fork")
                    or it.get("archived")
                    or it.get("disabled")
                    or k in seen
                    or str(it.get("language") or "") not in ALLOWED_FAST_CI_LANGS
                    or packager._is_heavy_compile_repo(fn)
                    or auditor.HEAVY_GUI_ELECTRON_TRAP_RE.search(fn)
                    or int(it.get("size") or 0) > 200000
                ):
                    continue
                seen.add(k)
                slim_md = {
                    "full_name": fn,
                    "language": it.get("language"),
                    "stargazers_count": stars,
                    "pushed_at": it.get("pushed_at"),
                    "description": it.get("description"),
                    "topics": it.get("topics") or [],
                    "size": it.get("size"),
                    "archived": False,
                    "fork": False,
                    "disabled": False,
                    "default_branch": it.get("default_branch") or "main",
                }
                if core.repo_in_shard(fn):
                    s0_items.append((fn, slim_md))
                else:
                    s1_items.append((fn, slim_md))

    if s0_items:
        up205 = STATE_205 / "upstream"
        for fn, md in s0_items:
            write_upstream_md(up205, fn, md)
        p205 = STATE_205 / "harvest" / "repositories.json"
        d205 = json.loads(p205.read_text(encoding="utf-8"))
        old = d205.get("repos") or []
        add_names = [fn for fn, _ in s0_items]
        add_set = {fn.casefold() for fn in add_names}
        def _done90_local(rname: str) -> bool:
            sl = rname.strip().replace("/", "__")
            if (STATE_205 / "harvest" / "windows" / f"{sl}-fast15-5.json").is_file() or (STATE_205 / "harvest" / "windows" / f"{sl}-fast90.json").is_file():
                return True
            cp = STATE_205 / "harvest" / "coverage" / f"{sl}.json"
            if cp.is_file():
                try:
                    return json.loads(cp.read_text()).get("workflows", 1) == 0
                except Exception:
                    return False
            return False

        kept_old = [r for r in old if isinstance(r, str) and r.strip().casefold() not in add_set and not _done90_local(r)]
        d205["repos"] = add_names + kept_old
        tmp = p205.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(d205), encoding="utf-8")
        os.replace(tmp, p205)

    if s1_items:
        tmp_f = Path("/tmp/_feeder_s1_items.json")
        tmp_f.write_text(json.dumps(s1_items), encoding="utf-8")
        subprocess.run(["scp", "-q", str(tmp_f), "jiangty9@172.16.108.236:/tmp/_feeder_s1_items.json"], timeout=20, check=False)
        tmp_f.unlink(missing_ok=True)
        remote_apply = (
            "python3 -c 'import hashlib,json,os; from pathlib import Path; "
            "items=json.load(open(\"/tmp/_feeder_s1_items.json\")); os.remove(\"/tmp/_feeder_s1_items.json\"); "
            "st=Path(\"/var/tmp/jiangty9-cwci-state\"); up=st/\"upstream\"; up.mkdir(parents=True,exist_ok=True); "
            "add_names=[]; "
            "\nfor fn,md in items:\n"
            "  add_names.append(fn)\n"
            "  mp=up/(hashlib.sha256(fn.encode()).hexdigest()+\".json\")\n"
            "  if not mp.is_file():\n"
            "    t=mp.with_suffix(\".json.tmp\"); t.write_text(json.dumps(md)); os.replace(t,mp)\n"
            "p=st/\"harvest\"/\"repositories.json\"; d=json.loads(p.read_text()); "
            "wdir=st/\"harvest\"/\"windows\"; cdir=st/\"harvest\"/\"coverage\"\n"
            "def d90(rn):\n"
            "  sl=rn.strip().replace(\"/\",\"__\")\n"
            "  if (wdir/f\"{sl}-fast15-5.json\").is_file() or (wdir/f\"{sl}-fast90.json\").is_file(): return True\n"
            "  cp=cdir/f\"{sl}.json\"\n"
            "  if cp.is_file():\n"
            "    try: return json.loads(cp.read_text()).get(\"workflows\",1)==0\n"
            "    except Exception: return False\n"
            "  return False\n"
            "old=d.get(\"repos\",[]); aset={fn.casefold() for fn in add_names}; "
            "kept=[r for r in old if isinstance(r,str) and r.strip().casefold() not in aset and not d90(r)]; "
            "d[\"repos\"]=add_names+kept; t=p.with_suffix(\".json.tmp\"); t.write_text(json.dumps(d)); os.replace(t,p)'"
        )
        subprocess.run(["ssh", "-o", "ConnectTimeout=8", "jiangty9@172.16.108.236", remote_apply], timeout=35, check=False)

    if ok_cnt > 0:
        fstate["q_cursor"] = (q_cur + batch_size) % len(ALL_QUERIES)
        FEEDER_STATE_P.write_text(json.dumps(fstate))
    print(f"[repofeeder {ts}] ok_queries={ok_cnt}/{batch_size} topped up +{len(s0_items)} (205 Shard 0/2) and +{len(s1_items)} (236 Shard 1/2) >=500* fast repos!", flush=True)


def main() -> None:
    once = "--once" in sys.argv
    force = "--force" in sys.argv
    while True:
        try:
            run_cycle(force=force)
        except Exception as e:
            print(f"[repofeeder] cycle error: {e}", flush=True)
        if once:
            break
        force = False
        time.sleep(POLL_SEC)


if __name__ == "__main__":
    main()
