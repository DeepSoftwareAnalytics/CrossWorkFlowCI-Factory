"""Read the full merged PR size, independently of the selected repair-commit diff."""
from functools import lru_cache
from urllib.parse import urlsplit
from collect import api

MAX_CHANGED_FILES=15

@lru_cache(maxsize=4096)
def changed_files(pr_url):
    owner,repo,kind,number=urlsplit(pr_url).path.strip('/').split('/')
    if kind!='pull' or not number.isdigit():raise ValueError('Invalid PR URL')
    meta=api(f'repos/{owner}/{repo}/pulls/{number}')
    value=meta.get('changed_files')
    if type(value) is not int or value<0 or not meta.get('merged_at'):
        changed_files.cache_clear()
        return None
    return value

def size_status(count):
    if count is None:return 'unknown'
    return 'eligible' if count<=MAX_CHANGED_FILES else 'over_limit'
