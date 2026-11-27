"""Materialize a reviewed fail/partial/fix sequence with original runner logs for each phase."""
import argparse
import subprocess
import tempfile
from collect_episodes import HERE, api, archived, assemble, git, load, save, sha

def stage(name):
    data=HERE.parent/'collection-100/tasks'/name
    t=load(data/'task.json')
    requested=t['repository']['repo']
    metadata=api('repos/'+requested)
    slug=metadata['full_name']
    repo=HERE/'sources'/slug.replace('/','__')
    previous=HERE/'sources'/requested.replace('/','__')
    if previous!=repo and previous.exists() and not repo.exists():
        assert api('repos/'+slug)['id']==metadata['id']
        subprocess.run(['git','clone','--bare','--local','--quiet',previous,repo],check=True)
    truth=load(data/'ground-truth.json')
    assert truth['verified_passing_reference_for_selected_workflows'] and repo.parent==HERE/'sources'
    if not repo.is_dir():subprocess.run(['git','init','-q','--bare',repo],check=True)
    states={s:t['commits'][s] for s in ('fault','partial','repair') if s in t['commits']}
    for side,rev in states.items():
        if subprocess.run(['git','-C',repo,'cat-file','-e',rev+'^{commit}'],stderr=subprocess.DEVNULL).returncode:
            subprocess.run(['git','-C',repo,'fetch','--quiet','--no-tags','--depth=32','https://github.com/'+slug+'.git',rev+':refs/benchmark/'+name+'-'+side],check=True)
    if truth['ancestral'] and subprocess.run(['git','-C',repo,'merge-base','--is-ancestor',states['fault'],states['repair']]).returncode:
        # Another evaluation can already have fetched the child as a depth-one object.
        # Validate the ancestry recorded by GitHub against the local graph before staging.
        route='https://github.com/'+slug+'.git'
        for depth in (32,128,512):
            subprocess.run(['git','-C',repo,'fetch','--quiet','--no-tags',f'--depth={depth}',route,states['repair']],check=True)
            if subprocess.run(['git','-C',repo,'merge-base','--is-ancestor',states['fault'],states['repair']]).returncode==0:break
        else:raise ValueError('Verified GitHub ancestry is still outside the local checkout: '+name)
    selected={s:[{'id':r['id']} for r in t['workflow_runs'] if r['phase']==s] for s in states}
    identity=dict(id=name,repo=slug,pr=t['repository']['pr'],bad=states['fault'],fix=states['repair'])
    out=HERE/'pending-episodes';ep=out/name
    with tempfile.TemporaryDirectory() as tmp:
        p=__import__('pathlib').Path(tmp)/'developer.patch'
        p.write_bytes(git(repo,'diff','--binary',states['fault'],states['repair']))
        assemble((identity,repo,p,selected,{},0),out)
    if 'partial' in states:
        d=load(ep/'episode.json')
        files={};runs=[];partial=states['partial']
        for r in selected['partial']:
            run=api(f"repos/{slug}/actions/runs/{r['id']}")
            assert run['event']=='pull_request' and run['head_sha']==partial and run['path'] in d['workflow_configurations']['fault']
            wf=run['path'];p=ep/'workflows'/'partial'/wf;p.parent.mkdir(parents=True,exist_ok=True)
            p.write_bytes(git(repo,'show',partial+':'+wf))
            files[wf]=dict(file=str(p.relative_to(ep)),sha256=sha(p),source=f'https://github.com/{slug}/blob/{partial}/{wf}')
            runs.append(dict(run_id=run['id'],url=run['html_url'],workflow=wf,conclusion=run['conclusion'],logs=archived(dict(run,repo=slug),ep)))
        assert set(files)==set(d['workflow_configurations']['fault'])
        d['fail_to_pass'].update(partial=partial,partial_tree=git(repo,'rev-parse',partial+'^{tree}').decode().strip())
        d['workflow_configurations']['partial']=files;d['workflow_runs']['partial']=runs
        save(ep/'episode.json',d)
    from record_checkout import evidence
    from prepare_tested_trees import prepare
    evidence(ep);prepare(name)
if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('id');stage(parser.parse_args().id)
