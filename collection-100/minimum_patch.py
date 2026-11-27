"""Prove minimum-cardinality developer-edit subsets using a frozen replay oracle."""
import argparse
from collections import defaultdict
from difflib import SequenceMatcher
import hashlib
from itertools import combinations
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from tempfile import TemporaryDirectory
from collect import ROOT, load, save

BENCH=ROOT.parent/'benchmark'
sys.path.insert(0,str(BENCH))
from replay import execute

def sha(data):
    return hashlib.sha256(data).hexdigest()

def git(source,*args,**kwargs):
    return subprocess.check_output(['git','-C',str(source),*args],**kwargs)

def edits(before,after):
    """Use Git's line alignment, then separate indent, word and punctuation edits on paired lines."""
    a=before.splitlines(keepends=True); b=after.splitlines(keepends=True)
    offset=[0]
    for line in a:
        offset.append(offset[-1]+len(line))
    out=[]
    for op,i,j,k,l in SequenceMatcher(None,a,b,autojunk=True).get_opcodes():
        if op=='equal':
            continue
        if j-i!=l-k:
            out.append((offset[i],offset[j],b''.join(b[k:l])))
            continue
        for n,m in zip(range(i,j),range(k,l)):
            left=re.findall(rb'\s+|\w+|[^\w\s]',a[n])
            right=re.findall(rb'\s+|\w+|[^\w\s]',b[m])
            cursor=offset[n]
            for tag,u,v,x,y in SequenceMatcher(None,left,right,autojunk=False).get_opcodes():
                end=cursor+sum(map(len,left[u:v]))
                if tag!='equal':
                    out.append((cursor,end,b''.join(right[x:y])))
                cursor=end
    return out

def minimum(task_id,limit,work_budget,source=None):
    from developer_batch import OUT, batch_for_minimum, digest
    from pr_scope import MAX_CHANGED_FILES
    from patch_applicability import record as check_applicability
    from repair_difficulty import lacks_project_code, simple_patch
    cohort=batch_for_minimum(task_id)
    entry=next(e for e in cohort if e['id']==task_id)
    folder=ROOT/'tasks'/task_id
    task=load(folder/'task.json')
    truth=load(folder/'ground-truth.json')
    changed_paths=task['developer_patch']['changed_files']
    if not 1<=len(changed_paths)<=MAX_CHANGED_FILES:
        raise ValueError('Commit pair must change between 1 and 15 files')
    review=load(OUT/'full-gt-review.json').get(task_id,{})
    if (review.get('status')!='verified' or review.get('material_gaps')
            or (review.get('fault'),review.get('repair'),review.get('patch_sha256'))!=
               (entry['fault'],entry['repair'],entry['patch_sha256'])
            or set(review.get('verified_workflows',[]))!=set(entry['workflows'])
            or digest(ROOT.parent/entry['evidence'])!=entry['evidence_sha256']):
        raise ValueError('Validated developer replay missing or different from frozen cohort')
    registry={t['id']:t for t in load(BENCH/'verified.json')}
    schema=task_id in registry
    if schema:
        spec=registry[task_id]
    else:
        admission_file=folder/'admission.json'
        if not admission_file.exists() or not (folder/'score.py').exists():
            raise ValueError('No calibrated replay adapter for this task yet')
        admission=load(admission_file)
        if task['repository']['repo'] not in {'apache/camel','larastan/larastan'}:
            raise ValueError('Unsupported scorer verdict format')
        if (admission['fault'],admission['repair'],admission['patch_sha256'])!=(truth['fault'],truth['repair'],task['developer_patch']['sha256']):
            raise ValueError('Admission provenance mismatch')
        developer_score=load(ROOT.parent/entry['evidence'])
        outcomes=developer_score.get('workflows',{}) if isinstance(developer_score,dict) else {}
        if any(outcomes.get(w)!='passed' for w in entry['workflows']):
            raise ValueError('Developer score does not cover the retained workflows')
        spec=dict(id=task_id,repo=task['repository']['repo'],bad=truth['fault'],fix=truth['repair'],
                  workflows=[Path(w).stem for w in entry['workflows']])
        source=source or ROOT.parent/'harder-prs/sources'/spec['repo'].replace('/','__')
    if (spec['bad'],spec['fix'])!=(truth['fault'],truth['repair']):
        raise ValueError('Replay adapter commit mismatch')
    if schema and {Path(p).stem for p in truth['states']['repair']}!=set(spec['workflows']):
        raise ValueError('Replay adapter workflow scope mismatch')
    source=source or BENCH/'sources'/spec['repo'].replace('/','__')
    work=folder/'minimum';work.mkdir(exist_ok=True)
    developer=(folder/'developer-fix.patch').read_bytes()
    if sha(developer) != entry['patch_sha256']:
        raise ValueError('Developer patch digest differs from reviewed reference')
    if lacks_project_code(changed_paths):
        save(work/'progress.json', dict(test_code_eligible=True,status='excluded_no_code', stage='developer', fault=spec['bad'],
             repair=spec['fix'], developer_sha256=sha(developer), paths=changed_paths))
        return
    if reason := simple_patch(developer.decode(errors='replace')):
        save(work/'progress.json',dict(status='excluded_simple',reason=reason))
        return
    changed=git(source,'diff','--name-status','--no-renames','-z',spec['bad'],spec['fix']).split(b'\0')[:-1]
    if len(changed)%2 or len(changed)//2!=len(changed_paths) or {name.decode() for name in changed[1::2]}!=set(changed_paths):
        raise ValueError('Git changed paths differ from frozen commit pair')
    if not {Path(w).stem for w in entry['workflows']}<=set(spec['workflows']):
        raise ValueError('Scorer omits a retained workflow')
    atoms=[]; files={}
    with TemporaryDirectory() as tmp:
        env=dict(os.environ,GIT_INDEX_FILE=tmp+'/index',GIT_OBJECT_DIRECTORY=tmp+'/objects',
                 GIT_ALTERNATE_OBJECT_DIRECTORIES=git(source,'rev-parse','--path-format=absolute','--git-path','objects').decode().strip())
        Path(env['GIT_OBJECT_DIRECTORY']).mkdir()
        git(source,'read-tree',spec['bad'],env=env)
        git(source,'apply','--cached','-',input=developer,env=env)
        if git(source,'write-tree',env=env).strip()!=git(source,'rev-parse',spec['fix']+'^{tree}').strip():
            raise ValueError('Archived diff does not reconstruct the repair tree')
        for status,name in zip(changed[::2],changed[1::2]):
            path=name.decode()
            if status!=b'M' or not re.fullmatch(r'[A-Za-z0-9_./-]+',path):
                raise ValueError('Needs manual change decomposition')
            a,b=[git(source,'show',rev+':'+path) for rev in (spec['bad'],spec['fix'])]
            modes=[git(source,'ls-tree',rev,'--',path).split()[0] for rev in (spec['bad'],spec['fix'])]
            if modes[0]!=modes[1] or modes[0] not in (b'100644',b'100755') or b'\0' in a+b:
                raise ValueError('Non-text or mode changes require manual decomposition')
            files[path]=a
            es=edits(a,b)
            restored=a
            for start,end,new in reversed(es):
                restored=restored[:start]+new+restored[end:]
            assert restored==b
            atoms.extend((path,*e) for e in es)
        provenance=dict(task=task_id,fault=spec['bad'],repair=spec['fix'],developer_sha256=sha(developer),
                        workflows=sorted(entry['workflows']),unit='token edits on paired lines; unpaired blocks are atomic',
                        changes=[dict(file=p,start=a,end=b,replacement_sha256=sha(v)) for p,a,b,v in atoms])
        if not atoms or len(atoms)>limit:
            save(work/'progress.json',dict(provenance,status='deferred_edit_count',edit_count=len(atoms)))
            return
        options=[]
        for size in range(1,len(atoms)+1):
            for ids in combinations(range(len(atoms)),size):
                selected=defaultdict(list)
                for i in ids:
                    path,a,b,v=atoms[i];selected[path].append((a,b,v))
                patch=b''
                for path,group in selected.items():
                    raw=files[path]
                    for a,b,v in reversed(group):
                        raw=raw[:a]+v+raw[b:]
                    left=Path(tmp)/'left';right=Path(tmp)/'right'
                    left.write_bytes(files[path]);right.write_bytes(raw)
                    diff=subprocess.run(['diff','-u','--label','a/'+path,'--label','b/'+path,left,right],capture_output=True)
                    if diff.returncode!=1:raise ValueError('Unable to form nonempty subset')
                    patch+=('diff --git a/'+path+' b/'+path+'\n').encode()+diff.stdout
                d=work/sha(patch);d.mkdir(exist_ok=True)
                (d/'candidate.patch').write_bytes(patch)
                options.append((ids,d))
    # The archived empty-patch baseline must reproduce a real failure in the same local runner.
    baselines=[load(BENCH/'calibration'/task_id/f'bad-{wf}-1.json') for wf in spec['workflows']] if schema else []
    if schema and (not all(b['matched'] for b in baselines) or not any(b['outcome']=='failure' for b in baselines)):
        raise ValueError('Missing local negative control')
    if not schema:
        baselines=[dict(file='admission.json',sha256=sha((folder/'admission.json').read_bytes()))]
    alternatives = []
    unproved_code = []
    tries=0; failed=[]; inconclusive=[]
    for ids,d in options:
        # A passing strict subset already fixes the task without any of these additional edits.
        if any(set(alt['edits']).issubset(ids) for alt in alternatives):
            continue
        applicability=check_applicability(source,spec['bad'],d/'candidate.patch',d/'applicability.json')
        if applicability['status']=='inapplicable':
            failed.append(dict(edits=ids,exclusion='inapplicable',result=str((d/'applicability.json').relative_to(folder)),patch_sha256=d.name))
            continue
        if applicability['status']!='applicable':
            inconclusive.append(dict(edits=ids, result=str((d/'applicability.json').relative_to(folder))))
            continue
        evidence={}
        fast_result=d/'formatter.json'
        if fast_result.exists():
            fast=load(fast_result)
            from replay import PLATFORM_IMAGE
            if (fast['task'],fast['fault'],fast['patch_sha256'],fast['image'])!=(task_id,spec['bad'],d.name,PLATFORM_IMAGE):
                raise ValueError('Precheck provenance mismatch')
            if fast['outcome']=='format_failure':
                failed.append(dict(edits=ids,workflow='pre-commit-checks',result=str(fast_result.relative_to(folder)),patch_sha256=d.name))
                continue
        for trial, wf in ((trial, wf) for trial in (1,2,3) for wf in (spec['workflows'] if schema else ['full_scorer'])):
            if not schema:
                score_dir=d/('scored' if trial==1 else f'scored-{trial}')
                matches=list(score_dir.rglob('score.json')) if score_dir.exists() else []
                if not matches:
                    if tries>=work_budget:
                        save(work/'progress.json',dict(provenance,status='budget_paused',subsets_disproved=len(failed)))
                        return
                    tries+=1
                    subprocess.run([sys.executable,str(folder/'score.py'),'--patch',str(d/'candidate.patch'),'--output',str(score_dir)],check=False)
                    matches=list(score_dir.rglob('score.json'))
                if len(matches)!=1:raise ValueError('Missing or ambiguous full-scope score')
                result=matches[0]; score=load(result)
                if score['patch_sha256']!=d.name:raise ValueError('Wrong scored patch')
                status=score.get('verdict',score.get('status'))
                evidence[wf,trial]=str(result.relative_to(folder))
                if status in ('failed','failure'):
                    failed.append(dict(edits=ids,result=evidence[wf,trial],patch_sha256=d.name))
                    break
                if status not in ('passed','success'):
                    inconclusive.append(dict(edits=ids,result=evidence[wf,trial]))
                    break
                if any(score.get('workflows',{}).get(w)!='passed' for w in entry['workflows']):
                    raise ValueError('Candidate score omits a retained workflow or its passing result')
                continue
            result=d/f'bad-{wf}-{trial}.json'
            if not result.exists():
                if tries>=work_budget:
                    save(work/'progress.json',dict(provenance,status='budget_paused',subsets_disproved=len(failed)))
                    return
                tries+=1
                execute(spec,'bad',wf,trial,d,d/'candidate.patch')
            row=load(result)
            if (row['task'],row['workflow'],row['revision'])!=(task_id,wf,'bad'):
                raise ValueError('Replay result identity mismatch')
            evidence[wf,trial]=str(result.relative_to(folder))
            if row['outcome']=='failure':
                failed.append(dict(edits=ids,workflow=wf,result=evidence[wf,trial],patch_sha256=d.name))
                break
            if row['outcome']!='success':
                inconclusive.append(dict(edits=ids,result=evidence[wf,trial]))
                break
        else:
            evidence = {f'{wf}/round-{trial}': path for (wf,trial),path in evidence.items()}
            patch=(d/'candidate.patch').read_bytes()
            assert d.name==sha(patch)
            paths = sorted({atoms[i][0] for i in ids})
            if lacks_project_code(paths):
                alternatives.append(dict(edits=ids, paths=paths, patch_sha256=d.name, workflow_results=evidence))
                continue
            if reason := simple_patch(patch.decode(errors='replace')):
                save(work/'progress.json',dict(provenance,status='excluded_simple',reason=reason,
                                               patch_sha256=d.name,workflow_results=evidence))
                return
            if any(set(item['edits']).issubset(ids) for item in inconclusive):
                unproved_code.append(dict(edits=ids, patch_sha256=d.name, workflow_results=evidence))
                continue
            record=dict(provenance,reference_kind='minimum',status='verified',patch_sha256=sha(patch),selected_edits=ids,
                        minimality='all proper subsets of these edits failed or were inapplicable',
                        passing_alternatives=alternatives,
                        empty_patch_baselines=baselines,rejected_subsets=failed,workflow_results=evidence)
            (work/'candidate-minimum.patch').write_bytes(patch)
            save(work/'proof.json',record)
            save(work/'progress.json',dict(status='verified',proof='proof.json'))
            return
    if alternatives:
        unresolved = [item for item in inconclusive
                      if not lacks_project_code([atoms[i][0] for i in item['edits']])
                      and not any(set(alt['edits']).issubset(item['edits']) for alt in alternatives)]
        # An inconclusive non-code subset can also prevent proof for a passing code repair.
        if unproved_code:
            unresolved.extend(unproved_code)
        status = 'pending_code_review' if unresolved else 'excluded_no_code'
        save(work/'progress.json', dict(provenance, test_code_eligible=True, stage='code_search', status=status,
             passing_alternatives=alternatives, unresolved_code_candidates=unresolved))
        return
    # The archived developer patch has independent full-scope evidence; retain its exact bytes.
    proof=dict(provenance,status='developer_fallback',reference_kind='developer_fallback',
               patch_sha256=sha(developer),rejected_subsets=failed,inconclusive_subsets=inconclusive,
               developer_replay=entry['evidence'],developer_replay_sha256=entry['evidence_sha256'])
    save(work/'proof.json',proof)
    save(work/'progress.json',dict(status='developer_fallback',proof='proof.json'))

if __name__=='__main__':
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument('task');cli.add_argument('--max-edits',type=int,choices=range(1,11),default=6)
    cli.add_argument('--max-new-workflow-runs',type=int,default=4)
    args=cli.parse_args()
    if args.max_new_workflow_runs<0:cli.error('expected nonnegative run budget')
    try:minimum(args.task,args.max_edits,args.max_new_workflow_runs)
    except ValueError as exc:cli.exit(2,str(exc)+"\n")
