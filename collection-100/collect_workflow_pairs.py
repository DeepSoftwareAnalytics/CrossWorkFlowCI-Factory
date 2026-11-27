"""Discover bounded workflow pairs in parallel, forwarding each ready batch to the archive coordinator."""
import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
import csv
from pathlib import Path
import subprocess
import sys
from tempfile import mkdtemp

from collect import ROOT, api, load, save
from early_screen import early_screen
from fast_archive import FAST
from replay_inventory import platform
from workflow_pair_discovery import collect_project


def screen(pair, dest):
    from collections import Counter
    slug = pair[0]
    known = {row['pr'].casefold() for row in csv.DictReader((FAST.parent/'catalog.csv').open())}
    known.update(row['pr'].casefold() for row in load(FAST.parent/'combined-manifest.json')['supplemental_candidates'])
    known.update(key for key,row in load(FAST/'archive-results.json').items() if row.get('status')!='error')
    leads = collect_project(pair,enrich=False,output=dest/'historical.json')
    queue = []
    outcomes = Counter()
    for row in leads:
        key = row['pr'].casefold()
        if key in known:
            outcomes['previously screened'] += 1
            continue
        status,_ = early_screen(row)
        if status=='qualified':
            ids = {run['id'] for run in row['before']+row['after']}
            pages = [api(f'repos/{slug}/actions/runs/{rid}/jobs?per_page=100') for rid in ids]
            if any(not page.get('jobs') or page['total_count']>len(page['jobs']) for page in pages):
                status = 'requires full job inventory'
            elif {platform(j) for page in pages for j in page['jobs'] if j['conclusion']!='skipped'} != {'linux'}:
                status = 'requires additional platform'
        outcomes[status] += 1
        if status=='qualified':
            queue.append(row)
            known.add(key)
        save(dest/'leads.json',queue)
    save(dest/'leads.json',queue)
    save(dest/'screen.json',dict(pairs=len(leads),outcomes=outcomes))


def search(pair, dest, timeout):
    dest.mkdir()
    with (dest/'search.log').open('w') as log:
        subprocess.run([sys.executable,__file__,'--screen',str(dest),'--pair',*pair],
                       stdout=log,stderr=subprocess.STDOUT,timeout=timeout,check=True)
    return load(dest/'leads.json')


def archive(dest):
    with (dest/'archive.log').open('w') as log:
        subprocess.run([sys.executable,'-u',str(ROOT/'fast_archive.py'),str(dest/'leads.json')],
                       stdout=log,stderr=subprocess.STDOUT,check=True)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--pair',nargs=3,metavar=('REPO','WORKFLOW_A','WORKFLOW_B'),required=True,action='append')
    parser.add_argument('--workers',type=int,default=6)
    parser.add_argument('--search-seconds',type=int,default=180)
    parser.add_argument('--screen',type=Path,help=argparse.SUPPRESS)
    args=parser.parse_args()
    if args.screen:
        screen(args.pair[0],args.screen)
        return
    if args.search_seconds<1 or not 1<=args.workers<=16:
        parser.error('positive search timeout and 1–16 search workers required')
    parent=Path(mkdtemp(dir=FAST,prefix='pair-search-'))
    print('Search results:',parent,flush=True)
    with ThreadPoolExecutor(args.workers) as searches, ThreadPoolExecutor(1) as writer:
        jobs={}
        for idx,pair in enumerate(args.pair):
            dest=parent/str(idx)
            jobs[searches.submit(search,pair,dest,args.search_seconds)]=(pair,dest)
        archives={}
        for job in as_completed(jobs):
            pair,dest=jobs[job]
            try:
                rows=job.result()
            except (subprocess.SubprocessError,OSError) as exc:
                save(dest/'hold.json',dict(pair=pair,reason=str(exc)))
                print('Deferred',pair,str(exc),flush=True)
                continue
            print(pair,load(dest/'screen.json'),flush=True)
            if rows:
                archives[writer.submit(archive,dest)]=dest
        for job in as_completed(archives):
            try: job.result()
            except (OSError,subprocess.SubprocessError) as exc:
                save(archives[job]/'archive-hold.json',dict(reason=str(exc)))


if __name__=='__main__': main()
