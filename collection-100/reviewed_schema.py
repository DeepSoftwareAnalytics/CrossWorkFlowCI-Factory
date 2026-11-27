"""Repeat a manually scoped SchemaStore episode against its original workflow programs."""
import subprocess
from replay_timing import timed_side
from pathlib import Path
from tempfile import mkdtemp

from collect import load, save
from developer_batch import BENCH, digest


def repeat(folder, logs):
    from replay import NAMES, execute
    from audit_patch_scope import developer_check
    from replay_scope import excluded, exclusions
    task=load(folder/'task.json')
    ground=load(folder/'ground-truth.json')
    review=load(folder/'schema-runner-review.json')
    source=BENCH/'sources/SchemaStore__schemastore'
    patch=folder/'developer-fix.patch'
    fault,repair=ground['fault'],ground['repair']
    if (task['repository']['repo'].lower()!='schemastore/schemastore' or
            (fault,repair,digest(patch))!=(review['fault'],review['repair'],review['patch_sha256'])):
        return 'needs_evidence','Stale runner review'
    checked=developer_check(folder,task['repository']['repo'],fault)
    repair_tree=subprocess.check_output(['git','-C',str(source),'rev-parse',repair+'^{tree}'],text=True).strip()
    if checked['status']!='applicable' or checked.get('patched_tree')!=repair_tree:
        return 'needs_applicability','Developer patch failed the exact-tree check'
    template=next(r for r in load(BENCH/'verified.json') if r['id']==review['template'])
    paths={w:f'.github/workflows/{w}.yml' for w in template['workflows']}
    units=exclusions(folder,ground)
    for side in ('fault','repair'):
        observed={r['path'] for r in ground.get('repository_runs',ground['all_pr_runs'])[side] if r['conclusion'] in ('success','failure')
                  and not excluded(units,r['path'])}
        if observed!=set(paths.values()):
            return 'needs_runner','Retained workflow set differs from reviewed template'
        for path in paths.values():
            if subprocess.run(['git','-C',str(source),'diff','--quiet',ground[side],template['bad'],'--',path]).returncode:
                return 'needs_runner','Original workflow program differs from template'
    reg=dict(template,id=folder.name,bad=fault,fix=repair,changed=task['developer_patch']['changed_files'])
    for stage,side in [('before','fault'),('after','repair')]:
        reg[stage]={NAMES[wf]:dict(verdict=ground['states'][side][path]['conclusion'].upper())
                    for wf,path in paths.items()}
    registry=logs/'registry.json'
    save(registry,[reg])
    results={}
    def run_one(wf, dest, remaining):
        result=execute(reg,'bad',wf,trial,dest,patch if side=='patched' else None,registry_file=registry,timeout=remaining)
        log=dest/f'bad-{wf}-{trial}.log'
        ok=result['matched'] and result['outcome']==('success' if side=='patched' else 'failure')
        if side=='fault':
            needed=review['fault_signatures'][wf]
            ok=ok and result.get('step')==needed['step'] and all(word in log.read_text() for word in needed['diagnostics'])
            if 'hooks' in needed:ok=ok and sorted(result.get('hooks',[]))==sorted(needed['hooks'])
        return dict(verified=ok,outcome=result['outcome'],error=result.get('error'),step=result.get('step'),seconds=result['seconds'],
                    log=str(log.relative_to(folder)),log_sha256=digest(log))
    # Each clean container owns one workflow and one checkout. The coordinator
    # publishes the receipt only after every original and patched trial finishes.
    for trial in range(1,4):
        for side in ('fault','patched'):
            rows = timed_side(folder, logs, dict(fault=fault, repair=repair), side, trial, list(paths), 4, run_one)
            for wf, row in zip(paths, rows):
                results[side,wf,trial] = row
        save(logs/'trials.json',[dict(phase=k[0],workflow=k[1],trial=k[2],**v) for k,v in results.items()])
        if not all(v.get('verified') for v in results.values()):
            return 'replay_mismatch','Fault diagnostics or patched results differ. See '+str(logs/'trials.json')
    if digest(patch)!=review['patch_sha256']:
        return 'needs_applicability','Developer patch changed during replay'
    save(folder/'developer-replay.json', dict(fault=fault,repair=repair,patch_sha256=digest(patch),trials_per_state=3,
         network='none',workflows={path:results['patched',wf,3] for wf,path in paths.items()},
         all_logs=str(logs.relative_to(folder)),trial_manifest_sha256=digest(logs/'trials.json')))
    return 'full_replay_completed','Three matching offline trials per workflow and state'


if __name__=='__main__':
    import sys
    sys.path.insert(0,str(BENCH))
    folder=Path(sys.argv[1]).resolve()
    logs=Path(mkdtemp(dir=folder,prefix='reviewed-schema-'))
    print(logs,flush=True)
    status,reason=repeat(folder,logs)
    print(status,reason,flush=True)
    raise SystemExit(0 if status=='full_replay_completed' else 1)
