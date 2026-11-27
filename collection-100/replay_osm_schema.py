"""Replay the five independently scheduled Linux jobs for reviewed OSM schema commit pairs."""
from replay_timing import timed_side
from hashlib import sha256
import json
from pathlib import Path
import re
import os
import sys
import subprocess
import tarfile
from tempfile import mkdtemp
from uuid import uuid4
from zipfile import ZipFile

root=Path(__file__).resolve().parent
folder=Path(sys.argv[1]).resolve()
assert folder.parent==root/'tasks' and folder.name.startswith('openstreetmap__id-tagging-schema-')
inputs=folder/'replay-inputs'
bench=root.parent/'benchmark'
source=bench/'sources/openstreetmap__id-tagging-schema'
previous=root/'tasks/openstreetmap__id-tagging-schema-3069/replay-preflight'
artifacts=previous/'inputs'
meta=json.loads((folder/'task.json').read_text())
pins=json.loads((inputs/'historical-environments.json').read_text())
fault=meta['commits']['fault']
repair=meta['commits']['repair']
patch=folder/'developer-fix.patch'
image=json.loads((bench/'environment.json').read_text())['docker_image_id']
def digest(p):return sha256(p.read_bytes()).hexdigest()
def git(*args):return subprocess.check_output(['git','-C',str(source),*args])
assert digest(patch)==meta['developer_patch']['sha256']
pr=meta['repository']['pr'].rsplit('/',1)[-1]
paired=pr=='3170' and fault.startswith('3cccc4b8')
merge_control=None
if paired:
    merge_control=json.loads((inputs/'paired-merge-control.json').read_text())
    origin=json.loads((inputs/'verified-pr-origin.json').read_text())
    assert merge_control['equal_after_patch'] and merge_control['patch_sha256']==digest(patch)
    assert origin['pr_merge_from_logs']==pr and {fault,repair}<=set(origin['commits'])
    affected='data/presets/type/route/detour.json'
elif pr=='2954':
    assert repair=='4c5de784a4f97fa412f400c6e4cbc263a57f3383' and fault[:8] in ('dd3a7314','a532ee13','9f69e356')
    affected='data/presets/marker/orienteering_marker.json'
elif pr=='3205':
    assert (fault,repair)==('f94828e1ee916c830d683e8b21d5dc085e685a09','a20b2076d7b77d0b311460a8a1a5580c2bef8ac0')
    affected='data/fields/relation.json'
elif pr=='3169':
    assert (fault,repair)==('ee31d932d8cc217bf170480a25d9e92b88e76842','85e0dd9d9ab73c444c1235a866a0075d4799280a')
    affected='data/presets/advertising/board.json'
elif pr=='3103':
    assert (fault,repair)==('567f14c30aefe51ca90ae19100a175710c93f670','c8811e721f7ff6533d133e504af959a0d3339e94')
    affected='data/presets/amenity/vending_machine/elongated_coin.json'
elif pr=='2847':
    assert (fault,repair)==('0dc7fbb1f8306aace8ca989646c80b793701a01b','7075811ae801fb10315597f05cc2d8064a560950')
    affected='schemas/preset.json'
else:
    raise ValueError('This pair requires an input and workflow review')
assets=bench/'investigation'/('osm-paired-3170' if paired else 'osm-'+pr)/'inputs'
assert git('diff','--name-only',fault,repair).decode().splitlines()==[affected]
runners={'24.22.0':bench/'investigation/osm-3169/inputs/node-v24.22.0-linux-x64','24.21.0':artifacts/'node-v24.21.0-linux-x64','24.20.0':bench/'investigation/osm-2954/inputs/node-v24.20.0-linux-x64'}
versions={}
out=Path(mkdtemp(dir=folder,prefix='osm-jobs-'))
name='Check for code formatting mistakes'
jobmap={'build-preview':'build-preview','test':'test',name:'format','Check file endings':'file-endings','Check for spelling errors':'spelling'}
archives={}
for phase,commit in [('fault',fault),('repair',repair)]:
    side=pins[phase]
    expected_counts=(8,4) if pr in ('2847','3103','3169','3170') else (5,3)
    assert (len(side['jobs']),len(side['runs']))==expected_counts
    for workflow in ['lint','build-preview','test']:
        path='.github/workflows/'+workflow+'.yml'
        original=git('show','91bac7be9bcb08eeba6eb440aa819286190047cd:'+path).decode()
        if pr in ('3205','3169','3170'):
            original=original.replace('actions/setup-node@820762786026740c76f36085b0efc47a31fe5020 # v7.0.0','actions/setup-node@949feb2413d6458794dcd2491c4babbbce0c15c1 # v7.1.0')
            original=original.replace('actions/upload-artifact@043fb46d1a93c77aae656e7c1c64a875d1fc6a0a # v7.0.1','actions/upload-artifact@cf430e030ddbb5b0abf93d22962f4752f3646cd9 # v7.0.2')
        assert original==git('show',commit+':'+path).decode(),path
        if paired:
            assert original==git('show',merge_control['merges'][phase]+':'+path).decode(),path
    assert side['lock_sha256']==digest(assets/'root.lock.json')
    for j in side['jobs']:
        assert (j['tree_identical'] or paired) and j['head']==commit and j['node'] in ([],['24.21.0'],['24.20.0'],['24.22.0'])
        run=side['runs'][str(j['run'])]; a=root.parent/run['archive'];assert digest(a)==run['sha256']
        job=re.sub(r'^\d+_','',j['member'][:-4])
        with ZipFile(a) as z:b=z.read(j['member']).decode('utf-8-sig',errors='replace')
        push=f'/pull/{pr}/merge' not in b
        if push:
            assert pr in ('2847','3103','3169','3170') and j['workflow']=='.github/workflows/lint.yml'
            assert j['checkouts']['openstreetmap/id-tagging-schema']==commit
        if paired:
            assert j['checkouts']['openstreetmap/id-tagging-schema']==(commit if push else merge_control['merges'][phase])
        key=('push-' if push else '')+jobmap[job]
        assert (phase,key) not in archives
        if jobmap[job] in ('format','test','build-preview'):assert len(j['node'])==1
        if jobmap[job]=='spelling':assert 'Successfully installed codespell-2.4.3' in b and '8f01853be192eb0f849a5c7d721450e7a467c579' in b
        versions[phase,key]=(j['node'] or ['24.21.0'])[0]
        if j['node']:
            runtime=runners[versions[phase,key]]
            assert json.loads((runtime/'lib/node_modules/npm/package.json').read_text())['version'] in j['npm']
        archives[phase,key]=b
with tarfile.open(assets/'id-source.tgz') as tf:
    pinned=next(x['checkouts']['openstreetmap/id'] for x in pins['repair']['jobs'] if 'openstreetmap/id' in x['checkouts'])
    assert tf.next().name=='iD-'+pinned
actions=sorted(job for phase,job in archives if phase=='fault')
assert actions==sorted(job for phase,job in archives if phase=='repair')
rules={}
for job in actions:
    if job.endswith('format'):
        pattern=r'Parsing error: [^\r\n\x1b]+'
    elif job=='build-preview' or (job=='test' and pr=='2847'):
        pattern=r'schemas/preset[.]json: Expected double-quoted property name in JSON at position 7728 [(]line 201 column 21[)]' if pr=='2847' else r'SyntaxError: [^\r\n\x1b]+'
    else:
        continue
    hits=re.findall(pattern,archives['fault',job])
    assert len(set(hits))==1,(job,hits)
    rules[job]=hits[0].strip()
sh=(previous/'workflow.sh').read_text();assert sh.count('echo 3069 > pr_number')==1
(out/'workflow.sh').write_text(sh.replace('echo 3069 > pr_number',f'echo {pr} > pr_number'))
with (out/'cache.json').open('w') as fp:
    subprocess.run([runners['24.21.0']/'bin/node',root/'npm_cache_preflight.cjs',assets/'npm-cache',assets/'root.lock.json',assets/'id.lock.json'],stdout=fp,check=True)
lint_script=previous/'scope-lint-jobs.sh'
if paired:
    for script,original in [(out/'workflow.sh',(out/'workflow.sh').read_text()),(out/'lint.sh',lint_script.read_text())]:
        anchor='git read-tree --reset -u "$fault"'
        assert original.count(anchor)==1
        before='''git read-tree --reset -u "$RAW_FAULT"
git update-ref HEAD "$RAW_FAULT"
if [ "$state" = patched ]; then git apply --index /developer.patch; fi
test "$(git write-tree)" = "$EXPECTED_HEAD_TREE"
echo "CANDIDATE_TREE $EXPECTED_HEAD_TREE"
'''
        script.write_text(original.replace(anchor,before+anchor))
    lint_script=out/'lint.sh'
mounts={source:'/source',assets/'npm-cache':'/cache',out/'workflow.sh':'/workflow.sh',lint_script:'/lint.sh',bench/'runtime':'/runtime',patch:'/developer.patch',assets/'id-source.tgz':'/id.tgz',artifacts/'codespell-action':'/code',artifacts/'wheels':'/wheels',bench/'investigation/osm-3170/inputs':'/ext',root.parent/'harder-prs/probes/osm-2775/file-endings.sh':'/file-endings.sh'}
environment={'PATH':'/node/bin:/runtime/bin:/usr/local/bin:/usr/bin:/bin','GIT_EXEC_PATH':'/runtime/git-core','HOME':'/tmp/home','CI':'true','TZ':'UTC','npm_config_cache':'/tmp/npm','npm_config_offline':'true','npm_config_logs_dir':'/tmp/npm-logs','npm_config_audit':'false','npm_config_fund':'false','npm_config_update_notifier':'false'}
def execute(job, dest, remaining):
    cname='cwci-osm'+pr+'-'+uuid4().hex[:12]
    script='/workflow.sh' if job in ('test','build-preview') else '/lint.sh'
    argv=['docker','run','--name',cname,'--rm','--pull=never','--network=none','--read-only','--cap-drop=ALL','--security-opt=no-new-privileges','--user','65534:65534','--cpus=2','--memory=5g','--pids-limit=350','--tmpfs','/tmp:rw,exec,nosuid,size=4g,mode=1777','--tmpfs','/github/workflow:rw,nosuid,size=1m,mode=1777']
    cpus=sorted(os.sched_getaffinity(0))
    first=(10*('9f69e356','dd3a7314','a532ee13','f94828e1','0dc7fbb1','567f14c3','ee31d932','3cccc4b8').index(fault[:8])+2*actions.index(job))%len(cpus)
    assigned=','.join(str(cpus[(first+i)%len(cpus)]) for i in range(min(2,len(cpus))))
    argv.append('--cpuset-cpus='+assigned)
    version=versions['fault' if side=='fault' else 'repair',job]
    for host,container in {**mounts,runners[version]:'/node'}.items():
        assert host.exists(),host
        argv+=['-v',f'{host}:{container}:ro']
    for k,v in environment.items():argv+=['-e',f'{k}={v}']
    run_phase='fault' if side=='fault' else 'repair'
    raw_tree=pins[run_phase]['head_tree'];tree=raw_tree;checkout=fault
    if paired:
        argv+=['-e','RAW_FAULT='+fault,'-e','EXPECTED_HEAD_TREE='+raw_tree]
        if not job.startswith('push-'):
            checkout=merge_control['merges']['fault']
            tree=git('rev-parse',merge_control['merges'][run_phase]+'^{tree}').decode().strip()
    argv += [image,'sh',script,side,job.removeprefix('push-'),checkout]
    log=dest/f'{side}-{job}-{trial}.log'
    timed_out=False
    with log.open('w') as fp:
        try:status=subprocess.run(argv,stdout=fp,stderr=subprocess.STDOUT,timeout=remaining).returncode
        except subprocess.TimeoutExpired:
            subprocess.run(['docker','rm','-f',cname],capture_output=True,timeout=30);status=124;timed_out=True
    body=log.read_text(errors='replace')
    expected=1 if side=='fault' and job in rules else 0
    matched=tree in body.splitlines() and expected==status and (not expected or rules[job] in body)
    if paired:matched=matched and ('CANDIDATE_TREE '+raw_tree) in body.splitlines()
    row=dict(raw_tree=raw_tree,patch_sha256=digest(patch),side=side,event='push' if job.startswith('push-') else 'pull_request',node=version,job=job,trial=trial,tree=tree,exit=status,matched=matched,network='none',outcome='success' if status==0 else 'failure',log=str(log.relative_to(folder)),log_sha256=digest(log))
    if timed_out:
        row.update(outcome='infrastructure',error='timeout')
    elif status in (125,126,127) or tree not in body.splitlines():
        row['outcome']='infrastructure'
    (log.with_suffix('.json')).write_text(json.dumps(row,indent=2)+'\n'); print(side,job,trial,status,matched,flush=True)
    return row
rows=[]
for trial in range(1,4):
    for side in ('fault','patched'):
        rows.extend(timed_side(folder, out, dict(fault=fault, repair=repair), side, trial, actions, 5, execute))
    (out/'trials.json').write_text(json.dumps(rows,indent=2)+'\n')
    assert all(r.get('matched') for r in rows)
workflows={}
for wf,js in [('build-preview',['build-preview']),('lint',[name,'Check file endings','Check for spelling errors']),('test',['test'])]:
    jobs={j:next(r for r in rows if r['side']=='patched' and r['job']==jobmap[j] and r['trial']==3) for j in js}
    first=next(iter(jobs.values())); workflows[f'.github/workflows/{wf}.yml']=dict(outcome='success',log=first['log'],log_sha256=first['log_sha256'],jobs=jobs)
receipt=dict(fault=fault,repair=repair,patch_sha256=digest(patch),image=image,network='none',trials_per_state=3,all_logs=str(out.relative_to(folder)),trial_manifest_sha256=digest(out/'trials.json'),workflows=workflows)
tmp=out/'receipt.json';tmp.write_text(json.dumps(receipt,indent=2)+'\n');tmp.replace(folder/'developer-replay.json')
