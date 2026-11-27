"""Bind the final Git object printed by actions/checkout to its repository."""
import re

STAMP = r'(?:(?:\ufeff)?\d{4}-\d\d-\d\dT[\d:.]+Z )?'
SYNC = re.compile('^' + STAMP + r'Syncing repository: ([\w.-]+/[\w.-]+)\s*$', re.M)
BOUNDARY = re.compile('^' + STAMP + r'##\[group\](?:Run |Post )', re.M)
OBJECT = re.compile('^' + STAMP + r'\[command\](?:[^\r\n]*[/\\])?git(?:\.exe)? log -1 --format=%H\r?\n'
                    + STAMP + r'([a-f0-9]{40})\s*$', re.M)


def project_checkouts(log, repository):
    """Keep distinct project revisions ambiguous, excluding auxiliary checkout steps."""
    syncs = list(SYNC.finditer(log))
    if not syncs:
        # Some archived excerpts only contain the final checkout command.
        return sorted(set(OBJECT.findall(log)))
    revisions = set()
    for i, match in enumerate(syncs):
        if match[1].casefold() != repository.casefold():
            continue
        end = syncs[i+1].start() if i+1 < len(syncs) else len(log)
        step = BOUNDARY.search(log, match.end(), end)
        revisions.update(OBJECT.findall(log, match.end(), step.start() if step else end))
    return sorted(revisions)
