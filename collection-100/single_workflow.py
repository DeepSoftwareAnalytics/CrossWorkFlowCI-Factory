"""Identify single-workflow leads and verify their difficulty and regression evidence."""
import hashlib
from pathlib import Path
from collect import ROOT, load


def single_leads(repo, meta, pr, checks):
    """A prior failed attempt is a difficulty lead; human review determines the final label."""
    commits = {x['commit']['oid']: x['commit'] for x in pr['commits']['nodes']}
    states = {sha: checks(c) for sha,c in commits.items()}
    for fix, c in commits.items():
        parents=c['parents']['nodes']
        if len(parents)!=1 or parents[0]['oid'] not in commits:continue
        fault=parents[0]['oid']
        reds=[k for k,r in states[fault].items() if r['verdict']=='FAILURE']
        if len(reds)!=1:continue
        w=reds[0]
        if states[fix].get(w,{}).get('verdict')!='SUCCESS':continue
        earlier=commits[fault]['parents']['nodes']
        repeated=len(earlier)==1 and states.get(earlier[0]['oid'],{}).get(w,{}).get('verdict')=='FAILURE'
        if not repeated and (pr.get('changedFiles') or 0)<2:continue
        yield dict(repo=repo,pr=pr['url'],title=pr['title'],merged_at=pr['mergedAt'],
                   stars=meta['stargazerCount'],language=(meta.get('primaryLanguage') or {}).get('name'),
                   type='single_candidate',parent=fault,child=fix,before=[states[fault][w]],
                   after=[states[fix][w]],message=c['messageHeadline'],later_green=None,
                   difficulty_lead='persistent failure across revisions' if repeated else 'changes across files; difficulty unreviewed')


def single_verified(folder, ground, patch, expected, failures):
    """Bind a reviewed scope and every retained step to repeatable offline job logs."""
    path=folder/'single-workflow-review.json'
    if not path.is_file():return False
    d=load(path)
    if not (d.get('difficulty')=='high' and d.get('reviewer') and d.get('difficulty_reason')
            and d.get('original_diagnostic_confirmed') is True and d.get('scope_reviewed') is True
            and d.get('fault')==ground['fault'] and d.get('repair')==ground['repair']
            and d.get('patch_sha256')==patch and len(failures)==1):return False
    def valid(ref):
        if not isinstance(ref,dict):return False
        file=(folder/ref.get('file','')).resolve()
        return file.is_relative_to(ROOT.parent.resolve()) and file.is_file() and file.stat().st_size>0 and hashlib.sha256(file.read_bytes()).hexdigest()==ref.get('sha256')
    if not valid(d.get('difficulty_evidence')) or not valid(d.get('scope')):return False
    scope=load((folder/d['scope']['file']).resolve())
    if scope.get('fault')!=ground['fault'] or set(scope.get('workflows',{}))!=set(expected):return False
    saw_failure=set()
    if set(d.get('workflows',{}))!=set(expected):return False
    for w,names in expected.items():
        jobs=d['workflows'][w]; plans=scope['workflows'][w]
        if set(jobs)!=set(names) or set(plans)!=set(names):return False
        for name,pair in jobs.items():
            steps=plans[name]
            if not steps or any(s not in ('success','failure','not_reached') for s in steps.values()):return False
            baseline='failure' if 'failure' in steps.values() else 'success'
            if baseline=='failure':saw_failure.add(w)
            if baseline=='success' and 'not_reached' in steps.values():return False
            for side in ('fault','patched'):
                trials=pair.get(side,[])
                if len(trials)<3:return False
                ids=set()
                for trial in trials:
                    if not valid(trial.get('receipt')) or not valid(trial.get('log')):return False
                    rec=load((folder/trial['receipt']['file']).resolve())
                    expected_steps=steps if side=='fault' else dict.fromkeys(steps,'success')
                    if not (rec.get('network')=='none' and rec.get('scope_sha256')==d['scope']['sha256']
                            and rec.get('base_checkout')==scope.get('base_checkout') and scope.get('base_checkout')
                            and rec.get('environment')==scope.get('environment') and scope.get('environment')
                            and rec.get('side')==side and rec.get('workflow')==w and rec.get('job')==name
                            and rec.get('patch_sha256')==(patch if side=='patched' else None)
                            and rec.get('log_sha256')==trial['log']['sha256'] and rec.get('steps')==expected_steps
                            and rec.get('outcome')==(baseline if side=='fault' else 'success')
                            and rec.get('execution_id')):return False
                    ids.add(rec['execution_id'])
                if len(ids)!=len(trials):return False
    return saw_failure==set(failures)
