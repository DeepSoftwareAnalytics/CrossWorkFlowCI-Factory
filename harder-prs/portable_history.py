"""Collect merged PR transitions including real linters and format gates on separate workflow files."""
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
import json,re,sys
import discover
from audit import audit

original=discover.CACHE
discover.CACHE=original/'portable-history'
discover.CACHE.mkdir(exist_ok=True)
discover.EXCLUDE=re.compile(r'codeql|zizmor|trufflehog|dependenc(y|ies) review|auto.?merge|upload coverage|label|pr.?title|stale|ossf|scorecard|license|security scan|secret scan|sign.?off|changelog|triage|deploy|publish|codecov|copilot|spell|reviewdog|release drafter',re.I)
def run(repo):
    folder=discover.CACHE/repo.replace('/','__')
    folder.mkdir(exist_ok=True)
    for prior in (original/folder.name).glob('*.json.gz'):
        target=folder/prior.name
        if not target.exists():target.symlink_to(prior)
    discover.fetch(repo,int(sys.argv[1]))
    f=discover.CACHE/repo.replace('/','__')/'hits.json'
    if not f.exists():return
    groups={}
    for hit in json.loads(f.read_text()):
        groups.setdefault(hit['pr'],[]).append(hit)
    for pr,candidates in groups.items():
        name=repo.replace('/','__')+'-'+pr.rsplit('/',1)[1]+'.json'
        if not (discover.ROOT/'historical-evidence'/name).exists():
            audit(candidates)
if __name__=='__main__':
    with ThreadPoolExecutor(5) as pool:list(pool.map(run,sys.argv[2:]))
