"""Record log- and checkout-backed reasons for withholding an observed red/green swap."""
from pathlib import Path
import gzip
import re
import subprocess
from collect import ROOT,H,load,save

def examine():
    out=ROOT/'recent-90d'
    records={}
    name='doctrine__orm-12728'
    folder=ROOT/'tasks'/name
    ep=H/'pending-episodes'/name
    t=load(folder/'task.json');checks=load(ep/'checkout-evidence.json')
    repo=H/'sources/doctrine__orm'
    def git(*args):return subprocess.check_output(['git','-C',repo,*args],text=True).strip()
    c=t['commits'];changed=git('diff','--name-only',c['fault'],c['partial']).splitlines()
    assert changed==['.github/workflows/phpbench.yml']
    merges={s:next(iter({x['actual_sha'] for x in a})) for s,a in checks.items()}
    assert all(len({x['actual_sha'] for x in a})==1 for a in checks.values())
    diff=git('diff','-U0',merges['fault'],merges['partial'],'--','composer.json')
    assert '"phpstan/phpstan": "2.2.14"' in diff and '"phpstan/phpstan": "2.3.5"' in diff
    files=git('diff','--name-only',merges['fault'],merges['partial']).splitlines()
    records[name]=dict(status='hold_causal_claim',reason='The PR-head delta changes only phpbench.yml. The actual merged checkouts also change PHPStan 2.2.14 to 2.3.5, the static-analysis runner, hydrator source, and phpstan-baseline.neon.',pr_head_delta=changed,runner_checkouts=merges,actual_changed_paths=files,checkout_evidence='../../harder-prs/pending-episodes/'+name+'/checkout-evidence.json')
    for name,code in [('OpenAPITools__openapi-generator-25713',429),('OpenAPITools__openapi-generator-25359',403)]:
        t=load(ROOT/'tasks'/name/'task.json');found=[]
        for l in t['execution_logs']:
            if l['phase']!='partial' or not l['file'].endswith('.gz'):continue
            with gzip.open(ROOT/'tasks'/name/l['file'],'rt',errors='replace') as f:
                for i,line in enumerate(f,1):
                    if 'repo.maven.apache.org' in line and re.search(rf'(?:status code:|http status:)\s*{code}\b',line,re.I):
                        found.append(dict(source_file=f"../tasks/{name}/{l['file']}",line=i,job_id=l['job_id'],excerpt=line.strip()[:950]));break
        assert found
        records[name]=dict(status='hold_causal_claim',reason=f'Intermediate failure is a Maven Central HTTP {code} response downloading an artifact. A cross-workflow source regression is unproven.',evidence=found)
    name='openstreetmap__id-tagging-schema-3069'
    folder=ROOT/'tasks'/name
    delta=[l for l in (folder/'developer-fix.patch').read_text().splitlines() if l.startswith(('+','-')) and not l.startswith(('+++','---'))]
    assert len(delta)==2 and delta[0][1:]+','==delta[1][1:]
    records[name]=dict(status='difficulty_control',reason='The entire developer fix adds one comma. The two historical workflows both reported a JSON parse error.',evidence='../tasks/'+name+'/task.json')
    name='hashicorp__hcl-836'
    proof=ROOT/'tasks'/name/'generation-regression.json'
    if proof.exists():
        assert load(proof)['identical_unified_diff']
        records[name]=dict(status='difficulty_control',reason='Genuine induced regression reproduced using the original generator. The fix only changes copyright years in the generated file and its generator.',evidence='../tasks/'+name+'/generation-regression.json')
    for name, tag, reason in [
        ('r-lib__lintr-3132', 'r_parse_error', 'The eight workflows fail while parsing the same R file. The entire patch removes a single backslash before a documentation comment.'),
        ('babel__babel-18696', 'prettier_check', 'Both workflow jobs fail Prettier on the same three plugin files. The developer patch only joins lines.'),
        ('scala__scala3-27320', 'artifact_http_failure', 'Two workflows expose compiler failures. A third failed because the dependency registry returned HTTP 502 for a sources JAR. Attribute this third failure separately.'),
        ('OpenAPITools__openapi-generator-25762', 'gradle_module_not_found', 'The sample builds report unresolved Maven coordinates. Applying the complete developer patch reconstructs the reference checkout but does not by itself explain why the dependency downloads recovered.'),
    ]:
        folder=ROOT/'tasks'/name
        task=load(folder/'task.json')
        from classify_failed_steps import scan
        found=[d for d in scan(folder,task)['diagnostics'] if d['label']==tag and d['phase']=='fault']
        files=sorted({d['workflow'] for d in found})
        assert files, name
        patch=(folder/'developer-fix.patch').read_text().splitlines()
        delta=[l for l in patch if l.startswith(('+','-')) and not l.startswith(('+++','---'))]
        if name=='r-lib__lintr-3132':
            assert len(files)==8 and len(delta)==2 and delta[0][2:]==delta[1][1:] and delta[0][1]==chr(92)
        elif name=='babel__babel-18696':
            assert len(files)==2 and len(task['developer_patch']['changed_file_headers'])==3
            chunks=lambda sign: ''.join(''.join(l[1:].split()) for l in delta if l.startswith(sign))
            assert chunks('+')==chunks('-')
        records[name]=dict(status='difficulty_control' if name in ('r-lib__lintr-3132','babel__babel-18696') else 'hold_causal_claim',
                           reason=reason, patch_sha256=task['developer_patch']['sha256'],
                           evidence=[{k:d[k] for k in ('run_id','job_id','workflow','source_file','line','evidence')} for d in found])
    name='hanami__hanami-1625'
    calibrated=ROOT/'tasks'/name/'stability.json'
    if calibrated.is_file():
        assert load(calibrated)['difficulty']=='not_high'
        records[name]=dict(status='difficulty_control',reason=load(calibrated)['difficulty_reason'],evidence='../tasks/'+name+'/stability.json')
    name='redis__jedis-4729'
    evidence=ROOT/'tasks'/name/'historical-transition/doctest-causal-review.json'
    if evidence.is_file() and load(evidence)['hold_causal_claim']:
        records[name]=dict(status='hold_causal_claim',workflow='.github/workflows/doctests.yml',
            reason='The historical intermediate QueryRangeExample failure did not repeat consistently on its original checkout and Linux/amd64 Redis service image.',
            evidence='../tasks/'+name+'/historical-transition/doctest-causal-review.json')
    for name,version,count in [('apache__sedona-3374','1.21.0-datasyslab-2',4),('apache__sedona-3373','1.21.0-datasyslab-1',3)]:
        folder=ROOT/'tasks'/name
        attempt_index=folder/'retry-history/archived-log-index.json'
        if attempt_index.is_file():
            import hashlib
            from zipfile import ZipFile
            by_run={}
            target=load(folder/'task.json')['commits']['repair']
            missing='Could not find artifact org.datasyslab:jts-io-patch:jar:'+version
            for a in load(attempt_index):
                assert a['head']==target and a['phase']=='repair'
                archive=folder/a['file']
                assert hashlib.sha256(archive.read_bytes()).hexdigest()==a['sha256']
                with ZipFile(archive) as z:
                    witnesses=[]
                    for member in z.namelist():
                        if '/' in member or not member.endswith('.txt'):continue
                        lines=z.read(member).decode(errors='replace').splitlines()
                        first=next(((i,l.strip()) for i,l in enumerate(lines,1) if missing in l),None)
                        if first:witnesses.append(dict(member=member,line=first[0],text=first[1]))
                by_run.setdefault(a['workflow'],[]).append(dict(run=a['run'],attempt=a['attempt'],conclusion=a['conclusion'],
                     archive=a['file'],sha256=a['sha256'],missing_artifact=witnesses))
            assert len(by_run)==count
            for v in by_run.values():
                a,b=sorted(v,key=lambda x:x['attempt'])
                assert a['run']==b['run'] and a['conclusion']=='failure' and b['conclusion']=='success'
                assert a['missing_artifact'] and not b['missing_artifact']
            records[name]=dict(status='hold_causal_claim',reason=f'At the identical PR repair SHA, {count} workflows failed to resolve the same JTS dependency on attempt 1 and succeeded on attempt 2. The source patch alone does not account for this transition.',
                               repair=target,workflows=by_run)
    name='OSGeo__gdal-15529'
    folder=ROOT/'tasks'/name
    log=folder/'logs/github/job-133399126399.txt.gz'
    if log.is_file():
        rows=gzip.open(log,'rt',errors='replace').read().splitlines()
        snippets={needle:next(i for i,line in enumerate(rows,1) if needle in line) for needle in
                 ('@pytest.mark.network','http://download.osgeo.org/gdal/data/ehdr/elggll.bil','FAILED gdrivers/gdalhttp.py::test_http_3 - Failed','1 failed, 21652 passed')}
        proof=load(folder/'developer-tree-check.json')
        assert proof['published_patch_recreates_pr_repair_tree'] and not proof['recreates_exact_runner_repair']
        records[name]=dict(status='hold_causal_claim',reason='The newly red Linux job failed in a test opening an external HTTP raster. The developer patch recreates the PR-head tree, but applying it to the initial runner checkout yields a different tree from the historical repaired runner.',
                           job=133399126399,evidence='../tasks/'+name+'/'+str(log.relative_to(folder)),
                           line_numbers=snippets,checkout_check='../tasks/'+name+'/developer-tree-check.json')
    for name,job,reason,diagnostic in [
        ('open-telemetry__opentelemetry-cpp-4557',103299513793,
         'The Linux build stopped while retrieving a pinned upstream image. The Docker registry token service returned HTTP 500.',
         'unexpected status from POST request to https://auth.docker.io/token: 500 Internal Server Error'),
        ('open-telemetry__opentelemetry-cpp-4768',128140815888,
         'GitHub stopped the CMake-install job with a runner shutdown signal. Its red status does not demonstrate a compilation regression.',
         'The runner has received a shutdown signal.'),
        ('open-telemetry__weaver-1768',108247260872,
         'The container terminated before its readiness probe passed. Automatic removal discarded its stderr. The final workflow change retains the stopped container for diagnostics, so attribution of the original startup failure is still unproven.',
         'Error response from daemon: No such container: weaver-smoke')]:
        folder=ROOT/'tasks'/name
        log=folder/f'logs/github/job-{job}.txt.gz'
        if not log.is_file():continue
        with gzip.open(log,'rt',errors='replace') as stream:
            line=next(i for i,row in enumerate(stream,1) if diagnostic in row)
        t=load(folder/'task.json')
        assert any(l.get('job_id')==job and l['phase']=='partial' for l in t['execution_logs'])
        records[name]=dict(status='hold_causal_claim',reason=reason,job=job,evidence='../tasks/'+name+'/'+str(log.relative_to(folder)),
                           line=line,substring=diagnostic,patch_sha256=t['developer_patch']['sha256'])
    # Bind shared upstream failure signatures to every selected workflow on both revisions.
    for name, needles, reason in [
        ('vuepress__core-1730', ('ERR_PNPM_MINIMUM_RELEASE_AGE_VIOLATION',),
         'The e2e matrix, coverage and checks all stopped in pnpm installation on the release-age constraint. The workspace dependency policy change fixed that same gate.'),
        ('quarto-dev__quarto-1232', ('error TS2739', 'stoppable, onDidRequestStop'),
         'Extension packaging and the Positron API job both stopped compiling the same old-version panel fixture with the same missing properties. Separate runtime regressions have not been established.'),
        ('pydata__pydata-sphinx-theme-2582', ('Unexpected warning:', 'styling.rst:77:', 'Lexing literal_block'),
         'Both workflows report the same Sphinx lexer warning. The original Ubuntu Firefox accessibility run also records 34 passing browser tests. The developer removed backticks from a single SCSS comment.')]:
        import hashlib
        from zipfile import ZipFile
        ep=H/'pending-episodes'/name
        if not (ep/'tested-commits.json').exists():continue
        assert load(ep/'tested-commits.json')['recreates_tested_repair_tree']
        runs=load(ep/'episode.json')['workflow_runs']
        observations={}
        for phase in ('fault','repair'):
            observations[phase]={}
            for run in runs[phase]:
                entry=run['logs'];archive=ep/entry['file']
                assert hashlib.sha256(archive.read_bytes()).hexdigest()==entry['sha256']
                assert run['conclusion']==('failure' if phase=='fault' else 'success')
                witnesses=[]
                with ZipFile(archive) as z:
                    for member in z.namelist():
                        if '/' in member or not member.endswith('.txt'):continue
                        lines=z.read(member).decode(errors='replace').splitlines()
                        for idx,line in enumerate(lines,1):
                            if all(n in line for n in needles):
                                witnesses.append(dict(member=member,line=idx,excerpt=line[:600]))
                                break
                assert bool(witnesses)==(phase=='fault'),(name,phase,run['workflow'])
                observations[phase][run['workflow']]=dict(run=run['run_id'],url=run['url'],archive=str(archive.relative_to(H.parent)),
                    archive_sha256=entry['sha256'],diagnostic_members=witnesses)
        assert observations['fault'].keys()==observations['repair'].keys()
        records[name]=dict(status='difficulty_control',reason=reason,workflows=observations,
                           exact_runner_tree_recreated=True,patch_sha256=load(ROOT/'tasks'/name/'developer-tree-check.json')['published_patch_sha256'])
    for name, status, reason, jobs in [
        ('datahub-project__datahub-21554','hold_causal_claim',
         'The two original failed steps record independent HTTP errors while retrieving existing packages. A later green CI run alone cannot attribute either service error to the Grafana source fix.',
         [(137945268705,'Received status code 429 from server: Too Many Requests'),
          (137946039998,'500 Internal Server Error) for url (https://libraries.cgr.dev/python-remediated/simple/wheel/')]),
        ('mermaid-js__mermaid-8828','difficulty_control',
         'Both failed jobs flag the same five no-console violations in scripts/triage-labels.mjs. The lint run additionally reports spell-check and regexp style diagnostics; the archived failures currently establish a common lint gate.',
         [(134375820710,'98:7'),(134375822212,'98:7')])
    ]:
        folder=ROOT/'tasks'/name;task=load(folder/'task.json');evidence=[]
        for job,needle in jobs:
            entry,=[v for v in task['execution_logs'] if v['phase']=='fault' and v['job_id']==job]
            path=folder/entry['file']
            with gzip.open(path,'rt',errors='replace') as stream:lines=stream.read().splitlines()
            if name.startswith('mermaid-js'):
                hits=[(i,l) for i,l in enumerate(lines,1) if 'Unexpected console statement' in l and 'no-console' in l and '##[error]' in l]
                assert len({re.search(r'(\d+:\d+)\s+error',l)[1] for i,l in hits})==5
                assert any('scripts/triage-labels.mjs' in l for l in lines)
            else:hits=[(i,l) for i,l in enumerate(lines,1) if needle in l]
            assert hits
            evidence.extend(dict(job=job,run=entry['run_id'],file=str(path.relative_to(ROOT)),line=i,excerpt=l[:700]) for i,l in hits[:5])
        assert len({v['run'] for v in evidence})==2
        records[name]=dict(status=status,reason=reason,evidence=evidence)
    save(out/'causal-review.json',records)
    print(len(records),'historical candidates retained outside the priority queue')
if __name__=='__main__':examine()
