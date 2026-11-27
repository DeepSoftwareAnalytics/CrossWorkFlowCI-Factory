"""Cheap checks on complete developer changes before CI evidence collection."""
from functools import lru_cache
import json
from pathlib import Path
import re

QUALIFYING_DIFFICULTIES = ('moderately_high', 'high')


# These are common standalone documentation, dependency and metadata files.
# Project-specific formats and extensionless scripts need inspection of their actual use.
NONCODE_NAMES = {
    'readme', 'license', 'copying', 'authors', 'changelog', '.gitignore',
    '.gitattributes', '.editorconfig', 'package-lock.json', 'composer.lock',
    'cargo.lock', 'poetry.lock', 'uv.lock', 'yarn.lock', 'pnpm-lock.yaml',
    'go.sum', 'go.mod', 'pyproject.toml', 'cargo.toml', 'package.json',
    'setup.cfg', 'pipfile', 'pipfile.lock', 'tsconfig.json', 'composer.json',
    'settings.yaml', 'settings.yml', 'settings.json', 'config.yaml',
    'config.yml', 'config.json', 'config.toml', 'pom.xml', 'gradle.properties',
}


def is_test_path(path):
    parts = Path(path).parts
    name = parts[-1]
    return (any(p in {'tests', 'test', '__tests__', 'spec', 'specs'} for p in parts[:-1])
            or name == 'conftest.py'
            or name.startswith('test_') and name.endswith('.py')
            or name.endswith(('_test.go', '_test.py', '_spec.rb', 'Test.java', 'Tests.java', 'Test.kt'))
            or re.search(r'\.(?:test|spec)\.(?:[cm]?[jt]sx?)$', name) is not None)


def lacks_project_code(paths):
    """Identify changes confined to recognizable non-code files. Test code is eligible."""
    paths = list(paths)
    for path in paths:
        if not path:
            return False
        name = Path(path).name.lower()
        if is_test_path(path) and name.endswith(('.json', '.snap', '.csv', '.txt', '.png', '.jsonl')):
            continue
        if (name not in NONCODE_NAMES and not name.endswith(('.md', '.rst', '.csv', '.tsv', '.png', '.jpg', '.jpeg', '.ico'))
                and not (name.startswith('requirements') and name.endswith('.txt'))):
            return False
    return bool(paths)


def comparison_lacks_project_code(files):
    paths = [file.get('filename') for file in files]
    paths.extend(file['previous_filename'] for file in files if file.get('previous_filename'))
    return lacks_project_code(paths)


def patch_size(text):
    sizes=[]; plus=minus=0; inside=False
    for line in text.splitlines()+['diff --git ']:
        if line.startswith(('diff --git ','@@ ')) or inside and line[:1] not in '+-':
            sizes.append(max(plus,minus));plus=minus=0
        if line.startswith('diff --git '): inside=False
        elif line.startswith('@@ '): inside=True
        elif inside and line[1:].strip():
            plus+=int(line.startswith('+'));minus+=int(line.startswith('-'))
    return sum(sizes)

def mechanical_import_paths(diff):
    # Require a one-for-one correction of relative paths in otherwise identical import statements.
    if re.search(r'^(?:rename |new file mode|deleted file mode|old mode|new mode)',diff,re.M):
        return False
    lines=[line for line in diff.splitlines() if line.startswith(('+','-')) and not line.startswith(('+++','---')) and line[1:].strip()]
    before=[line[1:] for line in lines if line[0]=='-']
    after=[line[1:] for line in lines if line[0]=='+']
    pattern=re.compile(r"""^(\s*import[^'"]*['"])((?:\.{1,2}/)+)([^'"]+)(['"];?\s*)$""")
    if not before or len(before)!=len(after):return False
    for a,b in zip(before,after):
        x,y=pattern.fullmatch(a),pattern.fullmatch(b)
        if not x or not y or x[2]==y[2] or (x[1],x[3],x[4])!=(y[1],y[3],y[4]):return False
    return True

def simple_patch(diff):
    if re.search(r'^(?:GIT binary patch|Binary files |old mode |new mode |rename |copy |new file mode |deleted file mode )', diff, re.M):
        return None
    if re.search(r'^@@ ', diff, re.M) and patch_size(diff) <= 2:
        return 'complete developer diff changes at most two effective lines'
    if mechanical_import_paths(diff):
        return 'only relative import depth changes'
    return None


def simple_comparison(files):
    """Incomplete GitHub patch previews cannot establish that a repair is small."""
    patches = []
    for file in files:
        hunk = file.get('patch', '')
        if not hunk.startswith('@@ ') or file.get('status') in ('renamed', 'added', 'removed'):
            return None
        changed = sum(line.startswith(('+', '-')) for line in hunk.splitlines())
        if changed != file.get('changes'):
            return None
        patches.append('diff --git a/file b/file\n' + hunk)
    diff = '\n'.join(patches)
    return simple_patch(diff)

@lru_cache(maxsize=4)
def _read_decisions(path, modified):
    return {(row['fault'], row['success']): row['reason'] for row in json.loads(path.read_text())
            if row.get('decision', row.get('status')) == 'excluded_simple'}


def known_simple(fault, repair):
    directory = Path(__file__).resolve().parent/'current-review'
    for name in ('difficulty-decisions.json', 'archive-review.json'):
        path = directory/name
        if path.is_file():
            reason = _read_decisions(path, path.stat().st_mtime_ns).get((fault, repair))
            if reason:
                return reason
    return None
