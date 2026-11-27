"""Find merged PRs whose independent failing checks recover over several commits."""
from collections import defaultdict
import gzip,json
from discover import scan,checks
from portable_history import original
from pathlib import Path

def collect(repo,metadata):
    rows=[]
    for pr in metadata['pullRequests']['nodes']:
        commits=[node['commit'] for node in pr['commits']['nodes']]
        lookup={x['oid']:x for x in commits}
        outcomes={k:checks(v) for k,v in lookup.items()}
        pairs=[]
        for child in reversed(commits):
            new=outcomes[child['oid']]
            if sum(r['verdict']=='SUCCESS' for r in new.values())<2:continue
            parent=child
            for distance in range(1,len(commits)):
                parents=parent['parents']['nodes']
                if len(parents)!=1 or parents[0]['oid'] not in lookup:break
                parent=lookup[parents[0]['oid']]
                if distance<2:continue
                old=outcomes[parent['oid']]
                changed=sorted(k for k in new.keys()&old.keys() if new[k]['verdict']=='SUCCESS' and old[k]['verdict']=='FAILURE')
                if len(changed)<2:continue
                pairs.append((len(changed),-distance,dict(pr=pr['url'],repo=repo,title=pr['title'],merged_at=pr['mergedAt'],language=(metadata.get('primaryLanguage') or {}).get('name'),stars=metadata['stargazerCount'],bad=parent['oid'],fix=child['oid'],distance=distance,before=[old[k] for k in changed],after=[new[k] for k in changed])))
        if pairs:rows.append(max(pairs,key=lambda p:p[:2])[2])
    return rows
def main():
    leads={};seen=set()
    for folder in (original,original/'portable-history'):
        for page in folder.glob('*/*.json.gz'):
            if page.resolve() in seen:continue
            seen.add(page.resolve())
            for row in collect(page.parent.name.replace('__','/'),json.loads(gzip.decompress(page.read_bytes()))):
                leads[row['pr']]=row
    direct={r['pr'] for r in json.loads(Path('cached-transitions.json').read_text())}
    Path('multicommit-leads.json').write_text(json.dumps(list(leads.values())))
    print(len(leads),'PRs across',len({r['repo'] for r in leads.values()}),'repos;',len(leads.keys()-direct),'additional PRs')
    byrepo=defaultdict(int)
    for k in leads.keys()-direct:byrepo[leads[k]['repo']]+=1
    print(sorted(byrepo.items(),key=lambda p:-p[1])[:90])
if __name__=='__main__':main()
