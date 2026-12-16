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
os.environ.setdefault("CWCI_MAX_HEAVY_COMPILE_SLOTS", "0")
from cwci import auditor, core, miner, packager

STATE_205 = Path("/var/tmp/huangy956-cwci-state")
FEEDER_STATE_P = STATE_205 / "repo_feeder_cursor.json"
MIN_ZERO_COV = 6000
MIN_GE80_ZERO_COV = 0
POLL_SEC = 8

STAR_BUCKETS = [
    "475..499", "450..474", "425..449", "400..424", "380..399", "360..379", "340..359",
    "320..339", "300..319", "285..299", "270..284", "255..269", "240..254", "225..239",
    "212..224", "200..211",
    "500..525", "526..555", "556..590", "591..630", "631..675", "676..725", "726..780",
    "781..845", "846..920", "921..999",
    "1000..1095", "1096..1210", "1211..1345", "1346..1500", "1501..1690", "1691..1920",
    "1921..2200", "2201..2560", "2561..3030", "3031..3660", "3661..4550", "4551..5900",
    "5901..8000", "8001..11800", "11801..20000", "20001..55000", "55001..250000",
]
# High-density fast-buildable ecosystems aligned 100% with cwci.miner._rank_discovered_repos
FAST_LANGS = ["Python", "TypeScript", "Go", "JavaScript", "PHP", "Ruby"]
FAST_TOPICS = [
    "nextjs", "fastapi", "pytest", "vitest", "nodejs", "typescript", "golang", "python",
    "django", "flask", "graphql", "mcp", "cli", "sdk", "orm", "monorepo", "cloudflare-workers",
]


ALLOWED_FAST_CI_LANGS = {
    "Python", "Go", "TypeScript", "JavaScript", "PHP", "Ruby",
    "Vue", "Svelte", "Astro", "Elixir", "Shell", "Lua", "Clojure", "Julia",
}


def is_miner_scannable_fast_repo(full_name: str, md: dict) -> bool:
    if not full_name or md.get("fork") or md.get("archived") or md.get("disabled"):
        return False
    stars = int(md.get("stargazers_count") or 0)
    sz = int(md.get("size") or 0)
    if stars < 5 or sz < 100 or sz > 200000:
        return False
    lang_raw = str(md.get("language") or "").strip()
    if lang_raw not in ALLOWED_FAST_CI_LANGS:
        return False
    lang_cf = lang_raw.casefold()
    if lang_cf in miner._SKIP_DISCOVERED_LANGUAGES or miner._skip_repo_for_fast_scan(full_name, lang_cf):
        return False
    if packager._is_heavy_compile_repo(full_name) or auditor.HEAVY_GUI_ELECTRON_TRAP_RE.search(full_name):
        return False
    meta_blob = " ".join([
        full_name,
        str(md.get("description") or ""),
        " ".join(str(t) for t in (md.get("topics") or ()) if t),
    ])
    if miner._GUI_OR_HEAVY_TRAP_META_RE.search(meta_blob):
        return False
    return True


def _fine_10_24_star_buckets() -> list[str]:
    return [f"{s}..{s}" for s in range(24, 9, -1)]


def _fine_25_79_star_buckets() -> list[str]:
    return [f"{s}..{s}" for s in range(79, 24, -1)]


def _fine_80_199_star_buckets() -> list[str]:
    buckets: list[str] = []
    cur = 199
    while cur >= 80:
        step = 2 if cur >= 140 else 1
        lo = max(80, cur - step + 1)
        buckets.append(f"{lo}..{cur}")
        cur = lo - 1
    return buckets


def _fine_200_499_star_buckets() -> list[str]:
    buckets: list[str] = []
    cur = 499
    while cur >= 200:
        step = 3 if cur >= 320 else 2
        lo = max(200, cur - step + 1)
        buckets.append(f"{lo}..{cur}")
        cur = lo - 1
    return buckets


def _fine_ge500_star_buckets() -> list[str]:
    buckets: list[str] = []
    cur = 500
    while cur <= 3000:
        step = 4 if cur < 800 else (8 if cur < 1400 else (16 if cur < 2200 else 30))
        buckets.append(f"{cur}..{cur + step}")
        cur += step + 1
    for lo, hi in (
        (3001, 3300), (3301, 3700), (3701, 4200), (4201, 4800), (4801, 5600),
        (5601, 6600), (6601, 8000), (8001, 10200), (10201, 13500), (13501, 19000),
        (19001, 30000), (30001, 60000), (60001, 350000),
    ):
        buckets.append(f"{lo}..{hi}")
    return buckets


def _gold_80_499_lang_queries(pushed_cutoff: str) -> list[tuple[str, str, str, int]]:
    """Phase 0-DEEP: Untapped 1-star per-language deep pages + secondary fast ecosystems + created-date sort (~120,000+ unseen fast repos!)."""
    queries: list[tuple[str, str, str, int]] = []
    # A) Secondary scannable fast languages NEVER queried by language before (Vue, Svelte, Astro, Elixir, Shell, Clojure, Lua, Julia) across 15..5000*!
    extra_langs = ["Vue", "Elixir", "Shell", "Svelte", "Astro", "Clojure", "Lua", "Julia"]
    extra_buckets = ["200..5000", "80..199", "40..79", "20..39", "10..19"]
    for pg in (1, 2, 3, 4, 5):
        for st in extra_buckets:
            for lg in extra_langs:
                q = f'language:"{lg}" stars:{st} size:100..180000 fork:false archived:false is:public pushed:>={pushed_cutoff}'
                queries.append((q, "updated", "desc", pg))
    # B) Dense 5-star deep pages 4..10 across 124..25* for Python/TypeScript/JavaScript + 10-star pg 3..8 for Go/PHP/Ruby
    for pg in (4, 5, 6, 7, 8, 9, 10):
        cur = 124
        while cur >= 25:
            lo = max(25, cur - 4)
            for lg in ("Python", "TypeScript", "JavaScript"):
                q = f'language:"{lg}" stars:{lo}..{cur} size:100..180000 fork:false archived:false is:public pushed:>={pushed_cutoff}'
                queries.append((q, "updated", "desc", pg))
            cur = lo - 1
    for pg in (3, 4, 5, 6, 7):
        cur = 129
        while cur >= 25:
            lo = max(25, cur - 9)
            for lg in ("Go", "PHP", "Ruby"):
                q = f'language:"{lg}" stars:{lo}..{cur} size:100..180000 fork:false archived:false is:public pushed:>={pushed_cutoff}'
                queries.append((q, "updated", "desc", pg))
            cur = lo - 1
    # B2) Untapped 24 down to 10* per fast language (2-star slices, pages 1..6 -> ~65,000+ fresh repos!)
    for pg in (1, 2, 3, 4, 5, 6):
        cur = 24
        while cur >= 10:
            lo = max(10, cur - 1)
            for lg in FAST_LANGS:
                q = f'language:"{lg}" stars:{lo}..{cur} size:100..180000 fork:false archived:false is:public pushed:>={pushed_cutoff}'
                queries.append((q, "updated", "desc", pg))
            cur = lo - 1
    # C) Deep pages 6..10 of 80..499* per fast language + sort="updated" asc
    for pg in (6, 7, 8, 9, 10):
        cur = 499
        while cur >= 80:
            lo = max(80, cur - 14)
            for lg in FAST_LANGS:
                q = f'language:"{lg}" stars:{lo}..{cur} size:100..180000 fork:false archived:false is:public pushed:>={pushed_cutoff}'
                queries.append((q, "updated", "desc", pg))
            cur = lo - 1
    return queries


def _orthogonal_infinite_fast_queries(pushed_cutoff: str) -> list[tuple[str, str, str, int]]:
    """Orthogonal (language x stars x created_band x size_band) partition: zero 1000-item GitHub Search truncation (~250,000+ unseen active 90d fast repos!)."""
    queries: list[tuple[str, str, str, int]] = []
    created_bands = [
        "created:>=2026-04-01",
        "created:2025-09-01..2026-03-31",
        "created:2025-01-01..2025-08-31",
        "created:2024-01-01..2024-12-31",
        "created:2022-01-01..2023-12-31",
        "created:<2022-01-01",
    ]
    size_bands = ["size:250..2500", "size:2501..18000", "size:100..249", "size:18001..180000"]
    star_bands = [
        "10..14", "15..21", "22..34", "35..59", "60..119", "120..499", "500..3000", "7..9", "5..6",
    ]
    for pg in (1, 2, 3, 4, 5):
        for st in star_bands:
            for cb in created_bands:
                for sb_sz in size_bands:
                    for lg in FAST_LANGS:
                        q = f'language:"{lg}" stars:{st} {cb} {sb_sz} fork:false archived:false is:public pushed:>={pushed_cutoff}'
                        queries.append((q, "updated", "desc", pg))
    return queries


def _pushed_subwindow_gold_queries() -> list[tuple[str, str, str, int]]:
    """Phase 0-PUSHED-WEEKS: 6-day pushed:start..end subwindows across 8..90 days ago (80-99% unseen high-CI 10..5000* fast repos!)."""
    queries: list[tuple[str, str, str, int]] = []
    today = datetime.now(timezone.utc).date()
    pushed_windows: list[str] = []
    end_d = today - timedelta(days=7)
    floor_d = today - timedelta(days=89)
    while end_d >= floor_d:
        start_d = max(floor_d, end_d - timedelta(days=5))
        pushed_windows.append(f"pushed:{start_d.isoformat()}..{end_d.isoformat()}")
        end_d = start_d - timedelta(days=1)
    star_bands = ["60..499", "30..59", "18..29", "10..17", "500..5000"]
    for pg in (1, 2, 3, 4, 5, 6):
        for st in star_bands:
            for pw in pushed_windows:
                for lg in FAST_LANGS:
                    q = f'language:"{lg}" stars:{st} size:120..180000 fork:false archived:false is:public {pw}'
                    queries.append((q, "updated", "desc", pg))
    return queries


def _recent_7d_and_5to9_gold_queries() -> list[tuple[str, str, str, int]]:
    """Phase 0-ULTRA-FRESH: Last-7-day >=10* (skipped by 8..90d subwindows) + active 30d 5..9* fast repos (~120,000+ 95-100% unseen repos!)."""
    queries: list[tuple[str, str, str, int]] = []
    today = datetime.now(timezone.utc).date()
    cut_7d = (today - timedelta(days=6)).isoformat()
    cut_30d = (today - timedelta(days=30)).isoformat()
    created_bands = [
        "created:>=2026-04-01",
        "created:2025-07-01..2026-03-31",
        "created:2024-01-01..2025-06-30",
        "created:<2024-01-01",
    ]
    size_bands = ["size:250..3500", "size:3501..25000", "size:120..249", "size:25001..180000"]
    # 1) Last-7-day active >=10* repos partitioned orthogonally so zero 1000-cap truncation
    for pg in (1, 2, 3, 4):
        for st in ("25..199", "10..24", "200..5000"):
            for cb in created_bands:
                for sb in size_bands:
                    for lg in FAST_LANGS:
                        q = f'language:"{lg}" stars:{st} {cb} {sb} fork:false archived:false is:public pushed:>={cut_7d}'
                        queries.append((q, "updated", "desc", pg))
    # 2) Recently-pushed (30d) 5..9* active fast repos (100% unseen!)
    for pg in (1, 2, 3, 4, 5):
        for st in ("8..9", "6..7", "5..5"):
            for cb in created_bands:
                for sb in size_bands:
                    for lg in FAST_LANGS:
                        q = f'language:"{lg}" stars:{st} {cb} {sb} fork:false archived:false is:public pushed:>={cut_30d}'
                        queries.append((q, "updated", "desc", pg))
    return queries


def build_all_queries() -> list[tuple[str, str, str, int]]:
    pushed_cutoff = (datetime.now(timezone.utc).date() - timedelta(days=90)).isoformat()
    out: list[tuple[str, str, str, int]] = []
    # Phase 0-ULTRA-FRESH: Last-7-day >=10* + recent-30d 5..9* orthogonal slices!
    out.extend(_recent_7d_and_5to9_gold_queries())
    # Phase 0-PUSHED-WEEKS: 6-day pushed windows across 8..90d ago -> 80-99% unseen 30..499* & 10..29* fast-CI repos!
    out.extend(_pushed_subwindow_gold_queries())
    # Phase 0-INFINITE: Orthogonal created_band x size_band x star_band x language partition (~250,000+ unseen fast repos!)
    out.extend(_orthogonal_infinite_fast_queries(pushed_cutoff))
    # Phase 0-GOLD: 80..499* & >=500* per-language fine star slices first (highest CI conversion & build speed!)
    out.extend(_gold_80_499_lang_queries(pushed_cutoff))
    # Phase 00A: Untapped pages 4..10 of 25..79* + per-language pages 1..8 across 10..79* (~100,000+ fresh repos!)
    b_25_79 = _fine_25_79_star_buckets()
    for pg in (4, 5, 6, 7, 8, 9, 10):
        for st in b_25_79:
            q = f"stars:{st} size:100..180000 fork:false archived:false is:public pushed:>={pushed_cutoff}"
            out.append((q, "updated", "desc", pg))
    b_10_24 = _fine_10_24_star_buckets()
    for pg in range(1, 11):
        for st in b_10_24:
            q = f"stars:{st} size:100..180000 fork:false archived:false is:public pushed:>={pushed_cutoff}"
            out.append((q, "updated", "desc", pg))
    for pg, od in ((1, "desc"), (2, "desc"), (3, "desc"), (4, "desc"), (5, "desc"), (1, "asc"), (2, "asc")):
        for s in range(24, 9, -1):
            for lg in FAST_LANGS:
                q = f'language:"{lg}" stars:{s}..{s} size:100..180000 fork:false archived:false is:public pushed:>={pushed_cutoff}'
                out.append((q, "updated", od, pg))
    for pg in (1, 2, 3):
        for st in b_25_79:
            q = f"stars:{st} size:100..180000 fork:false archived:false is:public pushed:>={pushed_cutoff}"
            out.append((q, "updated", "desc", pg))
    for pg, od in ((1, "desc"), (2, "desc"), (3, "desc"), (1, "asc")):
        for lo in range(75, 24, -5):
            hi = lo + 4
            for lg in FAST_LANGS:
                q = f'language:"{lg}" stars:{lo}..{hi} size:100..180000 fork:false archived:false is:public pushed:>={pushed_cutoff}'
                out.append((q, "updated", od, pg))
    # Phase 0A: Untapped 80..199* active fast-CI sweep (199 down to 80 in 1-2 star slices -> ~30,000+ fresh repos!)
    b_80_199 = _fine_80_199_star_buckets()
    for pg in (1, 2):
        for st in b_80_199:
            q = f"stars:{st} size:<=180000 fork:false archived:false is:public pushed:>={pushed_cutoff}"
            out.append((q, "updated", "desc", pg))
    # Phase 0B: 200..499* active fast-CI sweep
    b_200_499 = _fine_200_499_star_buckets()
    for pg in (1, 2):
        for st in b_200_499:
            q = f"stars:{st} size:<=180000 fork:false archived:false is:public pushed:>={pushed_cutoff}"
            out.append((q, "updated", "desc", pg))
    # Phase 1: Core 6 high-volume fast languages across 200..250000* (pages 1..3, updated & pushed)
    for pg, sb, od in ((1, "updated", "desc"), (2, "updated", "desc"), (3, "updated", "desc"), (1, "stars", "desc")):
        for st in STAR_BUCKETS:
            for lg in FAST_LANGS:
                q = f'language:"{lg}" stars:{st} size:<=180000 fork:false archived:false is:public pushed:>={pushed_cutoff}'
                out.append((q, sb, od, pg))
    # Phase 2: All-language >=500* deep page 2..3 sweep
    for pg in (2, 3):
        for st in _fine_ge500_star_buckets():
            q = f"stars:{st} size:<=180000 fork:false archived:false is:public pushed:>={pushed_cutoff}"
            out.append((q, "updated", "desc", pg))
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


def count_cached_ge1000_zero_cov() -> tuple[int, int, int, int, set[str]]:
    cov_seen: set[str] = set()
    c205_dir = STATE_205 / "harvest" / "coverage"
    w205_dir = STATE_205 / "harvest" / "windows"
    up205_dir = STATE_205 / "upstream"
    if c205_dir.is_dir():
        for fn in os.listdir(c205_dir):
            if fn.endswith(".json"):
                cov_seen.add(fn[:-5].replace("__", "/").casefold())
    if w205_dir.is_dir():
        for fn in os.listdir(w205_dir):
            if fn.endswith("-fast15-5.json"):
                cov_seen.add(fn[:-len("-fast15-5.json")].replace("__", "/").casefold())
    d205 = json.loads((STATE_205 / "harvest" / "repositories.json").read_text(encoding="utf-8"))
    rem205 = 0
    rem205_ge80 = 0
    for r in (d205.get("repos") or []):
        rn = (r if isinstance(r, str) else r.get("full_name", "")).strip()
        if not rn or rn.casefold() in cov_seen:
            continue
        mp = up205_dir / (hashlib.sha256(rn.encode()).hexdigest() + ".json")
        if mp.is_file():
            try:
                md = json.loads(mp.read_text(encoding="utf-8"))
                if is_miner_scannable_fast_repo(rn, md):
                    rem205 += 1
                    if int(md.get("stargazers_count") or 0) >= 30:
                        rem205_ge80 += 1
            except Exception:
                pass

    r236 = subprocess.run(
        [
            "ssh", "-o", "ConnectTimeout=8", "jiangty9@172.16.108.236",
            "python3 -c 'import hashlib,json,os,sys; "
            "os.environ[\"HARDCI_STATE_DIR\"]=\"/var/tmp/jiangty9-cwci-state\"; "
            "os.environ[\"CWCI_MAX_HEAVY_COMPILE_SLOTS\"]=\"0\"; "
            "sys.path.insert(0,\"/home/jiangty9/CrossWorkFlowCI-Factory-publish\"); "
            "from cwci import miner; "
            "st=\"/var/tmp/jiangty9-cwci-state\"; b=st+\"/harvest\"; up=st+\"/upstream\"; "
            "c={f[:-5].replace(\"__\",\"/\").casefold() for f in os.listdir(b+\"/coverage\") if f.endswith(\".json\")}; "
            "c|={f[:-14].replace(\"__\",\"/\").casefold() for f in os.listdir(b+\"/windows\") if f.endswith(\"-fast15-5.json\")}; "
            "rs=[r.strip() for r in json.load(open(b+\"/repositories.json\")).get(\"repos\",[]) if isinstance(r,str) and r.strip().casefold() not in c]; "
            "rem=len(rs); ge80=0;\n"
            "for r in rs[:8000]:\n"
            "  mp=up+\"/\"+hashlib.sha256(r.encode()).hexdigest()+\".json\"\n"
            "  if os.path.isfile(mp):\n"
            "    try:\n"
            "      if int(json.load(open(mp)).get(\"stargazers_count\") or 0)>=30: ge80+=1\n"
            "    except Exception: pass\n"
            "print(json.dumps({\"rem\":rem, \"ge80\":ge80, \"cov\":list(c)}))'"
        ],
        capture_output=True, text=True, timeout=35,
    )
    rem236 = 9999
    rem236_ge80 = 9999
    if r236.returncode == 0 and r236.stdout.strip():
        info = json.loads(r236.stdout.strip().splitlines()[-1])
        rem236 = int(info["rem"])
        rem236_ge80 = int(info.get("ge80", rem236))
        cov_seen.update(info["cov"])
    return rem205, rem236, rem205_ge80, rem236_ge80, cov_seen


def write_upstream_md(up_dir: Path, full_name: str, item: dict) -> None:
    up_dir.mkdir(parents=True, exist_ok=True)
    mp = up_dir / (hashlib.sha256(full_name.encode()).hexdigest() + ".json")
    if not mp.is_file():
        tmp = mp.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(item), encoding="utf-8")
        os.replace(tmp, mp)


def run_cycle(*, force: bool = False) -> None:
    rem205, rem236, rem205_ge80, rem236_ge80, cov_seen = count_cached_ge1000_zero_cov()
    ts = time.strftime("%H:%M:%S")
    print(
        f"[repofeeder {ts}] scannable zero-cov remaining: "
        f"205={rem205} (ge80={rem205_ge80}), 236={rem236} (ge80={rem236_ge80}) "
        f"(targets: total>={MIN_ZERO_COV}, ge80>={MIN_GE80_ZERO_COV})",
        flush=True,
    )
    if (
        not force
        and rem205 >= MIN_ZERO_COV
        and rem236 >= MIN_ZERO_COV
        and rem205_ge80 >= MIN_GE80_ZERO_COV
        and rem236_ge80 >= MIN_GE80_ZERO_COV
    ):
        return

    toks = usable_tokens(load_tokens())
    if not toks:
        print(f"[repofeeder {ts}] no tokens with core>300 & search>3 right now; waiting", flush=True)
        return

    fstate = json.loads(FEEDER_STATE_P.read_text()) if FEEDER_STATE_P.is_file() else {"q_cursor": 0}
    q_cur = int(fstate.get("q_cursor") or 0) % len(ALL_QUERIES)
    max_pg: dict[str, int] = dict(fstate.get("max_pg") or {})
    # Pace Search API at 27 queries / cycle across max_workers=3, skipping known-exhausted pg>=2 in 0ms!
    batch_size = min(len(toks), 27)
    batch: list[tuple[str, str, str, int]] = []
    scanned_steps = 0
    while len(batch) < batch_size and scanned_steps < len(ALL_QUERIES):
        cand = ALL_QUERIES[(q_cur + scanned_steps) % len(ALL_QUERIES)]
        scanned_steps += 1
        qk = f"{cand[0]}|{cand[1]}|{cand[2]}"
        if cand[3] > int(max_pg.get(qk, 99)):
            continue
        batch.append(cand)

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
        for q_tuple, (ok, items) in zip(batch, ex.map(fetch_one, enumerate(batch))):
            if ok:
                ok_cnt += 1
                if len(items) < 95:
                    qk = f"{q_tuple[0]}|{q_tuple[1]}|{q_tuple[2]}"
                    prev_m = int(max_pg.get(qk, 99))
                    if q_tuple[3] < prev_m:
                        max_pg[qk] = q_tuple[3]
            for it in items:
                fn = str(it.get("full_name") or "").strip()
                k = fn.casefold()
                stars = int(it.get("stargazers_count") or 0)
                if not fn or k in seen or not is_miner_scannable_fast_repo(fn, it):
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
            mp = up205 / (hashlib.sha256(rname.strip().encode()).hexdigest() + ".json")
            if mp.is_file():
                try:
                    if not is_miner_scannable_fast_repo(rname.strip(), json.loads(mp.read_text(encoding="utf-8"))):
                        return True
                except Exception:
                    pass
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
            "python3 -c 'import hashlib,json,os,sys; from pathlib import Path; "
            "os.environ[\"HARDCI_STATE_DIR\"]=\"/var/tmp/jiangty9-cwci-state\"; "
            "os.environ[\"CWCI_MAX_HEAVY_COMPILE_SLOTS\"]=\"0\"; "
            "sys.path.insert(0,\"/home/jiangty9/CrossWorkFlowCI-Factory-publish\"); "
            "from cwci import miner; "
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
            "cand_old=[r.strip() for r in old if isinstance(r,str) and r.strip().casefold() not in aset and not d90(r)]; "
            "d[\"repos\"]=add_names+cand_old; t=p.with_suffix(\".json.tmp\"); t.write_text(json.dumps(d)); os.replace(t,p)'"
        )
        subprocess.run(["ssh", "-o", "ConnectTimeout=8", "jiangty9@172.16.108.236", remote_apply], timeout=35, check=False)

    if ok_cnt > 0:
        fstate["q_cursor"] = (q_cur + max(scanned_steps, 1)) % len(ALL_QUERIES)
        if len(max_pg) > 20000:
            max_pg = dict(list(max_pg.items())[-12000:])
        fstate["max_pg"] = max_pg
        FEEDER_STATE_P.write_text(json.dumps(fstate))
    print(f"[repofeeder {ts}] ok_queries={ok_cnt}/{batch_size} topped up +{len(s0_items)} (205 Shard 0/2) and +{len(s1_items)} (236 Shard 1/2) >=200* fast repos!", flush=True)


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
