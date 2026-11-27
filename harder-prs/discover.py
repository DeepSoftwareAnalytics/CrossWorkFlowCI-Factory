"""Collect merged PR timelines and look for transitions between independent CI workflows."""
import github_read
import argparse
import concurrent.futures as cf
import gzip
import json
from pathlib import Path
import re
import subprocess
import time

ROOT=Path(__file__).resolve().parent
CACHE=Path('/tmp/crossworkflow-hard-public');CACHE.mkdir(exist_ok=True)
REPOS="""duckdb/duckdb pandas-dev/pandas numpy/numpy scipy/scipy scikit-learn/scikit-learn pola-rs/polars pytorch/pytorch huggingface/transformers apache/arrow apache/datafusion apache/iceberg apache/spark jax-ml/jax dask/dask sqlalchemy/sqlalchemy pydantic/pydantic pydantic/pydantic-core python/cpython sphinx-doc/sphinx astral-sh/ruff astral-sh/uv matplotlib/matplotlib docker/compose moby/moby cli/cli charmbracelet/lipgloss prometheus/prometheus grafana/grafana open-telemetry/opentelemetry-collector open-telemetry/opentelemetry-collector-contrib hashicorp/terraform opentofu/opentofu helm/helm gohugoio/hugo tailscale/tailscale gitea/tea biomejs/biome prettier/prettier vitejs/vite vitest-dev/vitest microsoft/TypeScript nodejs/node denoland/deno pnpm/pnpm eslint/eslint babel/babel webpack/webpack rollup/rollup angular/angular vuejs/core vercel/next.js tokio-rs/tokio rust-lang/cargo rust-lang/rust-analyzer sharkdp/bat maplibre/martin bevyengine/bevy clap-rs/clap rustls/rustls helix-editor/helix zigtools/zls ziglang/zig nlohmann/json curl/curl libgit2/libgit2 fmtlib/fmt catchorg/Catch2 protocolbuffers/protobuf grpc/grpc openssl/openssl ClickHouse/ClickHouse llvm/llvm-project neovim/neovim redis/redis ccache/ccache google/gson junit-team/junit-framework spring-projects/spring-framework gradle/gradle akka/akka-core scala/scala3 kotlin/kotlin JetBrains/kotlin elixir-lang/elixir ocaml/ocaml swiftlang/swift ruby/ruby rails/rails dotnet/runtime dotnet/aspnetcore dotnet/roslyn""".split()
QUERY="""query($o:String!,$n:String!,$cursor:String){repository(owner:$o,name:$n){stargazerCount primaryLanguage{name} pullRequests(first:35,after:$cursor,states:MERGED,orderBy:{field:CREATED_AT,direction:DESC}){pageInfo{endCursor hasNextPage} nodes{url title mergedAt changedFiles commits(last:12){nodes{commit{oid parents(first:2){nodes{oid}} messageHeadline checkSuites(first:30){nodes{conclusion workflowRun{event url workflow{name databaseId}}}}}}}}}}}"""
EXCLUDE=re.compile(r'lint|pre.?commit|autofix|format|spell|changelog|cla\b|label|license|dependenc(y|ies) review|codeql|scorecard|security scan|flawfinder|triage|notify|comment|stale|backport|assign|cla-assistant|auto.?merge|welcome|ossf|semgrep|policy|reviewdog|danger|greetings|commitlint|tide|workflow approval|upload coverage|codecov|sonar|semantic.?pr|pr.?title|codeowners|copilot|coderabbit|release.drafter|checkstyle|hygiene|thank|benchmark alert|coveralls|project board',re.I)
def checks(c):
    out={}
    for suite in c['checkSuites']['nodes']:
        w=suite.get('workflowRun')
        if not w or w['event']!='pull_request' or not w.get('workflow'): continue
        name=w['workflow']['name']; key=w['workflow']['databaseId']
        if EXCLUDE.search(name):continue
        rid=int(w['url'].split('/')[-1])
        if rid>out.get(key,{}).get('id',0):
            out[key]={'id':rid,'verdict':suite['conclusion'],'name':name,'url':w['url']}
    return out

def scan(repo,v):
    matches=[]
    for pr in v['pullRequests']['nodes']:
        nodes=[entry['commit'] for entry in pr['commits']['nodes']]
        seq={c['oid']:(c,checks(c)) for c in nodes}
        for idx,c in enumerate(nodes):
            parents=c['parents']['nodes']
            if len(parents)!=1 or parents[0]['oid'] not in seq:continue
            p=parents[0]['oid']; old=seq[p][1];new=seq[c['oid']][1];common=old.keys()&new.keys()
            up=[k for k in common if old[k]['verdict']=='FAILURE' and new[k]['verdict']=='SUCCESS']
            down=[k for k in common if old[k]['verdict']=='SUCCESS' and new[k]['verdict']=='FAILURE']
            if not up:continue
            types=[]
            if len(up)>=2:types.append(('multi_repair',up))
            if down:types.append(('swap',up+down))
            for kind,keys in types:
                good=None;good_runs=None
                if kind=='swap':
                    chain={c['oid']}
                    for n in nodes[idx+1:]:
                        if len(n['parents']['nodes'])!=1 or n['parents']['nodes'][0]['oid'] not in chain:continue
                        chain.add(n['oid']);wins=seq[n['oid']][1]
                        if all(k in wins and wins[k]['verdict']=='SUCCESS' for k in keys):
                            good=n['oid'];good_runs=[wins[k] for k in keys];break
                matches.append({'repo':repo,'pr':pr['url'],'title':pr['title'],'merged_at':pr.get('mergedAt'),'stars':v['stargazerCount'],'language':(v.get('primaryLanguage') or {}).get('name'),'type':kind,'parent':p,'child':c['oid'],'message':c['messageHeadline'],'before':[old[k] for k in keys],'after':[new[k] for k in keys],'later_green':good,'later_runs':good_runs})
    return matches

def fetch(repo,pages):
    cursor=None;pr_count=0;all_hits=[];slug=repo.replace('/','__');d=CACHE/slug;d.mkdir(exist_ok=True)
    for i in range(pages):
        dest=d/f'{i}.json.gz'
        if dest.exists():v=json.loads(gzip.decompress(dest.read_bytes()))
        else:
            args=['gh','api','graphql','-f','query='+QUERY,'-f','o='+repo.split('/')[0],'-f','n='+repo.split('/')[1]]
            if cursor:args+=['-f','cursor='+cursor]
            try:
                res=github_read.run(args,capture_output=True,text=True,timeout=45)
                if res.returncode:
                    message=(res.stderr or res.stdout).strip()[:400]
                    (d/'request-error.json').write_text(json.dumps(dict(page=i,message=message,checked=time.time())))
                    print(repo,'incomplete at page',i,message[:120],flush=True)
                    break
                v=json.loads(res.stdout)['data']['repository']
                if not v or v['stargazerCount']<=100:break
                dest.write_bytes(gzip.compress(json.dumps(v).encode()))
            except (subprocess.TimeoutExpired,TypeError,ValueError) as err:
                (d/'request-error.json').write_text(json.dumps(dict(page=i,message=str(err)[:400],checked=time.time())))
                break
        all_hits+=scan(repo,v);pr_count+=len(v['pullRequests']['nodes']);info=v['pullRequests']['pageInfo'];cursor=info['endCursor']
        (d/'hits.json').write_text(json.dumps(all_hits))
        (d/'count').write_text(str(pr_count))
        if not info['hasNextPage']:break
    print(repo,pr_count,len({x['pr'] for x in all_hits}),flush=True)

if __name__=='__main__':
    a=argparse.ArgumentParser();a.add_argument('--pages',type=int,default=8);a.add_argument('repos',nargs='*');args=a.parse_args()
    with cf.ThreadPoolExecutor(7) as pool:list(pool.map(lambda r:fetch(r,args.pages),args.repos or REPOS))
