"""Rank materialized commit pairs for fixed-image work using actual job evidence."""
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path
import re
from collect import ROOT,load,save

OUT=ROOT/'current-review'
SOURCE_SUFFIXES = set("py pyi go rs java scala kt kts groovy php rb ts tsx js jsx mjs cjs mts cts cs cpp cc cxx hpp c h jl ml mli ex exs sh bash ps1 swift m mm clj cljs lua r dart hs sql pl pm fs fsx vb gradle cmake".split())
BUILD_NAMES = {'makefile','gnumakefile','cmakelists.txt','rakefile','build','meson.build'}


CONTRACT=re.compile(r'nullab|non.?null|type.?inference|type.?narrow|incompatib|inheritance|discriminator|serializ|deserializ|overload|dependency resolution|dependency conflict|generics?|type.?mismatch|optional (package|dependency)|cannot be assigned|expected.*got|return type',re.I)
EXTERNAL=re.compile(r'codecov|comment on|publish to|upload to|deploy|push image|approve|sign in|authenticate|create release',re.I)
def analyze(row):
    task=ROOT/'tasks'/row['id']; t=load(task/'task.json')
    diff=(task/'developer-fix.patch').read_text(errors='replace')
    from repair_difficulty import lacks_project_code
    files = t.get('developer_patch', {}).get('changed_files') or [
        line[6:] for line in diff.splitlines() if line.startswith('+++ b/')]
    possible = [path for path in files if not lacks_project_code([path])]
    source = [path for path in possible if Path(path).suffix.lower()[1:] in SOURCE_SUFFIXES
              or Path(path).name.lower() in BUILD_NAMES]
    if not source and possible:
        # Preserve unfamiliar formats and extensionless scripts for use-based review.
        return dict(id=row['id'],repository=row['repository'],fault=row['fault'],success=row['success'],
                    files=files,program_files=[],stage='code_path_review',priority=0,historical_log_count=0)

    if not source:return None
    checks=[];targets=set(row.get('historical_targets',[]))
    for r in t['workflow_runs']:
        if r['phase']!='fault' or r['workflow'] not in targets:continue
        failures=[]
        for job in r.get('jobs',[]):
            if job.get('conclusion')!='failure':continue
            steps=[s['name'] for s in job.get('steps',[]) if s.get('conclusion')=='failure']
            failures.append(dict(name=job['name'],labels=job.get('labels',[]),steps=steps))
        checks.append(dict(workflow=r['workflow'],run=r['id'],failed_jobs=failures))
    if len({c['workflow'] for c in checks})<2:return None
    nonlinux=[(c['workflow'],j['name']) for c in checks for j in c['failed_jobs'] if re.search(r'macos|windows|self-hosted',' '.join(j['labels']),re.I)]
    external=[(c['workflow'],j['name']) for c in checks for j in c['failed_jobs'] if j['steps'] and all(EXTERNAL.search(s) for s in j['steps'])]
    evid=[z for z in t.get('failure_classification') or [] if isinstance(z,dict) and z.get('evidence') and z.get('source_file') and (task/z['source_file']).is_file()]
    signals=[z for z in evid if CONTRACT.search(z['evidence'])]
    title=t['repository'].get('title') or ''
    score=4*bool(signals)+2*bool(CONTRACT.search(title))+min(3,len(source))+min(4,len(targets))
    return dict(id=row['id'],repository=row['repository'],title=title,fault=row['fault'],success=row['success'],files=files,program_files=source,
                target_workflows=checks,failed_nonlinux=nonlinux,external_failed_steps=external,
                historical_log_count=len(evid),possible_contract_diagnostics=signals[:6],priority=score,
                stage='scope_review' if nonlinux or external else 'candidate_for_image_preflight')
def main():
    rows=[r for r in load(OUT/'archive-review.json') if r['status'] in ('evidence_review','dependency_review')]
    with ThreadPoolExecutor(12) as workers: ranked=[r for r in workers.map(analyze,rows) if r]
    ranked.sort(key=lambda x:(x['stage']=='candidate_for_image_preflight',x['priority'],x['historical_log_count']),reverse=True)
    save(OUT/'difficulty-shortlist.json',ranked)
    print(dict(Counter(r['stage'] for r in ranked)))
if __name__=='__main__':main()
