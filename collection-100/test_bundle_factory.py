import hashlib
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import bundle_factory as factory
from bundle_runtime import signature


class NativeCompilation(unittest.TestCase):
    def native_job(self):
        return {'runs-on':'ubuntu-24.04','container':'example/runtime:2',
                'steps':[{'uses':'actions/checkout@v4'},{'name':'First','run':'echo ready'},
                         {'name':'Test','run':'sh tests.sh'}]}

    def binding(self,side,image,code):
        log=('[command]/usr/bin/docker pull example/runtime:2\nDigest: '+image+'\n'
             '##[group]Run echo ready\n##[endgroup]\nready\n'
             '##[group]Run sh tests.sh\n##[endgroup]\n')
        log+=('broken\n##[error]Process completed with exit code 1.\n' if code else 'fixed\nPost job cleanup.\n')
        verdict='failure' if code else 'success'
        return ({'conclusion':verdict,'run':5 if code else 6,'attempt':1,'sha256':'f'*64},
                '1_Test.txt',{'conclusion':verdict,'steps':[{'conclusion':verdict}]},log)

    def compile(self,job,repair_image=None):
        img='sha256:'+'a'*64
        obs={'fault':self.binding('fault',img,1),'developer':self.binding('developer',repair_image or img,0)}
        row={'target_workflows':[{'workflow':'check.yml'}]}
        with patch.object(factory,'local_image',side_effect=lambda ref,pull:ref.split('@')[-1]):
            return factory.compile_cell(row,'check.yml','test',job,obs,None,{}, {},False)

    def test_multiple_shell_steps_and_observed_oracles(self):
        cell,images,script=self.compile(self.native_job())
        self.assertEqual(cell['observed']['fault']['signature'],{'0':'ready','1':'broken'})
        self.assertEqual(cell['observed']['developer']['signature'],{'0':'ready','1':'fixed'})
        self.assertIn('CWCI_STEP_1',script)
        self.assertEqual(len(images),1)

    def test_drift_or_unknown_action_blocks(self):
        with self.assertRaisesRegex(ValueError,'Runtime changed'):
            self.compile(self.native_job(),'sha256:'+'b'*64)
        job=self.native_job()
        job['steps'].append({'uses':'org/extra@v1'})
        with self.assertRaises(ValueError):self.compile(job)

    def test_matrix_inclusions_and_exclusions(self):
        pattern='$'+'{{ matrix.os }} / '+'$'+'{{ matrix.version }}'
        job=dict(name=pattern,strategy={'matrix':{'os':['linux','mac'],'version':['1','2'],
                 'exclude':[{'os':'mac','version':'1'}],'include':[{'os':'windows','version':'3'}]}})
        expanded=factory.expanded_jobs({'test':job})
        self.assertEqual({c['name'] for c in expanded.values()},{'linux / 1','linux / 2','mac / 2','windows / 3'})

    def test_service_is_pinned_and_options_are_restricted(self):
        digest='sha256:'+'d'*64
        s={'db':{'image':'postgres:17','options':'--health-cmd "pg_isready" --health-retries 3'}}
        log='[command]/usr/bin/docker pull postgres:17\nDigest: '+digest+'\n'
        with patch.object(factory,'local_image',return_value=digest):
            spec=factory.service_spec(s,log,False)
            self.assertEqual(spec['health'],['--health-cmd=pg_isready','--health-retries=3'])
            self.assertEqual(spec['image'],digest)
            s['db']['options']='--privileged'
            with self.assertRaisesRegex(ValueError,'Unsupported service option'):factory.service_spec(s,log,False)

    def test_image_digest_must_belong_to_the_requested_pull(self):
        with self.assertRaises(ValueError):
            factory.recorded_image('postgres:17','docker pull redis:8\nDigest: sha256:'+'f'*64)


class MatrixJobNames(unittest.TestCase):
    def test_literal_name_includes_axes_and_matches_archive_path(self):
        cells=factory.expanded_jobs({'build':{'name':'Build','strategy':{'matrix':{'sample':['src/a','src/b']}}}})
        names=['Build (src/b)','Build (src/a)']
        run={'jobs':[dict(id=i,name=n) for i,n in enumerate(names)]}
        entry={'jobs':['1_Build (src_a).txt','0_Build (src_b).txt']}
        bound=factory.job_bindings(cells,entry,run,'fault',{})
        self.assertEqual({cells[k]['name']:(jr['name'],m) for k,(jr,m) in bound.items()},
                         {n:(n,f'{i}_{n.replace("/","_")}.txt') for i,n in enumerate(names)})
        with self.assertRaisesRegex(ValueError,'inventory'):
            factory.job_bindings(cells,entry,{'jobs':run['jobs'][:1]},'fault',{})

    def test_truncation_requires_independent_evidence_for_both_joins(self):
        prefix='sample/'+'x'*95
        samples=[prefix+'-one',prefix+'-two']
        job={'name':'Build','strategy':{'matrix':{'sample':samples}},
             'steps':[{'uses':'org/build@v1','with':{'directory':'$'+'{{ matrix.sample }}'}}]}
        cells=factory.expanded_jobs({'build':job})
        name=next(iter(cells.values()))['name'][:97]+'...'
        starts=['2026-11-20T11:56:08','2026-11-20T11:56:09']
        runs=[dict(id=i,name=name,steps=[dict(number=1,name='Set up job',started_at=t+'Z')])
              for i,t in enumerate(starts)]
        files=[f'{i}_{factory.archive_label(name)}.txt' for i in (17,2)]
        logs={m:f"{t}.10Z Current runner version: '2'\n{t}.22Z ##[group]Run org/build@v1\n"
                f"{t}.23Z with:\n{t}.24Z   directory: {sample}\n{t}.25Z ##[endgroup]\n"
              for m,t,sample in zip(files,starts,samples)}
        with patch.object(factory,'log_for',side_effect=lambda e,m,c:logs[m]):
            def bind():
                return factory.job_bindings(cells,{'jobs':files[::-1]},{'jobs':runs[::-1]},'developer',{})
            result=bind()
            self.assertEqual({cells[k]['steps'][0]['with']['directory']:(jr['id'],m)
                              for k,(jr,m) in result.items()},dict(zip(samples,enumerate(files))))
            logs[files[1]]=logs[files[1]].replace(samples[1],samples[0])
            with self.assertRaisesRegex(ValueError,'Ambiguous matrix'):
                bind()
            logs[files[1]]=logs[files[1]].replace(samples[0],samples[1])
            runs[1]['steps'][0]['started_at']=runs[0]['steps'][0]['started_at']
            with self.assertRaisesRegex(ValueError,'Ambiguous matrix'):
                bind()


class RetainedControlsAndNames(unittest.TestCase):
    def test_explicit_offline_control_has_no_historical_repair_run(self):
        cell={'observed':{'fault':{'run':14,'signature':{'0':'checked'},'exit':0}}}
        expected=factory.control_expectation(cell,'missing')
        self.assertIsNone(expected['run'])
        self.assertEqual(expected['baseline_run'],14)
        self.assertEqual(expected['repair_history'],'missing')
        cell['observed']['fault']['exit']=1
        with self.assertRaises(ValueError):factory.control_expectation(cell,'missing')

    def test_include_addition_and_new_combination_have_distinct_naming(self):
        job={'strategy':{'matrix':{'os':['linux'],'cpu':['x64'],'include':[
            {'os':'linux','option':'strict'},{'cpu':'arm','os':'mac','version':'7'}]}}}
        bound=factory.expanded_jobs({'build':job})
        self.assertEqual({j['name'] for j in bound.values()},{'build (linux, x64)','build (arm, mac, 7)'})

    def test_event_expansion_and_skipped_matrix(self):
        event='$'+'{{ github.event_name }}'
        job={'strategy':{'matrix':{'jvm':['17','21'],'event':[event],
                                   'exclude':[{'event':'pull_request','jvm':'21'}]}}}
        doc={'jobs':{'build':job}}
        jobs=factory.endpoint_jobs(doc,{'event':'pull_request'},{'jobs':[]})
        self.assertEqual([j['name'] for j in jobs.values()],['build (17, pull_request)'])
        skipped={'id':11,'name':'build','conclusion':'skipped','steps':[]}
        jobs=factory.endpoint_jobs(doc,{'event':'pull_request'},{'jobs':[skipped]})
        self.assertEqual(factory.job_bindings(jobs,{'jobs':{}},{'jobs':[skipped]},'fault',{}),
                         {'build':(skipped,None)})

    def test_job_inventory_integrity(self):
        req={'head':'abc','run':12,'attempt':2}
        job=dict(id=8,head_sha='abc',run_id=12,run_attempt=2,status='completed')
        self.assertTrue(factory.verified_jobs(dict(total_count=1,jobs=[job]),req))
        for jobs in ([job,job],[dict(job,run_attempt=1)],[dict(job,head_sha='def')],[]):
            self.assertFalse(factory.verified_jobs(dict(total_count=len(jobs),jobs=jobs),req))


class JobDependencies(unittest.TestCase):
    def rules(self, jobs, fault, repair, review=None):
        endpoints = {side: ({'event': 'push', 'run': i, 'attempt': 1}, {})
                     for i, side in enumerate(('fault', 'developer'))}
        bindings = {side: {k: ({'id': i, 'conclusion': status}, None)
                           for i, (k, status) in enumerate(outcomes.items())}
                    for side, outcomes in [('fault', fault), ('developer', repair)]}
        return factory.execution_rules(jobs, endpoints, bindings, {} if review is None else review)

    def test_dependency_skip_then_reachable_test_with_matrix_fan_in(self):
        jobs = {'test': {'needs': 'build'}, 'build:a': {}, 'build:b': {}}
        fault = {'build:a': 'failure', 'build:b': 'success', 'test': 'skipped'}
        repair = dict.fromkeys(jobs, 'success')
        proof = {}
        rules = self.rules(jobs, fault, repair, proof)
        self.assertEqual(rules['test']['needs'], ['build:a', 'build:b'])
        self.assertEqual(proof['fault']['test']['blocked_by'], ['build:a'])
        self.assertNotIn('developer', proof)

    def test_cancel_and_unexplained_skip_are_held(self):
        for status in ('cancelled', 'skipped'):
            with self.subTest(status=status), self.assertRaises(ValueError):
                self.rules({'build': {}}, {'build': status}, {'build': 'success'})
        with self.assertRaisesRegex(ValueError, 'contradicts'):
            self.rules({'a': {}, 'b': {'needs': 'a'}}, {'a':'failure','b':'skipped'},
                       {'a':'success','b':'skipped'})

    def test_event_conditions_and_invalid_edges(self):
        self.assertFalse(factory.enabled_for_event({'if': "github.event_name == 'push'"}, 'pull_request'))
        self.assertFalse(factory.enabled_for_event({'if': 'false'}, 'push'))
        with self.assertRaises(ValueError):
            factory.enabled_for_event({'if': 'needs.build.outputs.enabled'}, 'push')
        for jobs in ({'a': {'needs': 'missing'}}, {'a': {'needs': 'a'}}):
            with self.assertRaises(ValueError):
                self.rules(jobs, {}, {})

    def test_skipped_matrix_uses_original_template_and_one_historical_id(self):
        job = dict(name='Run '+'$'+'{{ matrix.v }}', strategy={'matrix': {'v': ['1','2']}}, needs='build')
        per_side = {'fault': {'test': dict(job,name='Run')},
                    'developer': factory.expanded_jobs({'test':job})}
        record = ({'id': 7, 'conclusion': 'skipped'}, None)
        bindings = {'fault': {'test':record}, 'developer': dict.fromkeys(per_side['developer'],({'conclusion':'success'},'log'))}
        factory.expand_skipped_matrices(per_side,bindings,{'test':job})
        self.assertEqual(per_side['fault'],per_side['developer'])
        self.assertEqual(list(bindings['fault'].values()),[record,record])

    def test_replay_uses_actual_exit_for_each_side_and_workflow(self):
        from bundle_runtime import replay_side
        cells = []
        for wf, job, needs, fault in [('ci','test',['build'],None), ('lint','build',[],0), ('ci','build',[],1)]:
            cells.append(dict(workflow=wf,job=job,needs=needs,engine='shell',
                              observed={'fault':{'run':9, 'exit':fault,'status':'skipped' if fault is None else 'executed'},
                                        'developer':{'run':10,'exit':0}}))
        def replay(side, build_exit):
            executed = set()
            def run(case):
                cell, _ = case
                key = (cell['workflow'],cell['job'])
                executed.add(key)
                rc = build_exit if key == ('ci','build') else 0
                return dict(exit=rc, matched=rc==cell['observed'][side]['exit'])
            return replay_side(cells,side,2,run), executed
        rows, executed = replay('fault',1)
        self.assertEqual(executed,{('lint','build'),('ci','build')})
        self.assertTrue(all(r['matched'] for r in rows))
        rows, executed = replay('developer',0)
        self.assertEqual(len(executed),3)
        self.assertTrue(all(r['matched'] for r in rows))
        rows, executed = replay('developer',1)
        self.assertNotIn(('ci','test'),executed)
        self.assertFalse(rows[0]['matched'])
        rows, executed = replay('fault',0)
        self.assertIn(('ci','test'),executed)
        self.assertFalse(rows[0]['matched'])
