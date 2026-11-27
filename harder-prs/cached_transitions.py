"""Reanalyse archived PR timelines including format and lint workflows without API requests."""
import gzip,json,re
from pathlib import Path
import discover
from portable_history import original

def collect():
    rows={};pages=set()
    for group in (original,original/'portable-history'):
        for page in group.glob('*/*.json.gz'):
            if page.resolve() in pages:continue
            pages.add(page.resolve())
            v=json.loads(gzip.decompress(page.read_bytes()))
            for r in discover.scan(page.parent.name.replace('__','/'),v):
                rows[(r['pr'],r['parent'],r['child'],r['type'])]=r
    print(len(rows),'transitions;',len({r['pr'] for r in rows.values()}),'distinct PRs')
    Path('cached-transitions.json').write_text(json.dumps(list(rows.values())))
if __name__=='__main__':collect()
