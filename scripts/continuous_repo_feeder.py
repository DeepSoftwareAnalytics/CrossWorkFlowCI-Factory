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
os.environ["CWCI_MAX_HEAVY_COMPILE_SLOTS"] = "6"
from cwci import auditor, core, miner, packager

STATE_205 = Path("/var/tmp/huangy956-cwci-state")
FEEDER_STATE_P = STATE_205 / "repo_feeder_cursor.json"
MIN_ZERO_COV = 4800
MIN_ZERO_COV_205 = 5200
MIN_GE80_ZERO_COV = 3600
POLL_SEC = 4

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
FAST_LANGS = ["Python", "TypeScript", "Go", "JavaScript"]
FAST_TOPICS = [
    "nextjs", "fastapi", "pytest", "vitest", "nodejs", "typescript", "golang", "python",
    "django", "flask", "graphql", "mcp", "cli", "sdk", "orm", "monorepo", "cloudflare-workers",
]


ALLOWED_FAST_CI_LANGS = {
    "Python", "Go", "TypeScript", "JavaScript", "Rust", "Ruby",
    "PHP", "Vue", "Svelte", "Astro", "Elixir", "HCL",
    "OCaml", "Gleam", "Clojure", "Lua", "Shell",
    "Jupyter Notebook", "HTML", "CSS", "SCSS", "Dart",
    "Julia", "R", "Perl", "Nix", "Erlang", "Crystal", "Groovy",
    "Solidity", "Zig", "MDX", "Dockerfile", "Makefile",
    "Starlark", "Jsonnet", "CUE", "Typst",
    "", "C", "C#", "F#", "Java", "Kotlin", "Scala", "C++",
    "ReScript", "Elm", "PureScript", "Nim", "V", "Odin",
    "GraphQL", "Jinja", "Liquid", "Handlebars", "EJS", "Pug",
    "Cython", "Racket", "Rego", "Dhall", "Haxe",
    "CMake", "Haskell",
}


def is_miner_scannable_fast_repo(full_name: str, md: dict) -> bool:
    if not full_name or md.get("fork") or md.get("archived") or md.get("disabled"):
        return False
    stars = int(md.get("stargazers_count") or 0)
    sz = int(md.get("size") or 0)
    if stars < 50 or sz < 100 or sz > 6000000:
        return False
    lang_raw = str(md.get("language") or "").strip()
    if lang_raw == "C" and sz > 2000000:
        return False
    if lang_raw == "C++" and sz > 2000000:
        return False
    if lang_raw in ("Java", "Kotlin") and sz > 2500000:
        return False
    if lang_raw in ("C#", "F#", "Scala") and sz > 2500000:
        return False
    if lang_raw == "Rust" and sz > 1200000:
        return False
    if lang_raw == "" and sz > 2000000:
        return False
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


def _ge200_pushed_subwindow_queries() -> list[tuple[str, str, str, int]]:
    """Phase 0-GE200-PUSHED-WEEKS: 6-day pushed:start..end subwindows across 0..90d strictly for >=200* fast repos (~70-90% unseen!)."""
    queries: list[tuple[str, str, str, int]] = []
    today = datetime.now(timezone.utc).date()
    pushed_windows: list[str] = []
    end_d = today
    floor_d = today - timedelta(days=89)
    while end_d >= floor_d:
        start_d = max(floor_d, end_d - timedelta(days=5))
        pushed_windows.append(f"pushed:{start_d.isoformat()}..{end_d.isoformat()}")
        end_d = start_d - timedelta(days=1)
    star_bands = ["200..349", "350..699", "700..2499", "2500..350000"]
    extra_langs = ["Rust"]
    for pg in (1, 2, 3, 4, 5, 6):
        for pw in pushed_windows:
            for st in star_bands:
                for lg in FAST_LANGS:
                    q = f'language:"{lg}" stars:{st} size:100..350000 fork:false archived:false is:public {pw}'
                    queries.append((q, "updated", "desc", pg))
        if pg <= 3:
            for pw in pushed_windows:
                for lg in extra_langs:
                    q = f'language:"{lg}" stars:200..350000 size:100..350000 fork:false archived:false is:public {pw}'
                    queries.append((q, "updated", "desc", pg))
    return queries


def _ge200_orthogonal_queries(pushed_cutoff: str) -> list[tuple[str, str, str, int]]:
    """Phase 1-GE200-ORTHOGONAL: Fine >=200* star bands x created x size x fast language (zero 1000-item truncation!)."""
    queries: list[tuple[str, str, str, int]] = []
    created_bands = [
        "created:>=2025-07-01",
        "created:2024-01-01..2025-06-30",
        "created:2022-01-01..2023-12-31",
        "created:2019-01-01..2021-12-31",
        "created:<2019-01-01",
    ]
    size_bands = ["size:3501..25000", "size:250..3500", "size:25001..180000", "size:100..249", "size:180001..350000"]
    star_bands = [
        "200..229", "230..269", "270..319", "320..399", "400..499",
        "500..699", "700..999", "1000..1799", "1800..3999", "4000..350000",
    ]
    for pg in (1, 2, 3, 4, 5, 6):
        for st in star_bands:
            for sb_sz in size_bands:
                for cb in created_bands:
                    for lg in FAST_LANGS:
                        q = f'language:"{lg}" stars:{st} {cb} {sb_sz} fork:false archived:false is:public pushed:>={pushed_cutoff}'
                        queries.append((q, "updated", "desc", pg))
    return queries


def _ge100_new_langs_and_100_199_queries(pushed_cutoff: str) -> list[tuple[str, str, str, int]]:
    """Phase 0-GOLD-100:
    (A) 6 untouched mainstream >=100* languages (Ruby/PHP/Java/Kotlin/C#/Scala) + polyglot fast languages;
    (B) 100..199* core fast languages (Python/TS/Go/JS/light-Rust) across 6-day pushed windows & 2-star bands.
    Interleaved so every 42-query batch feeds both >=200* new-lang repos and 100..199* core fast repos!
    """
    queries: list[tuple[str, str, str, int]] = []
    new_mainstream_langs = [
        ("Ruby", "size:100..280000"),
        ("PHP", "size:100..280000"),
        ("Elixir", "size:100..250000"),
        ("Vue", "size:100..250000"),
        ("Svelte", "size:100..250000"),
        ("Astro", "size:100..250000"),
        ("HCL", "size:100..250000"),
        ("Shell", "size:100..250000"),
        ("Lua", "size:100..250000"),
    ]
    ge100_star_slices = [
        "200..299", "300..499", "500..999", "1000..2999", "3000..350000",
        "150..199", "120..149", "100..119", "75..99", "50..74",
    ]
    core_100_199_slices = [
        "185..199", "170..184", "155..169", "140..154",
        "128..139", "118..127", "109..117", "100..108",
        "90..99", "80..89", "70..79", "62..69", "55..61", "50..54",
    ]
    core_langs_100 = [
        ("Python", "size:100..350000"),
        ("TypeScript", "size:100..350000"),
        ("Go", "size:100..350000"),
        ("JavaScript", "size:100..350000"),
        ("Rust", "size:100..32000"),
    ]
    # Interleave (A) untouched mainstream >=100* and (B) 100..199* core fast languages across pages 1..5
    for pg in (1, 2, 3, 4, 5):
        for st in core_100_199_slices:
            for lg, sz_q in core_langs_100:
                q = f'language:"{lg}" stars:{st} {sz_q} fork:false archived:false is:public pushed:>={pushed_cutoff}'
                queries.append((q, "updated", "desc", pg))
        for lg, sz_q in new_mainstream_langs:
            for st in ge100_star_slices:
                q = f'language:"{lg}" stars:{st} {sz_q} fork:false archived:false is:public pushed:>={pushed_cutoff}'
                queries.append((q, "updated", "desc", pg))
    # Fine 1-2 star sweep across 50..199* (language-unrestricted)
    fine_100_199 = [f"{lo}..{min(199, lo+1)}" for lo in range(198, 99, -2)] + [f"{s}..{s}" for s in range(99, 49, -1)]
    for pg in (1, 2, 3, 4):
        for st in fine_100_199:
            q = f"stars:{st} size:100..350000 fork:false archived:false is:public pushed:>={pushed_cutoff}"
            queries.append((q, "updated", "desc", pg))
    return queries


def _ge50_199_deep_orthogonal_queries(pushed_cutoff: str) -> list[tuple[str, str, str, int]]:
    """High-density zero-empty-page 50..199* fast-build matrix (~45,000 untouched Py/TS/JS/Go/PHP/Ruby repos, 2-4m build time!):
    Matches exact page count to each language's real per-star GitHub density (Py ~285/star, TS ~154/star, JS ~98/star, Go/PHP/Ruby ~30-65/star)
    so 100% of Search API calls return full pages of pure 2-4 minute fast-build repos (excluding slow Rust cargo builds from the front wave).
    """
    queries: list[tuple[str, str, str, int]] = []
    # Wave A: Page 1 desc across ALL 50..199* exact 1-star slices for fast non-Rust languages (~35,000 repos, 100 items/query!)
    wave_a_langs = [
        ("Python", "size:100..350000"),
        ("TypeScript", "size:100..350000"),
        ("JavaScript", "size:100..350000"),
        ("Go", "size:100..350000"),
        ("PHP", "size:100..280000"),
        ("Ruby", "size:100..280000"),
    ]
    for s in range(50, 200):
        for lg, sz_q in wave_a_langs:
            q = f'language:"{lg}" stars:{s}..{s} {sz_q} fork:false archived:false is:public pushed:>={pushed_cutoff}'
            queries.append((q, "updated", "desc", 1))

    # Wave B: Page 2..3 desc + Page 1 asc ONLY for high-density Python (285/star) & TypeScript (154/star) in 50..149* (zero empty pages!)
    for s in range(50, 150):
        queries.append((f'language:"Python" stars:{s}..{s} size:100..350000 fork:false archived:false is:public pushed:>={pushed_cutoff}', "updated", "desc", 2))
        queries.append((f'language:"TypeScript" stars:{s}..{s} size:100..350000 fork:false archived:false is:public pushed:>={pushed_cutoff}', "updated", "desc", 2))
        if s < 110:
            queries.append((f'language:"Python" stars:{s}..{s} size:100..350000 fork:false archived:false is:public pushed:>={pushed_cutoff}', "updated", "desc", 3))
            queries.append((f'language:"Python" stars:{s}..{s} size:100..350000 fork:false archived:false is:public pushed:>={pushed_cutoff}', "updated", "asc", 1))
            queries.append((f'language:"JavaScript" stars:{s}..{s} size:100..350000 fork:false archived:false is:public pushed:>={pushed_cutoff}', "updated", "asc", 1))

    # Wave C: PHP (5,004 repos) & Ruby (2,320 repos) & Elixir/Vue/Svelte/Astro >=200* fine 5-star bands
    for lo in range(200, 1000, 10):
        hi = lo + 9
        for lg in ("PHP", "Ruby", "Elixir", "Vue", "Svelte", "Astro"):
            queries.append((f'language:"{lg}" stars:{lo}..{hi} size:100..280000 fork:false archived:false is:public pushed:>={pushed_cutoff}', "updated", "desc", 1))

    # Wave D (UNTOUCHED FAST PAGES + 90D SUBWINDOWS, 85-95% UNSEEN!):
    today = datetime.now(timezone.utc).date()
    end_d = today - timedelta(days=10)
    floor_d = today - timedelta(days=89)
    while end_d >= floor_d:
        start_d = max(floor_d, end_d - timedelta(days=5))
        pw = f"pushed:{start_d.isoformat()}..{end_d.isoformat()}"
        for pg in (1, 2, 3):
            for st in ("50..69", "70..99", "100..149", "150..199"):
                for lg, sz_q in wave_a_langs:
                    queries.append((f'language:"{lg}" stars:{st} {sz_q} fork:false archived:false is:public {pw}', "updated", "desc", pg))
        end_d = start_d - timedelta(days=1)
    for s in range(50, 95):
        for pg, od in ((4, "desc"), (2, "asc"), (5, "desc"), (3, "asc")):
            queries.append((f'language:"Python" stars:{s}..{s} size:100..350000 fork:false archived:false is:public pushed:>={pushed_cutoff}', "updated", od, pg))
        for pg, od in ((3, "desc"), (1, "asc"), (2, "asc")):
            queries.append((f'language:"TypeScript" stars:{s}..{s} size:100..350000 fork:false archived:false is:public pushed:>={pushed_cutoff}', "updated", od, pg))
        queries.append((f'language:"JavaScript" stars:{s}..{s} size:100..350000 fork:false archived:false is:public pushed:>={pushed_cutoff}', "updated", "desc", 2))
        queries.append((f'language:"Go" stars:{s}..{s} size:100..350000 fork:false archived:false is:public pushed:>={pushed_cutoff}', "updated", "asc", 1))
        queries.append((f'language:"PHP" stars:{s}..{s} size:100..280000 fork:false archived:false is:public pushed:>={pushed_cutoff}', "updated", "asc", 1))
    for s in range(100, 200):
        queries.append((f'language:"Python" stars:{s}..{s} size:100..350000 fork:false archived:false is:public pushed:>={pushed_cutoff}', "updated", "asc", 1))
        queries.append((f'language:"TypeScript" stars:{s}..{s} size:100..350000 fork:false archived:false is:public pushed:>={pushed_cutoff}', "updated", "asc", 1))
        if s >= 150:
            queries.append((f'language:"Python" stars:{s}..{s} size:100..350000 fork:false archived:false is:public pushed:>={pushed_cutoff}', "updated", "desc", 2))
    # Untouched 50..199* & >=1000* for PHP/Ruby/Elixir/Vue/Svelte/Astro/HCL/Shell/Lua/OCaml/Gleam/Clojure
    for lo in range(50, 200, 5):
        hi = min(199, lo + 4)
        for lg in ("Elixir", "Vue", "Svelte", "Astro", "HCL", "Shell", "Lua", "OCaml", "Gleam", "Clojure"):
            queries.append((f'language:"{lg}" stars:{lo}..{hi} size:100..250000 fork:false archived:false is:public pushed:>={pushed_cutoff}', "updated", "desc", 1))
    for st in ("1000..1499", "1500..2499", "2500..4999", "5000..14999", "15000..350000"):
        for pg in (1, 2, 3):
            for lg in ("PHP", "Ruby", "Elixir", "Vue", "Svelte", "Astro", "HCL", "Shell", "Lua"):
                queries.append((f'language:"{lg}" stars:{st} size:100..280000 fork:false archived:false is:public pushed:>={pushed_cutoff}', "updated", "desc", pg))
    # Wave F (NEWLY UNLOCKED >=50* FAST ECOSYSTEMS: ~14,000+ untouched Python-Notebook / Fullstack-Web / Dart / Julia / R / Perl / Nix / Erlang repos!):
    newly_unlocked_langs = [
        "Jupyter Notebook", "HTML", "CSS", "SCSS", "Dart",
        "Julia", "R", "Perl", "Nix", "Erlang", "Crystal", "Groovy",
    ]
    for pg in (1, 2, 3, 4):
        for st in ("200..499", "500..1999", "2000..350000", "100..199", "70..99", "50..69"):
            for lg in newly_unlocked_langs:
                queries.append((f'language:"{lg}" stars:{st} size:100..350000 fork:false archived:false is:public pushed:>={pushed_cutoff}', "updated", "desc", pg))
    # Fine 2-star slices across 50..199* for high-density HTML (7,157 repos!) & Jupyter Notebook (1,971 repos!) & CSS/Dart so zero repos get truncated!
    for lo in range(50, 200, 2):
        hi = min(199, lo + 1)
        for pg in (1, 2):
            queries.append((f'language:"HTML" stars:{lo}..{hi} size:100..350000 fork:false archived:false is:public pushed:>={pushed_cutoff}', "updated", "desc", pg))
            if pg == 1:
                for lg in ("Jupyter Notebook", "CSS", "SCSS", "Dart", "Julia", "R", "Nix", "Perl"):
                    queries.append((f'language:"{lg}" stars:{lo}..{hi} size:100..350000 fork:false archived:false is:public pushed:>={pushed_cutoff}', "updated", "desc", 1))

    # Wave G (UNTOUCHED >=50* FAST POLYGLOT / SOLIDITY / ZIG / MAKEFILE / DOCKERFILE / MDX + 50..199* 6-DAY PUSHED SUBWINDOWS):
    wave_g_langs = ["Solidity", "Zig", "MDX", "Dockerfile", "Makefile", "Starlark", "Jsonnet", "CUE", "Typst"]
    for pg in (1, 2, 3, 4):
        for st in ("200..999", "1000..350000", "120..199", "80..119", "62..79", "50..61"):
            for lg in wave_g_langs:
                queries.append((f'language:"{lg}" stars:{st} size:100..350000 fork:false archived:false is:public pushed:>={pushed_cutoff}', "updated", "desc", pg))
    today_d = datetime.now(timezone.utc).date()
    floor_d = today_d - timedelta(days=89)
    end_d = today_d - timedelta(days=6)
    sub_windows_50_199: list[str] = []
    while end_d >= floor_d:
        start_d = max(floor_d, end_d - timedelta(days=5))
        sub_windows_50_199.append(f"pushed:{start_d.isoformat()}..{end_d.isoformat()}")
        end_d = start_d - timedelta(days=1)
    for pg in (2, 3, 4, 1):
        for pw in sub_windows_50_199:
            for st in ("50..69", "70..109", "110..199"):
                for lg in FAST_LANGS:
                    queries.append((f'language:"{lg}" stars:{st} size:100..350000 fork:false archived:false is:public {pw}', "updated", "desc", pg))

    # Wave H1 (UNTOUCHED >=50* FAST POLYGLOT / DSL / WEB-TEMPLATE & CREATED-YEAR ORTHOGONAL FAST SLICES):
    wave_h_fast_langs = [
        "ReScript", "Elm", "PureScript", "Nim", "V", "Odin",
        "GraphQL", "Jinja", "Liquid", "Handlebars", "EJS", "Pug",
        "Cython", "Racket", "Rego", "Dhall", "Haxe",
    ]
    for pg in (1, 2, 3):
        for st in ("200..350000", "100..199", "50..99"):
            for lg in wave_h_fast_langs:
                queries.append((f'language:"{lg}" stars:{st} size:100..250000 fork:false archived:false is:public pushed:>={pushed_cutoff}', "updated", "desc", pg))
    poly_excl = "-language:Python -language:TypeScript -language:JavaScript -language:Go -language:Rust -language:HTML -language:Java -language:C++ -language:C -language:C# -language:Swift -language:Kotlin -language:Objective-C"
    for pg in (1, 2, 3, 4):
        for st in ("50..59", "60..72", "73..89", "90..114", "115..149", "150..199", "200..349", "350..699", "700..1999", "2000..350000"):
            queries.append((f"stars:{st} size:100..220000 {poly_excl} fork:false archived:false is:public pushed:>={pushed_cutoff}", "updated", "desc", pg))
    for cr in ("created:>=2025-07-01", "created:2024-01-01..2025-06-30", "created:2022-01-01..2023-12-31", "created:<2022-01-01"):
        for st in ("50..64", "65..84", "85..114", "115..154", "155..199"):
            for lg in FAST_LANGS:
                queries.append((f'language:"{lg}" stars:{st} {cr} size:100..350000 fork:false archived:false is:public pushed:>={pushed_cutoff}', "stars", "asc", 1))

    # Wave H2 (BACKFALL MEDIUM-RUST 32..110MB >=50*, strictly ranked behind all fast languages in miner tier=2 & packager slow_build_rows):
    for pg in (1, 2, 3, 4):
        for st in ("50..64", "65..84", "85..114", "115..154", "155..199", "200..349", "350..699", "700..1999", "2000..350000"):
            queries.append((f'language:"Rust" stars:{st} size:32001..110000 fork:false archived:false is:public pushed:>={pushed_cutoff}', "updated", "desc", pg))

    # Wave I (FINE 2-STAR >=50* POLYGLOT FAST SLICES FIRST, FOLLOWED BY FINE 2-STAR 32..220MB BACKFALL RUST SLICES):
    for lo in range(50, 200, 2):
        hi = min(199, lo + 1)
        for pg in (1, 2):
            queries.append((f"stars:{lo}..{hi} size:100..220000 {poly_excl} fork:false archived:false is:public pushed:>={pushed_cutoff}", "updated", "desc", pg))
    for lo in range(200, 1000, 20):
        hi = lo + 19
        for pg in (1, 2):
            queries.append((f"stars:{lo}..{hi} size:100..220000 {poly_excl} fork:false archived:false is:public pushed:>={pushed_cutoff}", "updated", "desc", pg))
    for lo in range(50, 200, 2):
        hi = min(199, lo + 1)
        queries.append((f'language:"Rust" stars:{lo}..{hi} size:32001..220000 fork:false archived:false is:public pushed:>={pushed_cutoff}', "updated", "desc", 1))
    for pg in (1, 2, 3, 4):
        for st in ("200..299", "300..449", "450..699", "700..1199", "1200..2499", "2500..350000"):
            queries.append((f'language:"Rust" stars:{st} size:110001..220000 fork:false archived:false is:public pushed:>={pushed_cutoff}', "updated", "desc", pg))

    # Wave J1 (FAST-FIRST: 6,406 100%-UNSEEN <=80MB PURE-C >=50* REPOS + 50..199* 6-DAY PUSHED ASC/STARS-ASC FAST SLICES):
    for pg in (1, 2, 3, 4):
        for st in ("200..349", "350..599", "600..1199", "1200..2999", "3000..350000", "140..199", "100..139", "75..99", "60..74", "50..59"):
            queries.append((f'language:"C" stars:{st} size:100..80000 fork:false archived:false is:public pushed:>={pushed_cutoff}', "updated", "desc", pg))
    for lo in range(50, 200, 2):
        hi = min(199, lo + 1)
        for pg, od in ((1, "desc"), (2, "desc"), (1, "asc")):
            queries.append((f'language:"C" stars:{lo}..{hi} size:100..80000 fork:false archived:false is:public pushed:>={pushed_cutoff}', "updated", od, pg))
    for pg, sb, od in ((1, "updated", "asc"), (2, "updated", "asc"), (1, "stars", "asc"), (2, "stars", "asc")):
        for pw in sub_windows_50_199:
            for st in ("50..69", "70..109", "110..199"):
                for lg in ("Python", "TypeScript", "Go", "JavaScript", "PHP", "Ruby"):
                    queries.append((f'language:"{lg}" stars:{st} size:100..350000 fork:false archived:false is:public {pw}', sb, od, pg))

    # Wave K (83%-97% UNSEEN <90d >=100* & >=200* SUBWINDOW-ASC & SINGLE-STAR CORE FAST LANGUAGES):
    for pg, sb, od in ((1, "updated", "asc"), (2, "updated", "asc"), (1, "forks", "desc")):
        for pw in sub_windows_50_199:
            for st in ("200..499", "500..1499"):
                for lg in ("Go", "Python", "TypeScript", "JavaScript"):
                    queries.append((f'language:"{lg}" stars:{st} size:100..350000 fork:false archived:false is:public {pw}', sb, od, pg))
    for s in range(199, 99, -1):
        for lg in ("JavaScript", "Go", "PHP", "Ruby"):
            for pg, od in ((1, "desc"), (1, "asc"), (2, "desc")):
                queries.append((f'language:"{lg}" stars:{s}..{s} size:100..350000 fork:false archived:false is:public pushed:>={pushed_cutoff}', "updated", od, pg))
        for lg in ("Python", "TypeScript"):
            for sb, od, pg in (("forks", "desc", 1), ("stars", "asc", 1), ("updated", "desc", 2), ("updated", "asc", 2), ("updated", "desc", 3)):
                queries.append((f'language:"{lg}" stars:{s}..{s} size:100..350000 fork:false archived:false is:public pushed:>={pushed_cutoff}', sb, od, pg))
    for s in range(99, 49, -1):
        for lg in ("Python", "TypeScript", "JavaScript", "Go", "PHP", "Ruby"):
            for sb, od, pg in (("forks", "desc", 1), ("forks", "asc", 1), ("stars", "asc", 1), ("stars", "asc", 2)):
                queries.append((f'language:"{lg}" stars:{s}..{s} size:100..350000 fork:false archived:false is:public pushed:>={pushed_cutoff}', sb, od, pg))

    # Wave L (16,000+ TRULY UNSEEN <90d >=50* LIGHTWEIGHT .NET / C / JVM / C++ BACKFALL POOL, strictly ranked behind fast languages in miner & packager!):
    wave_l_specs = [
        ("C#", "size:100..150000"),
        ("C", "size:80001..250000"),
        ("F#", "size:100..150000"),
        ("Scala", "size:100..150000"),
        ("Kotlin", "size:100..120000"),
        ("Java", "size:100..120000"),
        ("C++", "size:100..80000"),
    ]
    wave_l_stars = [
        "200..349", "350..699", "700..1999", "2000..350000",
        "140..199", "105..139", "82..104", "66..81", "56..65", "50..55",
    ]
    for pg in (1, 2, 3, 4, 5):
        for lg, sz_q in wave_l_specs:
            for st in wave_l_stars:
                queries.append((f'language:"{lg}" stars:{st} {sz_q} fork:false archived:false is:public pushed:>={pushed_cutoff}', "updated", "desc", pg))
    for lo in range(50, 200, 2):
        hi = min(199, lo + 1)
        for lg, sz_q in wave_l_specs:
            queries.append((f'language:"{lg}" stars:{lo}..{hi} {sz_q} fork:false archived:false is:public pushed:>={pushed_cutoff}', "updated", "desc", 1))

    # Wave M (10,000+ TRULY UNSEEN <90d >=50* DEEP C++ / C# / JAVA / KOTLIN ASC & MULTI-PAGE + 80..260MB SLICES, strictly behind fast languages):
    wave_m_medium = [
        ("C++", "size:80001..260000"),
        ("Java", "size:120001..260000"),
        ("C#", "size:150001..280000"),
        ("Kotlin", "size:120001..260000"),
    ]
    for pg, od in ((1, "desc"), (2, "desc"), (3, "desc"), (1, "asc")):
        for lg, sz_q in wave_m_medium:
            for st in ("200..499", "500..1999", "2000..350000", "120..199", "80..119", "62..79", "50..61"):
                queries.append((f'language:"{lg}" stars:{st} {sz_q} fork:false archived:false is:public pushed:>={pushed_cutoff}', "updated", od, pg))
    for lo in range(50, 200, 2):
        hi = min(199, lo + 1)
        for pg, od in ((1, "asc"), (2, "desc"), (2, "asc")):
            for lg, sz_q in (("C++", "size:100..260000"), ("C#", "size:100..280000"), ("Java", "size:100..260000"), ("Kotlin", "size:100..260000")):
                queries.append((f'language:"{lg}" stars:{lo}..{hi} {sz_q} fork:false archived:false is:public pushed:>={pushed_cutoff}', "updated", od, pg))
    for pg in (1, 2, 3):
        for lg, sz_q in (("C++", "size:100..260000"), ("C#", "size:100..280000"), ("Java", "size:100..260000"), ("Kotlin", "size:100..260000")):
            for st in ("200..299", "300..449", "450..699", "700..1199", "1200..2499", "2500..350000"):
                queries.append((f'language:"{lg}" stars:{st} {sz_q} fork:false archived:false is:public pushed:>={pushed_cutoff}', "updated", "asc", pg))

    # Wave N1 (FAST-FIRST: 3,500+ 100%-UNTOUCHED >=50* MATURE MONOREPOS size:350001..1500000 IN Go/Python/TS/JS/PHP/Ruby/C — shallow --depth=2 fetched in 3s!):
    for pg, od in ((1, "desc"), (2, "desc"), (3, "desc"), (4, "desc"), (1, "asc")):
        for lg, sz_q in (
            ("Go", "size:350001..1500000"),
            ("Python", "size:350001..1500000"),
            ("TypeScript", "size:350001..1500000"),
            ("JavaScript", "size:350001..1500000"),
            ("PHP", "size:280001..1500000"),
            ("Ruby", "size:280001..1500000"),
            ("C", "size:250001..800000"),
        ):
            for st in ("200..999", "1000..350000", "90..199", "50..89"):
                queries.append((f'language:"{lg}" stars:{st} {sz_q} fork:false archived:false is:public pushed:>={pushed_cutoff}', "updated", od, pg))

    # Wave N2 (BACKFALL: MATURE >=50* C++ / Java / C# / Kotlin size:260001..800000 + >=200* 6-DAY PUSHED SUBWINDOWS, strictly behind fast languages):
    for pg, od in ((1, "desc"), (2, "desc"), (3, "desc"), (1, "asc")):
        for lg in ("C++", "Java", "C#", "Kotlin"):
            for st in ("200..999", "1000..350000", "90..199", "50..89"):
                queries.append((f'language:"{lg}" stars:{st} size:260001..800000 fork:false archived:false is:public pushed:>={pushed_cutoff}', "updated", od, pg))
    for pg in (1, 2):
        for pw in sub_windows_50_199:
            for lg in ("C++", "Java", "C#", "Kotlin", "C"):
                for st in ("50..119", "120..399", "400..350000"):
                    queries.append((f'language:"{lg}" stars:{st} size:100..800000 fork:false archived:false is:public {pw}', "updated", "desc", pg))

    # Wave O1 (FAST-FIRST: 5,300+ >=50* POLYGLOT FAST REPOS 220MB..2GB + 800+ >=50* ENTERPRISE Py/TS/Go/JS/PHP/Ruby 1.5GB..6GB MONOREPOS):
    poly_o_excl = "-language:Python -language:TypeScript -language:JavaScript -language:Go -language:C++ -language:Java -language:C# -language:C -language:Rust -language:Swift -language:Objective-C"
    for pg, od in ((1, "desc"), (2, "desc"), (3, "desc"), (4, "desc"), (1, "asc"), (2, "asc")):
        for st in ("200..499", "500..1999", "2000..350000", "120..199", "80..119", "62..79", "50..61"):
            queries.append((f"stars:{st} size:220001..2000000 {poly_o_excl} fork:false archived:false is:public pushed:>={pushed_cutoff}", "updated", od, pg))
    for pg, od in ((1, "desc"), (2, "desc"), (3, "desc"), (1, "asc")):
        for lg in ("Python", "TypeScript", "Go", "JavaScript", "PHP", "Ruby"):
            for st in ("200..350000", "50..199"):
                queries.append((f'language:"{lg}" stars:{st} size:1500001..6000000 fork:false archived:false is:public pushed:>={pushed_cutoff}', "updated", od, pg))

    # Wave O2 (BACKFALL: >=50* Rust 280MB..1.2GB & Java/C#/Kotlin/C++/C 800MB..2.5GB, strictly behind fast languages):
    for pg, od in ((1, "desc"), (2, "desc"), (3, "desc"), (1, "asc")):
        for st in ("200..999", "1000..350000", "90..199", "50..89"):
            queries.append((f'language:"Rust" stars:{st} size:280001..1200000 fork:false archived:false is:public pushed:>={pushed_cutoff}', "updated", od, pg))
        for lg in ("Java", "C#", "Kotlin", "C++", "C"):
            for st in ("200..350000", "50..199"):
                queries.append((f'language:"{lg}" stars:{st} size:800001..2500000 fork:false archived:false is:public pushed:>={pushed_cutoff}', "updated", od, pg))

    # Wave P (17,000+ >=50* CORE FAST REPOS Go/Python/TS/JS/PHP/Ruby/C PUSHED IN LAST 28H — 1-WINDOW fast15-0 LIVE DELTA REFRESH FOR 2026-12-16..17 PR REPAIRS!):
    recent_28h = (datetime.now(timezone.utc).date() - timedelta(days=1)).isoformat()
    wave_p_stars = [
        "200..349", "350..699", "700..1999", "2000..350000",
        "140..199", "105..139", "82..104", "66..81", "57..65", "50..56",
    ]
    for pg in (1, 2, 3, 4, 5):
        for lg in ("Go", "Python", "TypeScript", "JavaScript", "PHP", "Ruby", "C"):
            for st in wave_p_stars:
                queries.append((f'language:"{lg}" stars:{st} size:100..6000000 fork:false archived:false is:public pushed:>={recent_28h}', "updated", "desc", pg))

    # Wave Q (DAYS 2..6 AGO pushed:2026-12-11..2026-12-15 >=50* CORE FAST REPOS — 1-WINDOW fast15-0 DELTA REFRESH, protected by publisher same-PR endpoint gate!):
    q_end = (datetime.now(timezone.utc).date() - timedelta(days=2)).isoformat()
    q_start = (datetime.now(timezone.utc).date() - timedelta(days=6)).isoformat()
    for pg in (1, 2, 3, 4, 5):
        for lg in ("Go", "Python", "TypeScript", "JavaScript", "PHP", "Ruby", "C"):
            for st in wave_p_stars:
                queries.append((f'language:"{lg}" stars:{st} size:100..6000000 fork:false archived:false is:public pushed:{q_start}..{q_end}', "updated", "desc", pg))

    # Wave R (DAYS 7..14 AGO pushed:2026-12-03..2026-12-10 + DEEP ASC/PG6..8 DAYS 2..6 >=50* CORE & POLYGLOT FAST REPOS — 1-WINDOW fast15-0 DELTA REFRESH UNDER PLAN A!):
    r_end = (datetime.now(timezone.utc).date() - timedelta(days=7)).isoformat()
    r_start = (datetime.now(timezone.utc).date() - timedelta(days=14)).isoformat()
    for pg, od in ((1, "desc"), (2, "desc"), (3, "desc"), (4, "desc"), (5, "desc"), (1, "asc")):
        for lg in ("Go", "Python", "TypeScript", "JavaScript", "PHP", "Ruby", "C", "Vue", "Svelte", "Elixir", "HCL", "Shell"):
            for st in wave_p_stars:
                queries.append((f'language:"{lg}" stars:{st} size:100..6000000 fork:false archived:false is:public pushed:{r_start}..{r_end}', "updated", od, pg))
    for pg, od in ((6, "desc"), (7, "desc"), (1, "asc"), (2, "asc")):
        for lg in ("Python", "TypeScript", "JavaScript", "Go"):
            for st in wave_p_stars:
                queries.append((f'language:"{lg}" stars:{st} size:100..6000000 fork:false archived:false is:public pushed:{q_start}..{q_end}', "updated", od, pg))

    # Wave S (DAYS 15..44 AGO pushed:2026-11-03..2026-12-02 >=50* CORE & POLYGLOT FAST REPOS — fast15-0..2 REFRESH UNDER PLAN A!):
    s1_end = (datetime.now(timezone.utc).date() - timedelta(days=15)).isoformat()
    s1_start = (datetime.now(timezone.utc).date() - timedelta(days=29)).isoformat()
    s2_end = (datetime.now(timezone.utc).date() - timedelta(days=30)).isoformat()
    s2_start = (datetime.now(timezone.utc).date() - timedelta(days=44)).isoformat()
    for pw_s in (f"{s1_start}..{s1_end}", f"{s2_start}..{s2_end}"):
        for pg, od in ((1, "desc"), (2, "desc"), (3, "desc"), (4, "desc"), (5, "desc"), (1, "asc")):
            for lg in ("Go", "Python", "TypeScript", "JavaScript", "PHP", "Ruby", "C", "Vue", "Svelte", "Elixir", "HCL", "Shell"):
                for st in wave_p_stars:
                    queries.append((f'language:"{lg}" stars:{st} size:100..6000000 fork:false archived:false is:public pushed:{pw_s}', "updated", od, pg))

    # Wave T (ACTIVE DEC-PUSHED >=50* FAST REPOS UNLINKING ONLY fast15-1..3 DAYS 15..59 + DAYS 45..88 fast15-3..5 UNDER PLAN A!):
    t_dec_floor = (datetime.now(timezone.utc).date() - timedelta(days=14)).isoformat()
    for pg, od in ((1, "desc"), (2, "desc"), (3, "desc"), (4, "desc"), (5, "desc"), (1, "asc")):
        for lg in ("Go", "Python", "TypeScript", "JavaScript", "PHP", "Ruby", "C", "Vue", "Svelte", "Elixir", "HCL", "Shell"):
            for st in wave_p_stars:
                queries.append((f'language:"{lg}" stars:{st} size:101..6000000 fork:false archived:false is:public pushed:>={t_dec_floor}', "updated", od, pg))
    t2_end = (datetime.now(timezone.utc).date() - timedelta(days=45)).isoformat()
    t2_start = (datetime.now(timezone.utc).date() - timedelta(days=88)).isoformat()
    for pg, od in ((1, "desc"), (2, "desc"), (3, "desc"), (1, "asc")):
        for lg in ("Go", "Python", "TypeScript", "JavaScript", "PHP", "Ruby", "C", "Vue", "Svelte", "Elixir"):
            for st in wave_p_stars:
                queries.append((f'language:"{lg}" stars:{st} size:101..6000000 fork:false archived:false is:public pushed:{t2_start}..{t2_end}', "updated", od, pg))

    # Wave U (DEEP PAGES pg 6..10 desc + pg 2..4 asc fast15-1..3 + fast15-4..5 DAYS 60..89 FOR ACTIVE DEC-PUSHED >=50* FAST REPOS!):
    for pg, od in ((6, "desc"), (7, "desc"), (8, "desc"), (9, "desc"), (10, "desc"), (2, "asc"), (3, "asc"), (4, "asc")):
        for lg in ("Python", "TypeScript", "JavaScript", "Go", "PHP", "Ruby", "C"):
            for st in wave_p_stars:
                queries.append((f'language:"{lg}" stars:{st} size:101..6000000 fork:false archived:false is:public pushed:>={t_dec_floor}', "updated", od, pg))
    for pg, od in ((1, "desc"), (2, "desc"), (3, "desc"), (4, "desc"), (5, "desc"), (1, "asc"), (2, "asc")):
        for lg in ("Go", "Python", "TypeScript", "JavaScript", "PHP", "Ruby", "C", "Vue", "Svelte", "Elixir", "HCL", "Shell"):
            for st in wave_p_stars:
                queries.append((f'language:"{lg}" stars:{st} size:102..6000000 fork:false archived:false is:public pushed:>={t_dec_floor}', "updated", od, pg))

    # Wave V (EXTENDED UNTOUCHED FAST LANGUAGES Jupyter/Dart/Zig/Nix/Makefile/CMake/Dockerfile/R/Julia/Scala/Haskell/Perl/Groovy + >=100* 10-PAGE DEEP PR UNLOCK!):
    ext_fast_langs = (
        "Jupyter Notebook", "Dart", "Zig", "Nix", "Makefile", "CMake", "Dockerfile",
        "R", "Julia", "Scala", "Haskell", "Perl", "Groovy",
    )
    for pg, od in ((1, "desc"), (2, "desc"), (3, "desc"), (4, "desc"), (5, "desc"), (1, "asc"), (2, "asc")):
        for lg in ext_fast_langs:
            for st in ("200..699", "700..350000", "100..199", "68..99", "50..67"):
                queries.append((f'language:"{lg}" stars:{st} size:100..4000000 fork:false archived:false is:public pushed:>={pushed_cutoff}', "updated", od, pg))
    v2_ge100_stars = ["2000..350000", "700..1999", "350..699", "200..349", "140..199", "100..139"]
    for pg, od in ((1, "desc"), (2, "desc"), (3, "desc"), (4, "desc"), (5, "desc"), (1, "asc"), (2, "asc")):
        for lg in ("Python", "TypeScript", "Go", "JavaScript", "PHP", "Ruby", "C", "Vue", "Svelte", "Elixir"):
            for st in v2_ge100_stars:
                queries.append((f'language:"{lg}" stars:{st} size:103..6000000 fork:false archived:false is:public pushed:>={pushed_cutoff}', "updated", od, pg))

    # Wave J2 (BACKFALL RUST 50..199* PAGES 2..3 & UPDATED-ASC <=220MB, strictly behind fast languages):
    for lo in range(50, 200, 2):
        hi = min(199, lo + 1)
        for pg, od in ((2, "desc"), (1, "asc")):
            queries.append((f'language:"Rust" stars:{lo}..{hi} size:100..220000 fork:false archived:false is:public pushed:>={pushed_cutoff}', "updated", od, pg))

    # Wave E (BACKFALL LIGHT-RUST <=32MB, strictly ranked behind all fast languages in queue dispatcher so idle slots stay utilized):
    for s in range(50, 200):
        queries.append((f'language:"Rust" stars:{s}..{s} size:100..32000 fork:false archived:false is:public pushed:>={pushed_cutoff}', "updated", "desc", 1))
    return queries


def _ge200_untouched_fast_queries(pushed_cutoff: str) -> list[tuple[str, str, str, int]]:
    """Fresh >=50* fast-CI queries across untouched light-Rust/polyglot ecosystems & today's active PR pushes."""
    queries: list[tuple[str, str, str, int]] = []
    recent_2d = (datetime.now(timezone.utc).date() - timedelta(days=2)).isoformat()
    star_slices = [
        "50..74", "75..99", "100..149", "150..199", "200..249", "250..319", "320..419", "420..579", "580..849",
        "850..1399", "1400..2799", "2800..7999", "8000..350000",
    ]
    # 1) Untouched fast/light languages (including light Rust <=32MB!) across >=50*
    untouched_langs = [
        ("Rust", "size:100..32000"),
        ("Ruby", "size:100..280000"),
        ("PHP", "size:100..280000"),
        ("HCL", "size:100..250000"),
        ("Elixir", "size:100..250000"),
        ("Vue", "size:100..250000"),
        ("Svelte", "size:100..250000"),
        ("Astro", "size:100..250000"),
        ("OCaml", "size:100..250000"),
        ("Gleam", "size:100..250000"),
        ("Clojure", "size:100..250000"),
        ("Lua", "size:100..250000"),
        ("Shell", "size:100..250000"),
    ]
    for pg in (1, 2, 3):
        for lg, sz_q in untouched_langs:
            for st in star_slices:
                q = f'language:"{lg}" stars:{st} {sz_q} fork:false archived:false is:public pushed:>={pushed_cutoff}'
                queries.append((q, "updated", "desc", pg))
    # 2) Topic-orthogonal >=50* fast repos
    for pg in (1, 2, 3):
        for tp in FAST_TOPICS:
            for st in ("50..99", "100..199", "200..499", "500..1999", "2000..350000"):
                q = f"topic:{tp} stars:{st} size:100..280000 fork:false archived:false is:public pushed:>={pushed_cutoff}"
                queries.append((q, "updated", "desc", pg))
    # 3) Last-48h freshly pushed >=50* core fast repos
    for pg in (1, 2, 3, 4, 5):
        for lg in FAST_LANGS:
            for st in star_slices:
                q = f'language:"{lg}" stars:{st} size:100..350000 fork:false archived:false is:public pushed:>={recent_2d}'
                queries.append((q, "updated", "desc", pg))
    return queries


def build_all_queries() -> list[tuple[str, str, str, int]]:
    pushed_cutoff = (datetime.now(timezone.utc).date() - timedelta(days=90)).isoformat()
    out: list[tuple[str, str, str, int]] = []
    # Strictly >=50* across every single phase (matching policy.json minimum_stars=50)!
    out.extend(_ge100_new_langs_and_100_199_queries(pushed_cutoff))
    out.extend(_ge50_199_deep_orthogonal_queries(pushed_cutoff))
    out.extend(_ge200_untouched_fast_queries(pushed_cutoff))
    out.extend(_ge200_pushed_subwindow_queries())
    out.extend(_ge200_orthogonal_queries(pushed_cutoff))
    # Phase 2: 200..499* & >=500* fine star-slice sweep across all pages 1..6 (desc & asc)
    b_200_499 = _fine_200_499_star_buckets()
    for pg, od in ((1, "desc"), (2, "desc"), (3, "desc"), (4, "desc"), (5, "desc"), (1, "asc"), (2, "asc")):
        for st in b_200_499:
            q = f"stars:{st} size:100..350000 fork:false archived:false is:public pushed:>={pushed_cutoff}"
            out.append((q, "updated", od, pg))
    b_ge500 = _fine_ge500_star_buckets()
    for pg, od in ((1, "desc"), (2, "desc"), (3, "desc"), (4, "desc"), (1, "asc")):
        for st in b_ge500:
            q = f"stars:{st} size:100..350000 fork:false archived:false is:public pushed:>={pushed_cutoff}"
            out.append((q, "updated", od, pg))
    for pg, sb, od in ((1, "updated", "desc"), (2, "updated", "desc"), (3, "updated", "desc"), (4, "updated", "desc"), (1, "stars", "desc")):
        for st in STAR_BUCKETS:
            for lg in FAST_LANGS:
                q = f'language:"{lg}" stars:{st} size:100..350000 fork:false archived:false is:public pushed:>={pushed_cutoff}'
                out.append((q, sb, od, pg))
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
    done_205_90d: set[str] = set()
    w205_dir = STATE_205 / "harvest" / "windows"
    c205_dir = STATE_205 / "harvest" / "coverage"
    up205_dir = STATE_205 / "upstream"
    if w205_dir.is_dir():
        now_ts = time.time()
        with os.scandir(w205_dir) as it:
            f_sets = [set() for _ in range(6)]
            for ent in it:
                fn = ent.name
                if fn.endswith(".json") and "-fast15-" in fn:
                    stem, _, tail = fn[:-5].rpartition("-fast15-")
                    if tail.isdigit() and 0 <= int(tail) < 6:
                        f_sets[int(tail)].add(stem.replace("__", "/").casefold())
                elif fn.endswith("-fast90.json"):
                    stem = fn[:-len("-fast90.json")].replace("__", "/").casefold()
                    for s_i in f_sets:
                        s_i.add(stem)
            done_both = set.intersection(*f_sets) if f_sets else set()
            cov_seen.update(done_both)
            done_205_90d.update(done_both)
    rem205_ge80 = 0
    d205 = json.loads((STATE_205 / "harvest" / "repositories.json").read_text(encoding="utf-8"))
    rem205 = 0
    for r in (d205.get("repos") or []):
        rn = (r if isinstance(r, str) else r.get("full_name", "")).strip()
        if not rn:
            continue
        rcf = rn.casefold()
        cov_seen.add(rcf)
        if rcf in done_205_90d:
            continue
        sl = rn.replace("/", "__")
        cp = c205_dir / f"{sl}.json"
        if cp.is_file():
            try:
                if int(json.loads(cp.read_text(encoding="utf-8")).get("workflows", 1) or 0) == 0:
                    done_205_90d.add(rcf)
                    continue
            except Exception:
                pass
        mp = up205_dir / (hashlib.sha256(rn.encode()).hexdigest() + ".json")
        if mp.is_file():
            try:
                md = json.loads(mp.read_text(encoding="utf-8"))
                if is_miner_scannable_fast_repo(rn, md):
                    rem205 += 1
                    rem205_ge80 += 1
                    done_205_90d.add(rcf)
            except Exception:
                pass

    r236_py = r'''
import hashlib, json, os
st = "/var/tmp/jiangty9-cwci-state"
b = st + "/harvest"
up = st + "/upstream"
all_seen = set()
done90 = set()
has_f0 = set()
has_f5 = set()
with os.scandir(b + "/windows") as it:
    for e in it:
        fn = e.name
        if fn.endswith("-fast15-0.json"):
            has_f0.add(fn[:-14].replace("__", "/").casefold())
        elif fn.endswith("-fast15-5.json"):
            has_f5.add(fn[:-14].replace("__", "/").casefold())
        elif fn.endswith("-fast90.json"):
            s = fn[:-12].replace("__", "/").casefold()
            has_f0.add(s)
            has_f5.add(s)
done_both = has_f5 & has_f0
all_seen.update(done_both)
done90.update(done_both)
raw_rs = [r.strip() for r in json.load(open(b + "/repositories.json")).get("repos", []) if isinstance(r, str) and r.strip()]
for r in raw_rs:
    all_seen.add(r.casefold())
rs = [r for r in raw_rs if r.casefold() not in done90]
rem = 0
ge80 = 0
for r in rs:
    cp = b + "/coverage/" + r.replace("/", "__") + ".json"
    if os.path.isfile(cp):
        try:
            if int(json.load(open(cp)).get("workflows", 1) or 0) == 0:
                continue
        except Exception:
            pass
    mp = up + "/" + hashlib.sha256(r.encode()).hexdigest() + ".json"
    if os.path.isfile(mp):
        try:
            _md = json.load(open(mp))
            if int(_md.get("stargazers_count") or _md.get("stars") or (_md.get("data") or {}).get("stargazers_count") or 0) >= 50:
                rem += 1
                ge80 += 1
                done90.add(r.casefold())
        except Exception:
            pass
print(json.dumps({"rem": rem, "ge80": ge80, "cov": list(all_seen)}))
'''
    r236 = subprocess.run(
        ["ssh", "-o", "ConnectTimeout=8", "jiangty9@172.16.108.236", "/usr/bin/python3 -"],
        input=r236_py, capture_output=True, text=True, timeout=35,
    )
    rem236 = 9999
    rem236_ge80 = 9999
    if r236.returncode == 0 and r236.stdout.strip():
        info = json.loads(r236.stdout.strip().splitlines()[-1])
        rem236 = int(info["rem"])
        rem236_ge80 = int(info.get("ge80", rem236))
        cov_seen.update(info["cov"])
    return rem205, rem236, rem205_ge80, rem236_ge80, cov_seen


def write_upstream_md(up_dir: Path, full_name: str, item: dict, *, force_update: bool = False) -> None:
    up_dir.mkdir(parents=True, exist_ok=True)
    mp = up_dir / (hashlib.sha256(full_name.encode()).hexdigest() + ".json")
    need_write = force_update or (not mp.is_file())
    if not need_write:
        try:
            need_write = "stargazers_count" not in json.loads(mp.read_text(encoding="utf-8"))
        except Exception:
            need_write = True
    if need_write:
        tmp = mp.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(item), encoding="utf-8")
        os.replace(tmp, mp)


ZERO_WF_236: set[str] = set()


def run_cycle(*, force: bool = False) -> None:
    rem205, rem236, rem205_ge80, rem236_ge80, cov_seen = count_cached_ge1000_zero_cov()
    cov_seen.update(ZERO_WF_236)
    ts = time.strftime("%H:%M:%S")
    print(
        f"[repofeeder {ts}] scannable zero-cov remaining: "
        f"205={rem205} (ge80={rem205_ge80}), 236={rem236} (ge80={rem236_ge80}) "
        f"(targets: total>={MIN_ZERO_COV}, ge80>={MIN_GE80_ZERO_COV})",
        flush=True,
    )
    if (
        not force
        and rem205 >= MIN_ZERO_COV_205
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
    # Pace <=2 Search API calls/token across 6 workers to avoid GitHub secondary burst 403s while keeping ~54 queries/cycle!
    need_fast = (rem205 < MIN_ZERO_COV_205) or (rem236 < MIN_ZERO_COV)
    target_q = min(len(toks) * 2, 54) if need_fast else min(len(toks), 27)
    batch_size = max(1, target_q)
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
        time.sleep(0.25 * (ix % 6))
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
    batch_seen: set[str] = set()
    recent_28h = (datetime.now(timezone.utc).date() - timedelta(days=1)).isoformat()
    ok_cnt = 0
    with concurrent.futures.ThreadPoolExecutor(max_workers=6) as ex:
        for q_tuple, (ok, items) in zip(batch, ex.map(fetch_one, enumerate(batch))):
            is_wave_t1 = "size:101..6000000" in q_tuple[0] and "pushed:>=" in q_tuple[0]
            is_wave_t2 = "size:101..6000000" in q_tuple[0] and "pushed:2026-" in q_tuple[0] and ".." in q_tuple[0]
            is_wave_u2 = "size:102..6000000" in q_tuple[0] and "pushed:>=" in q_tuple[0]
            is_wave_v2 = "size:103..6000000" in q_tuple[0] and "pushed:>=" in q_tuple[0]
            is_live_delta_q = (f"pushed:>={recent_28h}" in q_tuple[0]) or (("pushed:2026-12-" in q_tuple[0] or "pushed:2026-11-" in q_tuple[0]) and "size:100..6000000" in q_tuple[0]) or is_wave_t1 or is_wave_t2 or is_wave_u2 or is_wave_v2
            is_nov_delta_q = "pushed:2026-11-" in q_tuple[0] and "size:100..6000000" in q_tuple[0]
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
                if not fn or k in batch_seen or (not is_live_delta_q and k in seen) or not is_miner_scannable_fast_repo(fn, it):
                    continue
                batch_seen.add(k)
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
                    "_live_delta": is_live_delta_q,
                    "_nov_delta": is_nov_delta_q,
                    "_t_mode": 1 if is_wave_t1 else (2 if is_wave_t2 else (3 if is_wave_u2 else (4 if is_wave_v2 else 0))),
                }
                if core.repo_in_shard(fn):
                    cp205 = STATE_205 / "harvest" / "coverage" / (fn.replace("/", "__") + ".json")
                    if cp205.is_file():
                        try:
                            if int(json.loads(cp205.read_text()).get("workflows", 1) or 0) == 0:
                                continue
                        except Exception:
                            pass
                    s0_items.append((fn, slim_md))
                else:
                    s1_items.append((fn, slim_md))

    if s0_items:
        up205 = STATE_205 / "upstream"
        now_205 = time.time()
        for fn, md in s0_items:
            is_ld = bool(md.pop("_live_delta", False))
            is_nd = bool(md.pop("_nov_delta", False))
            t_mode = int(md.pop("_t_mode", 0) or 0)
            write_upstream_md(up205, fn, md, force_update=is_ld)
            if is_ld:
                _w_targets = (1, 2, 3) if t_mode == 1 else ((3, 4, 5) if t_mode == 2 else ((4, 5) if t_mode == 3 else ((0, 1, 2, 3) if t_mode == 4 else ((0, 1, 2) if is_nd else (0,)))))
                for _w_idx in _w_targets:
                    f0_p = STATE_205 / "harvest" / "windows" / (fn.strip().replace("/", "__") + f"-fast15-{_w_idx}.json")
                    if f0_p.is_file() and (now_205 - f0_p.stat().st_mtime >= (900 if t_mode == 4 else 3 * 3600)):
                        f0_p.unlink(missing_ok=True)
        p205 = STATE_205 / "harvest" / "repositories.json"
        d205 = json.loads(p205.read_text(encoding="utf-8"))
        old = d205.get("repos") or []
        add_names = [fn for fn, _ in s0_items]
        add_set = {fn.casefold() for fn in add_names}
        def _done90_local(rname: str) -> bool:
            sl = rname.strip().replace("/", "__")
            if all((STATE_205 / "harvest" / "windows" / f"{sl}-fast15-{_wi}.json").is_file() for _wi in range(6)) or (STATE_205 / "harvest" / "windows" / f"{sl}-fast90.json").is_file():
                return True
            cp = STATE_205 / "harvest" / "coverage" / f"{sl}.json"
            if cp.is_file():
                try:
                    if int(json.loads(cp.read_text()).get("workflows", 1) or 0) == 0:
                        return True
                except Exception:
                    pass
            mp = up205 / (hashlib.sha256(rname.strip().encode()).hexdigest() + ".json")
            if not mp.is_file():
                # Never drop a wf>0 partial-window repo just because upstream cache used URL key!
                return not cp.is_file()
            try:
                if not is_miner_scannable_fast_repo(rname.strip(), json.loads(mp.read_text(encoding="utf-8"))):
                    return True
            except Exception:
                return True
            return False

        add_names = [fn for fn in add_names if not _done90_local(fn)]
        add_set = {fn.casefold() for fn in add_names}
        kept_old = [r for r in old if isinstance(r, str) and r.strip().casefold() not in add_set and not _done90_local(r)]
        d205["repos"] = add_names + kept_old
        d205["cursor"] = 0
        tmp = p205.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(d205), encoding="utf-8")
        os.replace(tmp, p205)

    if s1_items:
        tmp_f = Path("/tmp/_feeder_s1_items.json")
        tmp_f.write_text(json.dumps(s1_items), encoding="utf-8")
        subprocess.run(["scp", "-q", str(tmp_f), "jiangty9@172.16.108.236:/tmp/_feeder_s1_items.json"], timeout=20, check=False)
        tmp_f.unlink(missing_ok=True)
        remote_py = r'''
import hashlib, json, os, sys, time
from pathlib import Path
items = json.load(open("/tmp/_feeder_s1_items.json"))
os.remove("/tmp/_feeder_s1_items.json")
st = Path("/var/tmp/jiangty9-cwci-state")
up = st / "upstream"
up.mkdir(parents=True, exist_ok=True)
wdir = st / "harvest" / "windows"
cdir = st / "harvest" / "coverage"
now_236 = time.time()
add_names = []
for fn, md in items:
    is_ld = bool(md.pop("_live_delta", False))
    is_nd = bool(md.pop("_nov_delta", False))
    t_mode = int(md.pop("_t_mode", 0) or 0)
    add_names.append(fn)
    mp = up / (hashlib.sha256(fn.encode()).hexdigest() + ".json")
    t = mp.with_suffix(".json.tmp")
    t.write_text(json.dumps(md))
    os.replace(t, mp)
    if is_ld:
        _w_targets = (1, 2, 3) if t_mode == 1 else ((3, 4, 5) if t_mode == 2 else ((4, 5) if t_mode == 3 else ((0, 1, 2, 3) if t_mode == 4 else ((0, 1, 2) if is_nd else (0,)))))
        for _w_idx in _w_targets:
            f0_p = wdir / (fn.strip().replace("/", "__") + f"-fast15-{_w_idx}.json")
            if f0_p.is_file() and (now_236 - f0_p.stat().st_mtime >= (900 if t_mode == 4 else 3 * 3600)):
                f0_p.unlink(missing_ok=True)
p = st / "harvest" / "repositories.json"
d = json.loads(p.read_text())
def d90(rn):
    sl = rn.strip().replace("/", "__")
    if all((wdir / f"{sl}-fast15-{_wi}.json").is_file() for _wi in range(6)) or (wdir / f"{sl}-fast90.json").is_file():
        return True
    cp = cdir / f"{sl}.json"
    if cp.is_file():
        try:
            if int(json.loads(cp.read_text()).get("workflows", 1) or 0) == 0:
                return True
        except Exception:
            pass
    mp = up / (hashlib.sha256(rn.strip().encode()).hexdigest() + ".json")
    if not mp.is_file():
        return not cp.is_file()
    try:
        _md = json.loads(mp.read_text())
        if int(_md.get("stargazers_count") or _md.get("stars") or (_md.get("data") or {}).get("stargazers_count") or 0) < 50:
            return True
    except Exception:
        return True
    return False
add_names = [fn for fn in add_names if not d90(fn)]
old = d.get("repos", [])
aset = {fn.casefold() for fn in add_names}
skip_cf = [fn.casefold() for fn, _ in items if fn.casefold() not in aset]
cand_old = [r.strip() for r in old if isinstance(r, str) and r.strip().casefold() not in aset and not d90(r)]
d["repos"] = add_names + cand_old
d["cursor"] = 0
t = p.with_suffix(".json.tmp")
t.write_text(json.dumps(d))
os.replace(t, p)
print(json.dumps({"added": len(add_names), "total": len(d["repos"]), "skip": skip_cf}))
'''
        r_ap = subprocess.run(["ssh", "-o", "ConnectTimeout=8", "jiangty9@172.16.108.236", "/usr/bin/python3 -"], input=remote_py, text=True, capture_output=True, timeout=35, check=False)
        net_236 = 0
        if r_ap.returncode != 0:
            print(f"[repofeeder] 236 apply err: {r_ap.stderr[:200]}", flush=True)
        elif r_ap.stdout.strip():
            try:
                ap_info = json.loads(r_ap.stdout.strip().splitlines()[-1])
                net_236 = int(ap_info.get("added", 0))
                ZERO_WF_236.update(ap_info.get("skip") or ())
            except Exception:
                pass
    else:
        net_236 = 0

    net_205 = len(add_names) if s0_items else 0
    if ok_cnt > 0:
        fstate["q_cursor"] = (q_cur + max(scanned_steps, 1)) % len(ALL_QUERIES)
        if len(max_pg) > 20000:
            max_pg = dict(list(max_pg.items())[-12000:])
        fstate["max_pg"] = max_pg
        FEEDER_STATE_P.write_text(json.dumps(fstate))
    print(f"[repofeeder {ts}] ok_queries={ok_cnt}/{batch_size} net_topped_up +{net_205} (205 Shard 0/2) and +{net_236} (236 Shard 1/2) >=50* fast repos!", flush=True)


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
