"""Calibrate the original PHPStan job in isolation on an actual Pelican fault tree and developer patch."""
from concurrent.futures import ThreadPoolExecutor
import hashlib
import os
from pathlib import Path
import re
import shlex
import subprocess
import tempfile
import time
from zipfile import ZipFile

import yaml
from replay_matrix import original_jobs
from collect import ROOT, load, save
from current_php_calibration import NATIVE, OUT, RUNTIME

CMD = 'vendor/bin/phpstan --memory-limit=-1 --error-format=github'
INSTALL = 'composer install --no-interaction --no-suggest --no-progress --no-scripts'
WF = '.github/workflows/lint.yaml'
ROW = 'pelican__panel-d458c53425b40a3585d32004ea7eb386fa5a772d-4c185c135560b40106b8fd1b81cbcbd4164deaae'
PHAR = ROOT.parent/'harder-prs/probes/doctrine-bundle-2350/composer.phar'


def sha(data):
    return hashlib.sha256(data).hexdigest()


def pest_signature(log):
    clean = re.sub(r'\x1b\[[0-9;?]*[A-Za-z]', '', log)
    summaries = [line.split('Tests:',1)[1].strip() for line in clean.splitlines()
                 if re.search(r'Tests: +[0-9]', line)]
    failures = re.findall(r'\bat (tests/[A-Za-z0-9_./-]+\.php):\d+', clean)
    diagnostics = re.findall(r'(Failed asserting that [^\r\n]+)', clean)
    if not failures:
        failures = re.findall(r'FAILED\s+(?:App\\\\)?(Tests\\\\[A-Za-z0-9_\\\\]+Test)', clean)
    return summaries, sorted(failures + diagnostics)


def compare(sqlite=False, task_id=ROW, capture_folder=None, cell=None):
    folder = capture_folder or OUT/'image-inputs/pelican-d458'
    if cell is None:
        from current_replay_queue import candidates
        row = next(r for r in candidates() if r['id'] == task_id)
        jobs, _ = original_jobs(folder, row)
        kind = 'sqlite' if sqlite else 'phpstan'
        cell = next((j for j in jobs if j.get('kind') == kind), None)
        if cell is None:
            raise ValueError('No confirmed failed '+kind+' cell with a matching repair job')
    sqlite = cell['kind'] == 'sqlite'
    version, workflow, key, job = cell['version'], cell['workflow'], cell['key'], cell['kind']
    runtime = load(RUNTIME/version/'runtime.json')
    status = load(OUT/'replay-queue/prepare'/task_id/'status.json')
    checkouts = {side: status[key] for side,key in [('fault','fault_tree'),('repair','patched_tree')]}
    patch = ROOT/'tasks'/task_id/'developer-fix.patch'
    assert status['status']=='runner_tree_prepared' and sha(patch.read_bytes())==status['patch_sha256']
    assert status['repository']=='pelican/panel'
    for side,sha_key in [('fault','fault'),('repair','success')]:
        assert cell['bindings'][side]['entry']['head']==status[sha_key]
    source = OUT/'source-preflight'/task_id/'git'
    def git(*args,**kw):
        return subprocess.check_output(['git','-C',source,*args],**kw)
    def run(side):
        binding = cell['bindings'][side]
        entry, member = binding['entry'], binding['member']
        path=folder/'actions'/entry['archive']
        assert sha(path.read_bytes())==entry['sha256']
        with ZipFile(path) as archive:
            original=archive.read(member).decode(errors='replace')
        assert any(label+version in original for label in ('Updated to PHP ','Installed PHP ')) and 'Added composer 2.11.2' in original
        original_checkout,=entry['jobs'][member]['checkouts']
        if subprocess.run(['git','-C',source,'cat-file','-e',original_checkout+'^{tree}'],capture_output=True).returncode:
            from current_network import session
            with session():
                subprocess.run(['git','-c','core.hooksPath=/dev/null','-C',source,'fetch','--no-write-fetch-head',
                    '--no-tags','--depth=1','https://github.com/pelican/panel.git',original_checkout],
                    env=dict(os.environ,GIT_TERMINAL_PROMPT='0'),timeout=90,check=True)
        assert git('rev-parse',original_checkout+'^{tree}').decode().strip()==checkouts[side]
        wf=git('show',status['checkout']+':'+workflow)
        assert wf==git('show',original_checkout+':'+workflow)
        config=yaml.load(wf,Loader=yaml.BaseLoader)
        job_config=config['jobs'][job]
        steps=[step for step in job_config['steps'] if 'run' in step and step.get('name')!='Get cache directory']
        if sqlite:
            expected_steps=[INSTALL,'touch database/testing.sqlite','php artisan migrate --force --seed']+[
                'vendor/bin/pest tests/'+suite+' --parallel --do-not-fail-on-phpunit-warning'
                for suite in ('Unit','Integration','Filament','Feature')]
        else:
            expected_steps=['cp .env.example .env',INSTALL,CMD]
        assert [step['run'] for step in steps]==expected_steps
        script=[]
        for step in steps:
            settings=step.get('env',{})
            assert all(re.fullmatch(r'[A-Z_]+',k) for k in settings)
            prefix=' '.join(k+'='+shlex.quote(v) for k,v in settings.items())
            if step['run'] not in ('cp .env.example .env',INSTALL):
                script.append('echo CWCI_CHECK_STARTED')
            script.append((prefix+' '+step['run']).strip())
        expected=pest_signature(original) if sqlite else re.findall(r'##\[error\](?!Process completed)([^\r\n]+)',original)
        assert 'The operation was canceled' not in original
        rc=1 if 'Process completed with exit code 1' in original else 0
        assert side=='fault' or rc==0
        assert all('##[group]Run '+cmd in original for cmd in (expected_steps[:2] if sqlite else expected_steps))
        if not sqlite:
            assert CMD in original
        if sqlite:
            suites = [cmd for cmd in expected_steps if cmd.startswith('vendor/bin/pest ')]
            reached = [cmd for cmd in suites if '##[group]Run '+cmd in original]
            if (not reached or reached != suites[:len(reached)] or len(expected[0]) != len(reached)
                    or (not rc and reached != suites) or bool(expected[1]) != bool(rc)):
                raise ValueError('Missing original Pest stage or diagnostic: '+side+' '+member)
        else:assert bool(expected)==bool(rc)
        env_flags=[]
        for k,v in {**config.get('env',{}),**job_config.get('env',{})}.items():
            assert re.fullmatch(r'[A-Z_]+',k) and '$' not in v
            env_flags.extend(['-e',k+'='+v])
        with tempfile.TemporaryDirectory(dir=folder) as tmp:
            src=Path(tmp)/'source.tar'
            env=dict(os.environ,GIT_INDEX_FILE=str(Path(tmp)/'index'))
            git('read-tree',status['checkout'],env=env)
            if side=='repair':
                git('apply','--cached','--check',patch,env=env)
                git('apply','--cached',patch,env=env)
            tree=git('write-tree',env=env).decode().strip()
            assert tree==checkouts[side]
            with src.open('wb') as out:subprocess.run(['git','-C',source,'archive','--format=tar',tree],stdout=out,check=True)
            src.chmod(0o444)
            cli_setup="mkdir -p /tmp/ci-php; echo memory_limit=-1 > /tmp/ci-php/ci.ini; export PHP_INI_SCAN_DIR=:/tmp/ci-php; " if sqlite else ''
            command=['docker','run','--rm','--network=none','--pull=never','--read-only','--cap-drop=ALL',
                '--security-opt=no-new-privileges','--user',f'{os.getuid()}:{os.getgid()}','--memory=4g','--cpus=3','--cpuset-cpus='+','.join(map(str,sorted(os.sched_getaffinity(0))[:3])),'--pids-limit=256',
                '--tmpfs','/tmp:exec,size=2g,mode=1777','-v',str(src)+':/source.tar:ro',
                '-v',str(PHAR)+':/tools/composer.phar:ro','-v',str(NATIVE)+':/cache:ro',
                '-e','COMPOSER_DISABLE_NETWORK=1','-e','COMPOSER_CACHE_DIR=/cache','-e','HOME=/tmp/home',
                *env_flags,runtime['image'],'timeout','15m','sh','-ec',
                'mkdir -p /tmp/src /tmp/home /tmp/bin; cd /tmp/src; tar xf /source.tar; '
                'cp /tools/composer.phar /tmp/bin/composer; chmod 755 /tmp/bin/composer; export PATH=/tmp/bin:$PATH; '
                'composer --version | grep -F "2.11.2"; export COMPOSER_CACHE_READ_ONLY=1; '+cli_setup+'; '.join(script)]
            dest=folder/key/side/str(time.time_ns())
            dest.mkdir(parents=True)
            with (dest/'run.log').open('wb') as log:
                actual=subprocess.run(command,stdout=log,stderr=subprocess.STDOUT).returncode
        output=(dest/'run.log').read_text(errors='replace')
        messages=pest_signature(output) if sqlite else re.findall(r'::error[^\n]*?::([^\n\r]+)',output)
        confirmed='CWCI_CHECK_STARTED' in output and actual==rc and (expected==messages if sqlite else sorted(expected)==sorted(messages))
        result=dict(task=task_id,side=side,job=member,run=entry['run'],attempt=entry['attempt'],version=version,scope='single_job_calibration',image=runtime['image'],network='none',
                    tree=tree,php_cli_memory_limit='-1' if sqlite else 'image_default',workflow_sha256=sha(wf),expected_diagnostics=expected,actual_diagnostics=messages,
                    exit=actual,check_started='CWCI_CHECK_STARTED' in output,matched=confirmed,
                    patch_sha256=status['patch_sha256'] if side=='repair' else None,
                    log=str(dest/'run.log'),log_sha256=sha((dest/'run.log').read_bytes()))
        save(dest/'result.json',result)
        return result
    with ThreadPoolExecutor(2) as pool: results=list(pool.map(run,['fault','repair']))
    save(folder/key/'latest.json',results)
    return all(r['matched'] for r in results)


if __name__=='__main__':
    import argparse
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--sqlite',action='store_true')
    raise SystemExit(0 if compare(parser.parse_args().sqlite) else 1)
