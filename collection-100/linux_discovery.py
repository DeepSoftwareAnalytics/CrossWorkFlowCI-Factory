"""Search more Linux-centric projects for real multi-workflow transitions and partial fixes."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import gzip
import json
import re
from collect import H,ROOT,save
from mine_recent import recent,check
import discover
from multicommit import collect as several
repo_names='''kubernetes-sigs/kustomize kubernetes-sigs/controller-runtime argoproj/argo-workflows argoproj/argo-cd fluxcd/flux2 helmfile/helmfile etcd-io/etcd prometheus/alertmanager prometheus/client_golang influxdata/telegraf VictoriaMetrics/VictoriaMetrics cockroachdb/pebble traefik/traefik open-telemetry/opentelemetry-go open-telemetry/opentelemetry-java open-telemetry/opentelemetry-python open-telemetry/opentelemetry-js apache/camel quarkusio/quarkus micronaut-projects/micronaut-core dagster-io/dagster PrefectHQ/prefect dbt-labs/dbt-core dbt-labs/dbt-adapters apache/airflow apache/superset mlflow/mlflow datahub-project/datahub apache/pulsar'''.split()
cache=discover.CACHE/'linux-workflow-search';cache.mkdir(exist_ok=True)
discover.CACHE=cache
# Keep meaningful lint, type and generated-file checks in the CI inventory.
discover.EXCLUDE=re.compile(r'pr.?title|(^|\W)cla($|\W)|automerge|auto.merge|triage|notify|backport|label|welcome|dependenc(y|ies) review|codeql|scorecard|security scan|copilot|codecov|changelog|spellcheck',re.I)
def search(slug, *, include_single=False):
    discover.fetch(slug,4)
    group=cache/slug.replace('/','__');out={}
    for p in group.glob('*.json.gz'):
        meta=json.loads(gzip.decompress(p.read_bytes()))
        if meta['stargazerCount']<=100:continue
        meta['pullRequests']['nodes']=[pr for pr in meta['pullRequests']['nodes'] if pr.get('changedFiles',0)<=15]
        candidates=discover.scan(slug,meta)+several(slug,meta)
        if include_single:
            from single_workflow import single_leads
            for pr in meta['pullRequests']['nodes']:
                candidates.extend(single_leads(slug,meta,pr,discover.checks))
        for r in candidates:
            if not recent(r.get('merged_at')) or re.search(r'vuln|security|CVE-|bypass|injection|exploit|arbitrary code execution|denial.of.service',r['title'],re.I):continue
            if r.get('type')!='single_candidate' and (r.get('type','multi_repair') not in ('multi_repair','swap') or len(r['before'])<2):continue
            if r.get('type')=='swap' and not r.get('later_green'):continue
            if 'parent' not in r:r=dict(r,parent=r['bad'],child=r['fix'],type='multi_repair')
            old=out.get(r['pr'])
            rank=lambda x:(len(x['before'])>=2,x.get('type')=='swap',len(x['before']))
            if not old or rank(r)>rank(old):out[r['pr']]=r
    return list(out.values())
def main():
    with ThreadPoolExecutor(5) as p:rows=[r for group in p.map(search,repo_names) for r in group]
    save(ROOT/'recent-90d/linux-discovery-leads.json',rows)
    print(len(rows),'new-search leads including',sum(r['type']=='swap' for r in rows),'historical swaps',flush=True)
    with ThreadPoolExecutor(4) as p:list(p.map(check,[r for r in rows if r['type']=='multi_repair']))
if __name__=='__main__':main()
