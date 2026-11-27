"""Publish measured replay progress for ongoing tasks, without changing their admission status."""
from pathlib import Path
import hashlib
import json
import os
import re
import subprocess
import tempfile

collection=Path(__file__).resolve().parent
probes=collection.parent/'harder-prs/probes'
pending=probes.parent/'pending-episodes'
read=lambda p: json.loads(p.read_bytes())

def record(task, path):
    return dict(path=os.path.relpath(path,task),sha256=hashlib.sha256(path.read_bytes()).hexdigest())

def save(task,data):
    out=task/'local-replay-progress.json'
    temp=out.with_suffix('.tmp')
    temp.write_text(json.dumps(data,indent=2)+'\n')
    temp.replace(out)

def patch_equivalence(task):
    ep=pending/task.name
    trees=read(ep/'tested-commits.json')
    src=probes.parent/'sources'/task.name.rsplit('-',1)[0]
    proofs=[]
    for patch in [task/'developer-fix.patch',ep/'developer-fix.patch']:
        with tempfile.TemporaryDirectory() as tmp:
            env=dict(os.environ,GIT_INDEX_FILE=tmp+'/index')
            def git(*args):
                return subprocess.check_output(['git','-C',src,*args],env=env)
            git('read-tree',trees['checkouts']['fault']['commit'])
            git('apply','--cached','--binary',patch)
            tree=git('write-tree').decode().strip()
            assert tree==trees['resulting_tree']
            proofs.append(dict(file=record(task,patch),resulting_tree=tree))
    save_path=task/'patch-equivalence.json'
    save_path.write_text(json.dumps(dict(fault_checkout=trees['checkouts']['fault']['commit'],patches=proofs,
                               equals_tested_repair_tree=trees['recreates_tested_repair_tree']),indent=2)+'\n')
    return record(task,save_path)

def polars():
    task=collection/'tasks/pola-rs__polars-31009'
    base=probes/'polars-31009'
    ep=pending/task.name
    tests=read(ep/'tested-commits.json')
    equivalence=patch_equivalence(task)
    qualified=[]
    for p in sorted((base/'benchmark-runs').glob('*/result.json')):
        data=read(p)
        if not data.get('exact_outcomes') or not (p.parent/'fixture-digests.json').is_file():continue
        assert data['checkout']==tests['checkouts']['repair' if data['state']=='repair' else 'fault']['commit']
        qualified.append(dict(state=data['state'],trial=data['trial'],exit=data['exit_code'],passed_skipped_xfailed=data['local_counts'][0],
            exact_failure_node_count=len(data['failed_tests']),result=record(task,p),log=record(task,p.parent/'run.log')))
    control=base/'controls/python-changes'
    local=read(control/'runtime/result.json')
    lint={p.parents[1].name:read(p)['exit_code'] for p in (control/'lint').glob('*/candidate-1/result.json')}
    runtime=[n for n in local['failure_nodes'] if 'bigquery' in n]
    info=dict(patch_equivalence=equivalence,checkouts=record(task,ep/'tested-commits.json'),patched_tree_equals_repair=tests['recreates_tested_repair_tree'],
              lint_calibration=record(task,base/'lint-calibration.json'),native_workflow_exact_repeats=qualified,
              constructed_python_only_control=dict(patch=record(task,control/'candidate.patch'),provenance=record(task,control/'control.json'),lint_job_exits=lint,
                  diagnostic_runtime=record(task,control/'runtime/result.json'),diagnostic_summary=local['summary'],failed_bigquery_nodes=len(runtime)),
              candidate_scorer=os.path.relpath(base/'score_patch.py',task),formal_admission=bool(read(task/'task.json').get('formally_accepted')))
    full=control/'full-workflow-1'
    if (full/'score.json').exists():
        score=read(full/'score.json')
        run=full/'benchmark/candidate-1'
        native=read(run/'result.json')
        patch=hashlib.sha256((control/'candidate.patch').read_bytes()).hexdigest()
        assert patch==native['patch_sha256']==score['patch_sha256']==hashlib.sha256((full/'input.patch').read_bytes()).hexdigest()
        assert score['checkout']==native['checkout']==tests['checkouts']['fault']['commit']
        assert score['benchmark_reached_pytest'] and native['network']=='none' and native['reached_pytest']
        assert score['benchmark_exit']==native['exit_code']==1 and not score['all_jobs_passed']
        assert score['lint_exit_codes']=={'ruff-3.11':0,'type-check-3.11':0,'type-check-3.14':0}
        assert native['failed_tests'] and all('bigquery' in node for node in native['failed_tests'])
        info['constructed_python_only_control']['full_workflows']=dict(score=record(task,full/'score.json'),
            native_result=record(task,run/'result.json'),native_log=record(task,run/'run.log'),
            fixtures=record(task,run/'fixture-digests.json'),failed_tests=native['failed_tests'],
            passed_skipped_xfailed=native['local_counts'][0],lint_job_exits=score['lint_exit_codes'])
    reference=task/'full-scope-reference/29251bd9cff55fd851a059201269a978185b09d4'
    if (reference/'run-archives.json').is_file():
        index=read(reference/'run-archives.json')
        bytecode=[]
        for path in sorted(reference.glob('bytecode-replays/*/result.json')):
            test=read(path)
            if not test['matches_reference']:continue
            assert test['network']=='none' and test['exit']==0 and test['actual']==test['expected']
            assert record(task,path.parent/'job.log')['sha256']==test['log_sha256']
            bytecode.append(dict(phase=path.parent.name,run=test['reference_run'],summary=test['actual'],result=record(task,path)))
        info['repository_green_reference']=dict(head=index['commit'],run_archives=record(task,reference/'run-archives.json'),
            workflows=len(index['runs']),jobs_with_recorded_checkout=sum(len(r['jobs_with_checkout']) for r in index['runs']),
            local_bytecode_matches=bytecode)
        grade=task/'scores/repository-green-reference/score.json'
        if grade.is_file():info['repository_green_reference']['two_workflow_score']=record(task,grade)
    save(task,info)
    print(task.name,len(qualified),'matched native runs',len(runtime),'BigQuery diagnostic failure nodes',flush=True)

def hanami():
    task=collection/'tasks/hanami__hanami-1625'
    base=probes/'hanami-1625'
    equivalence=patch_equivalence(task)
    checks=[]
    for p in sorted((base/'runs').glob('ci-*/result.json')):
        data=read(p);state=data['state']
        if state not in ('fault','repair','patched'):continue
        if state=='fault':
            text=(p.parent/'run.log').read_text()
            matched=data['exit']==11 and re.search(r'Revision zeitwerk-enable-reloading does not exist',text)
        else:matched=data['exact_repair_outcome']
        if matched:
            checks.append(dict(run=p.parent.name,ruby=data['ruby'],rack=data['rack'],state=state,rspec=data['local_rspec'],optional=data['original_optional'],result=record(task,p)))
    controls=[]
    for p in (base/'runs').glob('*partial*/result.json'):
        log=(p.parent/'run.log').read_text()
        if (p.parent.name.startswith('ci-') and re.search(r"undefined local variable or method .subclass",log)) or (p.parent.name.startswith('rubocop-') and read(p)['exit']==0):
            controls.append(dict(run=p.parent.name,result=record(task,p),log=record(task,p.parent/'run.log')))
    save(task,dict(patch_equivalence=equivalence,checkouts=record(task,pending/task.name/'tested-commits.json'),source_reference=record(task,base/'reference-jobs.json'),
                   matrix_verified_runs=checks,historical_partial_commit_controls=controls,formal_admission=bool(read(task/'task.json').get('formally_accepted'))))
    print(task.name,len(checks),'matched matrix runs',flush=True)

def camel():
    task=collection/'tasks/apache__camel-30597'
    base=probes/'camel-30597'
    ep=pending/task.name
    checks=[]
    for p in sorted((base/'runs').glob('maven-*/result.json')):
        result=read(p)
        if result.get('exact_fault') or result.get('exact_incremental_success'):
            checks.append(dict(trial=p.parent.name,exit=result['exit'],result=record(task,p),log=record(task,p.parent/'run.log')))
    mid=task/'intermediate/348554d2dd321ea2fe56f246dfd6ac430df89365/local-comparison.json'
    supplement=task/'regression-workflows'
    observed=[]
    for p in sorted(supplement.glob('local/*/result.json')):
        data=read(p)
        for name,w in data['workflows'].items():
            assert record(task,p.parent/(name+'.log'))['sha256']==w['log_sha256']
        observed.append(dict(trial=p.parent.name,matched={k:w['matched'] for k,w in data['workflows'].items()},result=record(task,p)))
    report=dict(patch_equivalence=patch_equivalence(task),checkouts=record(task,ep/'tested-commits.json'),
                docs_calibration=record(task,base/'docs-calibration.json'),maven_matches=checks,
                intermediate_comparison=record(task,mid),regression_inventory=record(task,supplement/'inventory.json'),
                regression_replays=observed,formal_admission=bool(read(task/'task.json').get('formally_accepted')))
    report['candidate_scores']={p.parent.name:record(task,p) for p in sorted((task/'scores').glob('*/score.json'))}
    save(task,report)
    print(task.name,len(checks),'matched build outcomes',len(report['candidate_scores']),'graded patches',flush=True)

if __name__=='__main__':
    polars()
    hanami()
    camel()
    for other in ['highcharts__highcharts-25544','highcharts__highcharts-25514']:
        patch_equivalence(collection/'tasks'/other)
