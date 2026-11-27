"""Apply a task's verified local admission record when rebuilding a collection view."""
import hashlib
from collect import load
from repair_difficulty import QUALIFYING_DIFFICULTIES

def apply_stability(folder, task):
    record = folder / 'stability.json'
    if not record.is_file():
        return False
    item = load(record)
    assert (item['id'], item['fault'], item['repair']) == (task['id'], task['commits']['fault'], task['commits']['repair'])
    assert item['status'] == 'verified' and item['difficulty'] == 'not_high'
    assert item['patch_sha256'] == task['developer_patch']['sha256']
    assert item['workflow_files'] == sorted(task['workflows']['repair']) and len(item['workflow_files']) >= 2
    checked = {}
    def check_file(ref):
        path = folder / ref['file']
        if path not in checked:
            checked[path] = hashlib.sha256(path.read_bytes()).hexdigest()
        assert checked[path] == ref['sha256'], path
    for key in ('patch_equivalence', 'historical_workflow_index'):
        check_file(item[key])
    for job in item['job_repeats'].values():
        for original in job['historical'].values():
            check_file(original['archive'])
        for side, minimum in [('fault', 3), ('repair', 3), ('patched', 1)]:
            trials = job['trials'][side]
            assert len({r['result']['file'] for r in trials}) >= minimum
            for row in trials:
                check_file(row['result'])
                check_file(row['log'])
    for ref in item.get('supplemental_evidence', []):
        check_file(ref)
    for install in item.get('npm_installs', []):
        for key in ('result', 'log', 'tree'):
            check_file(install[key])
    task.update(local_stability='verified', difficulty=item['difficulty'], local_stability_record=record.name)
    return True

def apply_admission(folder,task):
    record=folder/'admission.json'
    if not record.is_file():return False
    item=load(record)
    assert (item['id'],item['fault'],item['repair'])==(task['id'],task['commits']['fault'],task['commits']['repair'])
    assert item['status']=='accepted' and item['difficulty'] in QUALIFYING_DIFFICULTIES
    assert task['material_count']==8 and item['patch_sha256']==task['developer_patch']['sha256']
    assert len(item['workflow_files'])>=2 and item['workflow_files']==sorted(task['workflows']['repair'])
    for file,digest in item['evidence_sha256'].items():
        assert hashlib.sha256((folder/file).read_bytes()).hexdigest()==digest,(task['id'],file)
    task.update(local_stability='verified',difficulty=item['difficulty'],formally_accepted=True,local_admission='admission.json')
    return True
