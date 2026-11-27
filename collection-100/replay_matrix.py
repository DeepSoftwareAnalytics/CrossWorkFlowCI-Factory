"""Bind a recorded failed job to its logs on both sides before scheduling calibration."""
import hashlib
import re
from zipfile import ZipFile

from capture_manifest import read_entries


def member_name(member):
    name = re.fullmatch(r'\d+_(.+)\.txt', member)
    return name.group(1) if name else None


def archive_label(name):
    return name.translate(str.maketrans({'/':'_', ':':None, '>':None}))


def original_jobs(folder, row):
    archived = read_entries(folder/'actions/manifest.json')
    jobs, pending = [], []
    for target in row['target_workflows']:
        path = target['workflow']
        endpoints = {}
        for side, head, outcome in [('fault', row['fault'], 'failure'), ('repair', row['success'], 'success')]:
            matches = [r for r in archived if r['path'] == path and r['head'] == head
                       and r['side'] == side and r['conclusion'] == outcome
                       and (side != 'fault' or str(r['run']) == str(target['run']))]
            if len(matches) != 1:
                pending.append(dict(workflow=path, side=side, reason='missing or ambiguous run/attempt'))
                break
            entry = matches[0]
            archive = folder/'actions'/entry['archive']
            if hashlib.sha256(archive.read_bytes()).hexdigest() != entry['sha256']:
                raise ValueError('Archive checksum mismatch: '+str(archive))
            endpoints[side] = entry
        if len(endpoints) != 2:
            continue
        for failed in target['failed_jobs']:
            name = failed['name']
            label = archive_label(name)
            bindings, versions, reason = {}, {}, ''
            for side, entry in endpoints.items():
                found = [m for m in entry['jobs'] if member_name(m) == label]
                if len(found) != 1 or sum(archive_label(j['name']) == label
                                          for j in target['failed_jobs']) != 1:
                    reason = 'missing or ambiguous job log on '+side
                    break
                member = found[0]
                with ZipFile(folder/'actions'/entry['archive']) as z:
                    log = z.read(member).decode(errors='replace')
                cancelled = re.search(r'##\[error\]The operation was cancel(?:ed|led)', log, re.I)
                exit_codes = re.findall(r"##\[error\](?:Process completed|The process '[^'\r\n]+' failed) with exit code (\d+)\b", log)
                if cancelled or (side == 'fault' and not any(int(c) for c in exit_codes)) or (side == 'repair' and exit_codes):
                    reason = 'original job outcome unconfirmed on '+side
                    break
                version = re.findall(r'(?:Installed PHP |Updated to PHP )(\d+\.\d+\.\d+)', log)
                composer = re.findall(r'Added composer (\d+\.\d+\.\d+)', log)
                versions[side] = (version, composer)
                bindings[side] = dict(entry=entry, member=member)
            if reason or not failed.get('steps'):
                pending.append(dict(workflow=path, job=name, reason=reason or 'missing failed step'))
                continue
            job = dict(workflow=path, job=name, failed_steps=failed['steps'], bindings=bindings)
            cell = re.fullmatch(r'(PHPStan|SQLite) \((\d+\.\d+)\)', name)
            if row['repository']=='pelican/panel' and cell and versions['fault']==versions['repair']:
                php, composer = versions['fault']
                kind, minor = cell.groups()
                expected_path = '.github/workflows/'+('ci.yaml' if kind=='SQLite' else 'lint.yaml')
                if (path==expected_path and len(php)==1 and php[0].rsplit('.',1)[0]==minor
                        and composer==['2.11.2']):
                    job.update(kind=kind.lower(), version=php[0], key=kind.lower()+'-'+minor)
            jobs.append(job)
    return jobs, pending
