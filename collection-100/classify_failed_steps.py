"""Identify concrete diagnostics inside the upstream step that actually failed."""
from collections import Counter
import csv
import gzip
import re
from collect import ROOT,load,save

RULES=[
 ('codespell_dictionary_match',r'^##\[error\]\./[^:]+:\d+: [\w-]+ ==> [\w-]+(?:, [\w-]+)*$'),
 ('rspec_expectation_failure',r'^Failure/Error:\s+expect\(.+\)\.to (?:eq|include|match|be)[( ]'),
 ('include_what_you_use_warning_budget',r'^include-what-you-use reported [1-9]\d* warning\(s\) exceeding the existing warning limit of \d+'),
 ('clang_tidy_warning_budget',r'^(?:##\[error\])?clang-tidy reported [1-9]\d* warning\(s\) exceeding the limit of \d+'),
 ('cppcheck_warning_count',r'^cppcheck reported [1-9]\d* warning\(s\)$'),
 ('bun_test_failure',r'^\(fail\) [^\r\n]+ \[\d+(?:\.\d+)?ms\]$'),
 ('mysql_identifier_length',r"^E\s+(?:sqlalchemy\.exc\.|asyncmy\.errors\.)OperationalError: .*\b1059, .{0,20}Identifier name '[^']+' is too long"),
 ('mkdocs_strict_navigation',r'^WARNING\s+-\s+The following pages exist in the docs directory, but are not included in the "nav" configuration:$'),
 ('pytest_case_exception',r'^FAILED\s+\S+\.py::.+? - (?:[\w.]+Error|[\w.]+Exception):\s*\S'),
 ('pyright_operator',r'\.pyi?:\d+:\d+ - error: .+ \(report[A-Za-z]+\)$'),
 ('pyrefly_incompatible_type',r'^ERROR .+ \[(?:bad-specialization|bad-argument-type|bad-assignment|bad-return)\]$'),
 ('go_missing_field_or_method',r'\.go:\d+:\d+: (?:unknown field \w+ in struct literal|[\w.]+ undefined \(type .+ has no field or method \w+)'),
 ('maven_test_case_failure',r'^\[ERROR\] [\w.$]+\.[\w$]+(?:\([^)]*\))?(?:\[\d+\])? -- Time elapsed: [\d.]+ s <<< (?:FAILURE|ERROR)!'),
 ('phpstan_unmatched_ignore',r'No error with identifier [\w.]+ is reported on line \d+\.'),
 ('symfony_missing_optional_package',r'LogicException: The [\w./-]+ package is required when the [\w.]+ config is set\.'),
 ('bundler_git_dependency',r"^Git error: command `git clone .*--single-branch --branch [\w./-]+ -- https://github\.com/"),
 ('rubocop_offense',r"^.+\.rb:\d+:\d+: [A-Z]: (?:\[Correctable\] )?[\w/]+: "),
 ('aggregate_check_failure',r'^##\[error\]Some checks have failed or timed out, please check the workflow run summary'),
 ('go_module_version',r'^Error: [1-9]\d* go\.mod file\(s\) are not in the target version'),
 ('duplicate_release',r'^already published at pub\.dev$'),
 ('npm_lock_drift',r"npm error (?:`npm ci` can only install packages when .* are in sync|Invalid: lock file.s \S+ does not satisfy|Missing: \S+ from lock file)"),
 ('missing_shell_tool',r'^/(?:usr/)?bin/sh: \d+: [A-Za-z0-9_-]+: not found$'),
 ('maven_reactor_cycle',r'The projects in the reactor contain a cyclic reference: Edge between'),
 ('antora_missing_target',r'(?:ERROR|WARN) \(asciidoctor\): target of (?:image|xref) not found: \S+'),
 ('asciidoc_listing_block',r'WARN \(asciidoctor\): unterminated listing block'),
 ('maven_invalid_yaml_doc_examples',r'Failed to execute goal .+:generate-doc-samples .+?: YAML examples in the documentation that do not validate \([1-9]\d*\):'),
 ('maven_unresolved_cross_references',r':xref-check .+? on project docs: Unresolved xrefs'),
 ('maven_yaml_schema_field',r':generate-yaml-deserializers .+? on project [\w-]+: Unrecognized field "[\w-]+" \(class [\w.]+\)'),
 ('dirty_worktree_paths',r'^modified:\s+(?:[\w.-]+/)*[\w.-]+$'),
 ('asciidoc_missing_attribute',r'WARN \(asciidoctor\): skipping reference to missing attribute: \w'),
 ('dependency_baseline',r'Runtime dependency baseline mismatch for [\w-]+ \([^)]*runtime-deps\.txt\)'),
 ('pixi_missing_environment',r"(?:The feature '[\w-]+' is not defined in the manifest|unknown environment '[\w-]+')"),
 ('go_assertion',r'^Error:\s+Error ".+" does not contain ".+"'),
 ('go_whitespace_lint',r'\.go:\d+:\d+: unnecessary trailing newline \(whitespace\)'),
 ('go_test_failure',r'^--- FAIL: Test\w+ \(\d+(?:\.\d+)?s\)'),
 ('go_modernize_lint',r'\.go:\d+:\d+: modernize:|^\* modernize: [1-9]\d*$'),
 ('r_test_failure',r"\[ FAIL [1-9]\d* \| WARN \d+ \| SKIP \d+ \| PASS \d+ \]|(?:Failure|Error) \('test-[\w.-]+\.R:\d+"),
 ('jest_failed_suite',r'^FAIL\s+\S+\.test\.[cm]?[jt]sx?(?:\s|$)'),
 ('rust_snapshot_panic',r"^thread '[A-Za-z0-9_:]+' (?:\(\d+\) )?panicked at .*/insta-[\d.]+/src/runtime\.rs:\d+:\d+:$"),
 ('nextest_timed_out',r'^Summary \[\s*[\d.]+s\] \d+ tests run: .+\b[1-9]\d* timed out(?:,|$)'),
 ('rustfmt_file_diff',r'^(?:##\[warning\])?Diff in .+\.rs:\d+:$'),
 ('rust_unused_import',r'^error: unused import: `[^`]+`'),
 ('dependent_job_failed',r'^Failed job count:\s+[1-9]\d*$'),
 ('repository_ci_readiness',r"^##\[error\]#\d+ isn't ready for running the CI in [\w.-]+/[\w.-]+\."),
 ('r_parse_error',r"\.R:\d+:\d+:\s*unexpected\s+(?:['‘][^'’]+['’]|symbol|numeric constant|end of input|end of line)"),
 ('prettier_check',r'^\[warn\] Code style issues found in [1-9]\d* files?\. Run Prettier with --write to fix\.'),
 ('gradle_module_not_found',r'^\s*> Could not find [\w.-]+:[\w.-]+:[\w.\-]*\.$'),
 ('artifact_http_failure',r'Server returned HTTP response code: (?:429|5\d\d) for URL: https://[\w./-]+\.(?:jar|pom)\b'),
 ('r_unused_namespace_objects',r"These objects are in the \{[A-Za-z0-9.]+\} namespace but don't have any usage: [A-Za-z.]"),
 ('pnpm_release_age',r'^Error: ERR_PNPM_MINIMUM_RELEASE_AGE_VIOLATION$'),
 ('sphinx_lexer_warning',r'^Unexpected warning: .+?\.rst:\d+: WARNING: Lexing literal_block'),
 ('dependency_constraint',r'Could not parse version constraint|requires? .+ should be a valid version constraint|ERR_PNPM_OUTDATED_LOCKFILE|ERR_PNPM_FROZEN_LOCKFILE_WITH_OUTDATED_LOCKFILE'),
 ('dependency_http_response',r'(?:Could not transfer|could not be resolved|Non-resolvable parent POM).*(?:status code:|HTTP Status:)\s*[45]\d\d'),
 ('rust_dependency_resolution',r'error: failed to select a version for `[a-zA-Z0-9_-]+`'),
 ('rust_dead_code',r'^(?:##\[error\])?error: (?:method|function|struct|field|constant|associated function) `[A-Za-z0-9_:]+` is never (?:used|read|constructed)'),
 ('rust_test_failure',r'^test [A-Za-z0-9_:]+ \.\.\. FAILED$|^FAIL \[\s*\d+\.\d+s\] [a-zA-Z0-9_-]+ [a-zA-Z0-9_:]+$'),
 ('typescript_compilation',r'RollupError: \[plugin typescript\] .+ TS\d{4}:'),
 ('pytest_collection',r'^ERROR \S+\.py - (?:DeprecationWarning|ImportError|ModuleNotFoundError):'),
 ('compiler_diagnostic',r'\.(?:c|cc|cpp|h|hpp)\(\d+\): (?:fatal )?error C\d{4}:'),
 ('runner_http_response',r'^##\[error\](?:Error: )?Unexpected HTTP response: (?:403|429|5\d\d)\b'),
 ('missing_runtime_api',r'(?:Call to undefined function|Undefined subroutine)\s+[\w\\:]+'),
 ('static_analysis_baseline',r'Ignored error pattern .{3,600}(?:was not matched|did not occur|is expected to occur)|^\s*##\[error\]Ignored error pattern #\^Method'),
 ('static_type_check',r'\.(?:pyi?|ts|tsx|js):\d+(?::\d+)?: (?:error:|error TS\d+)|\.(?:tsx?|jsx?)\(\d+,\d+\): error TS\d+|\.php:\d+:\d+: [A-Z][A-Za-z]+: .+'),
 ('compilation',r'(?:^|\s)error\[E\d{4}\]:|\.(?:c|h|cpp|hpp|go|cc|rs):\d+(?::\d+)?: (?:fatal )?error:|\.go:\d+:\d+: (?:undefined:|cannot use|not enough arguments|too many arguments)'),
 ('generated_file_mismatch',r'ERROR: Generated files are inconsistent\.'),
 ('broken_document_link',r'ERROR: [1-9]\d* dead links? found in '),
 ('psalm_unit_type_exception',r'^Psalm\\Exception\\CodeException: [A-Z][A-Za-z0-9]+ - [^:]{1,180}\.php:\d+:\d+ - \S'),
 ('composer_locked_version_conflict',r'^- Required package "[a-z0-9_.-]+/[a-z0-9_.-]+" is in the lock file as ".+?" but that does not satisfy your constraint'),
 ('composer_unstable_dependency',r'^- Root composer\.json requires [a-z0-9_.-]+/[a-z0-9_.-]+ .+ but it does not match your minimum-stability\.'),
 ('npm_workspace_hoisting',r'^Detected hoisted packages:$'),
 ('maven_formatter_validation',r'formatter-maven-plugin:[\w.-]+:validate .+File .+? has not been previously formatted\.'),
 ('javadoc_unknown_tag',r'\.java:\d+: error: unknown tag: [\w.-]+'),
 ('scalatest_case_failure',r'^- (?:Passed|Should|should|Fails|Check|Test) .{1,250} \*\*\* FAILED \*\*\*$'),
 ('rbs_style_violation',r'^(?:##\[error\])?RBS/[A-Za-z]+/[A-Za-z]+: \S'),
 ('generated_rbs_docs_changed',r'^diff --git a/(?:core|stdlib)/[\w./-]+\.rbs b/(?:core|stdlib)/[\w./-]+\.rbs$'),
 ('python_compiled_type_mismatch',r'^TypeError: [a-zA-Z_][\w.]+ object expected; got [a-zA-Z_][\w.]+$'),
 ('cdn_import_server_error',r"^error: Import 'https://cdn\.skypack\.dev/[^']+' failed: 5\d\d .+"),
 ('runtime_boundary_budget',r'^##\[error\]This PR raises runtime boundary counts that .+? does not accept yet\.'),
 ('test_assertion',r'AssertionError: \S|Failed asserting that .+|org\.opentest4j\.AssertionFailedError: \S'),
 ('lint_rule',r'\.(?:md|mdx):\d+(?::\d+)?\s+(?:error\s+)?MD\d{3}|PHPCBF CAN FIX THE [1-9]\d* MARKED SNIFF VIOLATIONS'),
]
RULES=[(k,re.compile(v,re.I)) for k,v in RULES]
ANSI=re.compile(r'\x1b\[[0-?]*[ -/]*[@-~]')
def scan(folder,t):
    runs={r['id']:r for r in t['workflow_runs'] if r['conclusion']=='failure'}
    hits={}
    for l in t['execution_logs']:
        if l['source']!='github_failed_job' or l['run_id'] not in runs:continue
        run=runs[l['run_id']]
        j=next((j for j in run['jobs'] if j['id']==l['job_id'] and j['conclusion']=='failure'),None)
        if not j:continue
        steps=[s for s in j['steps'] if s['conclusion']=='failure' and s.get('started_at') and s.get('completed_at')]
        with gzip.open(folder/l['file'],'rt',errors='replace') as f:
            for i,raw in enumerate(f,1):
                stamp,_,rest=raw.partition(' ')
                step=next((s for s in steps if s['started_at'][:19]<=stamp[:19]<=s['completed_at'][:19]),None)
                if not step:continue
                clean=ANSI.sub('',rest.strip())
                if len(clean)>2400 and clean.startswith('Unexpected warning: '):clean=clean[:2400]
                if not clean or len(clean)>2400 or clean.startswith(('##[group]','[command]','shell:','env:','Run ')):continue
                for category,rule in RULES:
                    if category=='rustfmt_file_diff' and step['name']!='Check Format':continue
                    if category=='generated_rbs_docs_changed' and step['name']!='Check if `rake annotate` has been executed':continue
                    if category=='dirty_worktree_paths' and step['name']!='Fail if there are uncommitted changes':continue
                    key=(l['run_id'],l['job_id'],category)
                    if key in hits or not rule.search(clean):continue
                    hits[key]=dict(label=category,method='diagnostic_in_failed_step',source_file=l['file'],line=i,run_id=l['run_id'],job_id=l['job_id'],workflow=run['workflow'],phase=run['phase'],step=step['name'],evidence=clean[:500])
    covered={h['run_id'] for h in hits.values()}
    return dict(all_failed_runs_classified=bool(runs) and set(runs)==covered,unclassified_failed_runs=sorted(set(runs)-covered),diagnostics=list(hits.values()))
def main(only_new=False, incomplete=False):
    out=ROOT/'recent-90d';index={}
    if (only_new or incomplete) and (out/'failed-step-review.json').exists():
        index=load(out/'failed-step-review.json')
    for row in csv.DictReader((out/'catalog.csv').open()):
        if only_new and row['id'] in index:continue
        folder=ROOT/'tasks'/row['id'];t=load(folder/'task.json')
        if incomplete and t['coverage']['failure_classification']=='present' and row['id'] in index:
            index[row['id']]['materials_after']=t['material_count']
            continue
        info=scan(folder,t)
        save(folder/'failed-step-diagnostics.json',info)
        index[row['id']]=dict(all_failed_runs_classified=info['all_failed_runs_classified'],unclassified_failed_runs=info['unclassified_failed_runs'],diagnostic_count=len(info['diagnostics']),materials_before=t['material_count'])
        if info['diagnostics']:
            t=load(folder/'task.json')
            t['failed_step_diagnostics']='failed-step-diagnostics.json'
            if info['all_failed_runs_classified'] and t['coverage']['failure_classification']!='present':
                t['coverage']['failure_classification']='present'
                t['failure_classification']+=info['diagnostics']
                t['material_count']=sum(v=='present' for v in t['coverage'].values())
            save(folder/'task.json',t)
        index[row['id']]['materials_after']=t['material_count']
    save(out/'failed-step-review.json',index)
    print('all eight',sum(i['materials_after']==8 for i in index.values()),'every failed run classified by this pass',sum(i['all_failed_runs_classified'] for i in index.values()),flush=True)
if __name__=='__main__':
    import argparse
    parser=argparse.ArgumentParser()
    mode=parser.add_mutually_exclusive_group()
    mode.add_argument('--only-new',action='store_true')
    mode.add_argument('--incomplete',action='store_true')
    args=parser.parse_args()
    main(args.only_new,args.incomplete)
