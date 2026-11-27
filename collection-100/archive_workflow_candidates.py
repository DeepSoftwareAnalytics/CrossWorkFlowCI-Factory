"""Preserve raw workflow-first candidate runs before retention expires."""
from concurrent.futures import ThreadPoolExecutor
import hashlib
import re
import sys
from zipfile import ZipFile

from collect import H,ROOT,api,load,save
from collect_episodes import archived
from pr_identity import binding,confirmed

def main(slug):
    report=load(ROOT/'recent-90d/workflow-first'/(slug.replace('/','__')+'.json'))
    data={}
    for candidate in report['materialized_leads']:
        pr=candidate['pr'];n=pr.rsplit('/',1)[1];name=slug.replace('/','__')+'-'+n
        for phase,sha,rs in [('fault',candidate['parent'],candidate['before']),('repair',candidate['child'],candidate['after'])]:
            for raw in rs:
                rid=raw['id']
                data[rid]=(name,n,phase,sha,raw)
    def capture(args):
        rid,(name,n,phase,sha,raw)=args
        base='repos/'+slug
        run=api(base+'/actions/runs/'+str(rid))
        pr=api(base+'/pulls/'+n)
        assert run['head_sha']==sha and run['event']=='pull_request' and run['path'].split('/')[-1] in report['workflows']
        assert binding(run,pr) in confirmed and run['conclusion']==raw['verdict'].lower()
        ep=H/'pending-episodes'/name
        record=archived(dict(run,repo=slug),ep)
        summaries={}
        if record['status']=='archived':
            path=ep/record['file']
            assert hashlib.sha256(path.read_bytes()).hexdigest()==record['sha256']
            with ZipFile(path) as z:
                for member in z.namelist():
                    if '/' in member or not member.endswith('.txt'):continue
                    text=z.read(member).decode(errors='replace')
                    diagnostics=[]
                    for line in text.splitlines():
                        clean=re.sub(r'\x1b\[[0-9;]*m','',line[29:]).strip()
                        if re.search(r'(WARN \(asciidoctor\)|ERROR \(asciidoctor\)|xref target not found|unresolved page alias|##\[error\]|\[ERROR\] (?:Tests run:|Failed to execute goal))',clean):
                            if len(diagnostics)<12:diagnostics.append(clean[:300])
                    summaries[member]=dict(bytes=len(text),diagnostics=diagnostics)
        return dict(task=name,pr=pr['html_url'],phase=phase,head=sha,path=run['path'],run=rid,archive=record,jobs=summaries)
    with ThreadPoolExecutor(6) as pool:
        rows=list(pool.map(capture,sorted(data.items())))
    root=ROOT/'recent-90d/workflow-first'
    save(root/(slug.replace('/','__')+'-archives.json'),rows)
    print(len({x['task'] for x in rows}),'PRs',sum(r['archive']['status']=='archived' for r in rows),'archived of',len(rows),flush=True)
if __name__=='__main__':main(sys.argv[1])
