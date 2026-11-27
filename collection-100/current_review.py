"""Screen archived candidates without modifying historical admission or raw evidence."""
import json
import re
import subprocess
from collections import Counter, defaultdict
from datetime import date, timedelta
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor

import yaml
from collect import ROOT, load, save
from audit_patch_scope import is_workflow_path
from repair_difficulty import lacks_project_code, simple_patch, patch_size

OUT = ROOT / 'current-review'
decisions_file = OUT/'difficulty-decisions.json'
DECISIONS_BY_PAIR = {(d['fault'],d['success']):d for d in load(decisions_file)} if decisions_file.exists() else {}
HISTORY = ROOT.parent / 'HISTORICAL_TASKS.md'
OLD = load(ROOT / 'recent-90d/quick-search/minimum-patch-batch.json')
LEGACY = {row['id']:row for row in OLD}
LEGACY_BY_S = defaultdict(list)
for row in OLD:
    LEGACY_BY_S[row['repair']].append(row['id'])
TABLE = [line.split('|') for line in HISTORY.read_text().splitlines() if line.startswith('| [')][:len(OLD)]
MECHANICAL = re.compile('未使用变量触发|相同的未使用变量|JSON 语法|JSON 属性|JSON 字符串|JSON 数组|多余逗号|逗号位置|缺少结束引号|UTF-8 BOM|Javadoc 引用|JSDoc 引用|Javadoc 的说明行过长|缺少指向方法|缺少入链|缺少机构映射|可从元数据推断|缺少主要路线区块|必需区块|编号字段|Mermaid|参考来源|元数据.*过期|词表|规范化|格式、拼写|拼写.*格式|Markdown.*格式|Markdown 规则|相同的 arXiv|缺少规定的内容结构|机构映射缺少')
NONVALIDATION = re.compile(r'\b(releases?|deploy(?:ments?|s)?|docker|dependabot)\b|\b(?:update[sd]? (?:the )?(?:docs?|documentation)|(?:docs?|documentation) updates?)\b')
CONSTRAINT = re.compile(r'optional|nullable|type.?assert|typing|driver|inherit|discriminat|propagat|compatib|schema evolution|dependency|dependencies|resolver|type inference|version constraint|protocol|generics?|serialization', re.I)
def reason_for(row):
    for a in TABLE:
        label=a[1]
        if row['fault'][:8] in label or (row.get('pr') and ']('+row['pr']+')' in label and sum(1 for b in TABLE if ']('+row['pr']+')' in b[1])==1):
            return a[4].strip()
    return ''

def patch_paths(patch):
    paths = set()
    # Reverse numstat also reports the source of a rename.
    for direction in ([], ['--reverse']):
        raw = subprocess.check_output(['git', 'apply', '--numstat', '-z', *direction, patch.resolve()],
                                      cwd='/', stderr=subprocess.PIPE)
        paths.update(Path(row.split(b'\t', 2)[2].decode(errors='surrogateescape')).as_posix()
                     for row in raw.split(b'\0') if row)
    return paths

def aggregate_only(config):
    """An aggregator's own failure reports another check; its success is still required at repair."""
    jobs=config.get('jobs') or {}
    if not jobs:return False
    actions={'upsidr/merge-gatekeeper','wechuli/allcheckspassed'}
    for job in jobs.values():
        if not isinstance(job,dict) or 'uses' in job or not job.get('steps'):return False
        for step in job['steps']:
            if not isinstance(step,dict) or 'run' in step or str(step.get('uses','')).partition('@')[0].lower() not in actions:return False
    return True

def workflow_name(folder, t, side, path):
    relative=t.get('workflows',{}).get(side,{}).get(path)
    if not isinstance(relative,str):return None
    try:
        config=yaml.load((folder/relative).read_bytes(),Loader=yaml.CBaseLoader)
        return (str(config.get('name') or Path(path).stem),aggregate_only(config))
    except (OSError,AttributeError,yaml.YAMLError):return None

def screen(path):
    t=load(path); fol=path.parent; key=fol.name
    c=t.get('commits',{}); repo=t.get('repository',{}); patch=fol/'developer-fix.patch'
    result=dict(id=key,repository=repo.get('repo'),fault=c.get('fault'),success=c.get('repair'),legacy=key in LEGACY)
    def finish(status,why):
        result.update(status=status,reason=why);return result
    from replay_timing import timeout_exclusion
    exclusion = timeout_exclusion(fol, c)
    if exclusion:
        return finish(exclusion['status'], exclusion['reason'])
    progress_path = fol/'minimum'/'progress.json'
    if progress_path.is_file():
        progress = load(progress_path)
        if (progress.get('status') in ('excluded_no_code', 'pending_code_review')
                and progress.get('test_code_eligible') is True
                and progress.get('stage') in ('developer', 'code_search')
                and (progress.get('fault'), progress.get('repair')) == (c.get('fault'), c.get('repair'))):
            return finish(progress['status'], 'project-code review at '+progress['stage']+' stage')
    if not patch.exists() or not result['success']:return finish('missing_evidence','commit or diff unavailable')
    diff=patch.read_text(errors='replace'); files=re.findall(r'^diff --git ',diff,re.M)
    size=patch_size(diff);result.update(file_count=len(files),changed_lines_upper_bound=size)
    try:
        paths = patch_paths(patch)
        workflows = sorted(p for p in paths if is_workflow_path(p))
    except subprocess.CalledProcessError:
        return finish('missing_evidence','Git could not read patch paths')
    if workflows:return finish('excluded_workflow_change', ', '.join(workflows))
    if lacks_project_code(paths):return finish('excluded_no_code', ', '.join(sorted(paths)))
    reviewed=DECISIONS_BY_PAIR.get((result['fault'],result['success']))
    if reviewed:
        result['difficulty_evidence']=reviewed['reference']
        if reviewed['decision'] != 'difficulty_reviewed':
            return finish(reviewed['decision'],reviewed['reason'])
        result['difficulty']=reviewed['difficulty']
    reason=reason_for(LEGACY[key]) if key in LEGACY else ''
    result['historical_diagnosis']=reason
    if cheap_reason := simple_patch(diff):return finish('excluded_simple',cheap_reason)
    manual={'35b86f8':'dry-system branch and receiver are the only two executable edits; other changes are Ruby comments','880d402':'catalog entry name and indentation only','e5df7ad':'README dates and translation reference hashes only','af0fac4':'remove duplicate maven-gpg-plugin stanza identified verbatim by Maven','19692a1':'update page dates and wiki links/sections specified by the validator'}
    if key in LEGACY and result['fault'][:7] in manual:return finish('excluded_simple',manual[result['fault'][:7]])
    if not files:return finish('missing_evidence','no file headers')
    if len(files)>15:return finish('excluded_scope','more than 15 changed files')
    if size<=2 and size>0 and 'GIT binary patch' not in diff and 'Binary files' not in diff and not re.search('^(?:new|old) mode|^rename ',diff,re.M):
        return finish('excluded_simple','developer diff changes at most two nonblank lines')
    if re.search(r'(?:^|/)schemastore-(?:6305|6451)$',key.replace('__','/'),re.I) or MECHANICAL.search(reason):
        return finish('excluded_simple','isolated formatting, syntax, documentation or metadata correction: '+reason)
    if (repo.get('stars') or 0)<=100:return finish('missing_evidence' if not repo.get('stars') else 'excluded_scope','repository star threshold')
    from replay_scope import all_jobs_allow_failure, exclusions, excluded as exempt
    optional = [u for u in exclusions(fol, c) if u.get('kind') == 'allowed_failure']
    for w in t.get('workflows',{}).get('fault',{}):
        try:
            configs = [yaml.load((fol/t['workflows'][side][w]).read_bytes(), Loader=yaml.CBaseLoader)
                       for side in ('fault','repair')]
        except (KeyError,OSError,TypeError,yaml.YAMLError):
            continue
        if all(all_jobs_allow_failure(config) for config in configs):
            optional.append(dict(workflow=w))
    runs=t.get('workflow_runs') or []; by=defaultdict(lambda:defaultdict(list))
    for r in runs: by[r['workflow']][r['phase']].append(r)
    target=[]; excluded={}; uncertain=[]
    cutoff=date.today()-timedelta(days=90)
    for w,sides in by.items():
        if exempt(optional, w):
            excluded[w] = 'allowed_failure'
            continue
        if not any(x.get('conclusion')=='failure' for x in sides['fault']):continue
        names=[workflow_name(fol,t,side,w) for side in ('fault','repair')]
        if not all(names): uncertain.append(w);continue
        if any(is_aggregate for _,is_aggregate in names):
            excluded[w]={'names':[name for name,_ in names],'reason':'status aggregation; no project validation steps'};continue
        names=[name for name,_ in names]
        if any(NONVALIDATION.search(re.sub(r'[^a-z0-9]+',' ',n.lower())) for n in names):
            excluded[w]=names;continue
        def valid(side,state):
            rs=sides[side]
            if not rs or any(x.get('head_sha')!=c.get(side) or x.get('conclusion')!=state for x in rs):return False
            for run in rs:
                for job in run.get('jobs') or []:
                    if job.get('conclusion')!=state:continue
                    for step in job.get('steps') or []:
                        dt=(step.get('started_at') or '')[:10]
                        if exempt(optional,w,job.get('name'),step.get('name')):continue
                        if step.get('conclusion')==state and dt and cutoff.isoformat()<=dt<=date.today().isoformat():
                            return True
            return False
        if valid('fault','failure') and valid('repair','success'):target.append(w)
        else:uncertain.append(w)
    result.update(historical_targets=sorted(target),name_exclusions=excluded,unconfirmed_workflows=uncertain)
    if len(target)<2:return finish('missing_evidence' if uncertain or len(by)<2 else 'excluded_scope','fewer than two confirmed retained historical workflow failures')
    if re.search('^new file mode ',diff,re.M):return finish('hold_new_files','full developer patch adds a path; check whether existing-file-only repair is possible')
    if re.search(r'^(?:deleted file mode|rename from) ',diff,re.M):result['path_review_required']=True
    ground_file = fol/'ground-truth.json'
    if ground_file.is_file():
        from commit_pairs import regression_controls
        ground = load(ground_file)
        if (ground.get('fault'), ground.get('repair')) == (c.get('fault'), c.get('repair')):
            inventory = ground.get('repository_runs') or ground.get('all_pr_runs', {})
            histories = {}
            for side in ('fault', 'repair'):
                history = defaultdict(list)
                for run in inventory.get(side, []):
                    if not exempt(optional,run['path']):
                        history[run['path']].append(run)
                histories[side] = history
            pending, gaps = regression_controls(histories['fault'], histories['repair'])
            result['pending_local_controls'] = sorted(pending)
            result['repository_workflow_gaps'] = gaps
            if any(state == 'failure' for state in gaps.values()):
                return finish('excluded_repair_failure','repository workflow failed on repair commit')
            if gaps:
                return finish('missing_evidence','incomplete or conflicting repair workflow results')
    clues=sorted({m.group().lower() for m in CONSTRAINT.finditer(str(repo.get('title',''))+' '+reason)})
    result['constraint_clues']=clues
    if key=='doctrine__DoctrineBundle-2350':return finish('dependency_review','optional ORM fixture and DBAL-only consumer; four offline ablations')
    if key=='larastan__larastan-2626':return finish('dependency_review','Redis driver stubs and downstream type assertions')
    return finish('evidence_review','historical targets only; complexity, nearest ancestor, replay and scope require review')

def main():
    with ThreadPoolExecutor(8) as workers: rows=list(workers.map(screen,sorted((ROOT/'tasks').glob('*/task.json'))))
    simple = {(row['fault'], row['success']): row for row in rows if row['status'] in ('excluded_simple', 'excluded_no_code')}
    for row in rows:
        evidence = simple.get((row['fault'], row['success']))
        if evidence and row['status'] in ('dependency_review','evidence_review'):
            row.update(status=evidence['status'], reason=evidence['reason'], duplicate_source=evidence['id'])
    assert set(LEGACY)<=set(r['id'] for r in rows)
    save(OUT/'archive-review.json',rows)
    save(OUT/'legacy-review.json',[dict(r,other_old_pairs_for_success=[i for i in LEGACY_BY_S[r['success']] if i!=r['id']]) for r in rows if r['legacy']])
    queues=defaultdict(list)
    for r in rows:
        if r['status'] in ('dependency_review','evidence_review'):
            queues[r['fault'], r['success']].append(r)
    ranked=sorted(queues.values(),key=lambda g:max((r['status']=='dependency_review',bool(r['constraint_clues']),len(r['historical_targets'])) for r in g),reverse=True)
    save(OUT/'success-review-queue.json',[{'success':g[0]['success'],'fault':g[0]['fault'],'alternatives':g} for g in ranked])
    print(json.dumps({'archive':len(rows),'old':dict(Counter(r['status'] for r in rows if r['legacy'])),'candidate_pairs_in_queue':len(ranked)},ensure_ascii=False))
if __name__=='__main__':
    main()
    from current_report import refresh
    refresh()
    from current_skill_audit import audit
    audit()
