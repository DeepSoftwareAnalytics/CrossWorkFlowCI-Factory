"""Materialize Composer's native cache and a pinned PHP toolchain for offline calibration."""
import hashlib
import os
from pathlib import Path
import re
import subprocess
import tempfile

from collect import ROOT, load, save

OUT = ROOT / 'current-review'
CACHE = OUT / 'composer-inputs'
NATIVE = CACHE / 'native'
RUNTIME = OUT / 'image-inputs/php-shared'
BASES = {
    '8.4.27': 'sha256:3db89bf1e580bf2a2767ea5bdeb168f4f053bf275188a103744e97c47bf0edaa',
    '8.5.12': 'sha256:b5c8273216cb1928832d6e9b6d0565e0a411bb39505ee7d87226e88df4c8d756',
}


def materialize():
    index = {}
    covered = []
    for task in load(CACHE / 'status.json')['both_locks_materialized']:
        proof = load(CACHE / 'tasks' / task / 'locks.json')
        if proof['missing']:
            continue
        for side in proof['sides'].values():
            for item in side['packages']:
                if item['status'] != 'dist':
                    continue
                pkg = item['package']
                if not re.fullmatch(r'[a-z0-9_.-]+/[a-z0-9_.-]+', pkg) or '..' in pkg:
                    raise ValueError('Invalid package name')
                source = (CACHE / item['file']).resolve()
                if not source.is_relative_to((CACHE / 'dist').resolve()):
                    raise ValueError('Unexpected distribution path')
                reference = hashlib.sha1(item['original']['url'].encode()).hexdigest()
                rel = 'files/' + pkg + '/' + reference + '.zip'
                if rel in index:
                    if index[rel] != item['sha256']:
                        raise ValueError('Conflicting package bytes')
                    continue
                if hashlib.sha256(source.read_bytes()).hexdigest() != item['sha256']:
                    raise ValueError('Distribution checksum mismatch')
                dest = NATIVE / rel
                dest.parent.mkdir(parents=True, exist_ok=True)
                if dest.exists():
                    if not os.path.samefile(source, dest):
                        raise ValueError('Conflicting Composer cache entry')
                else:
                    os.link(source, dest)
                index[rel] = item['sha256']
        covered.append(task)
    save(NATIVE / 'manifest.json', dict(tasks=covered, files=index))
    return len(covered), len(index)


def prepare_runtime(version):
    base = BASES[version]
    tag = 'crossworkflowci/offline-php:' + version + '-v1'
    folder = RUNTIME / version
    folder.mkdir(parents=True, exist_ok=True)
    receipt = folder / 'runtime.json'
    def inspect(image):
        return subprocess.check_output(['docker','image','inspect',image,'--format','{{.Id}}'], text=True).strip()
    if receipt.exists() and inspect(tag) == load(receipt)['image']:
        return load(receipt)['image']
    assert inspect('php:' + version + '-cli-bookworm') == base
    dockerfile = """FROM %s
RUN sed -i 's@http://deb.debian.org@https://deb.debian.org@g' /etc/apt/sources.list.d/debian.sources && apt-get -o Acquire::Retries=2 update && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends libicu-dev libzip-dev libpng-dev libjpeg-dev libwebp-dev libfreetype6-dev libpq-dev unzip git && rm -rf /var/lib/apt/lists/*
RUN docker-php-ext-configure gd --with-freetype --with-jpeg --with-webp && docker-php-ext-install -j6 gd intl zip mysqli pdo_mysql pdo_pgsql bcmath pcntl && php -r 'exit(PHP_VERSION === "%s" && extension_loaded("zip") ? 0 : 1);'
""" % (base, version)
    env = dict(os.environ, DOCKER_BUILDKIT='0')
    with tempfile.TemporaryDirectory(dir=folder) as tmp:
        (Path(tmp) / 'Dockerfile').write_text(dockerfile)
        with (folder/'build.log').open('a') as log:
            subprocess.run(['docker','build','--pull=false','--tag',tag,tmp],env=env,
                           stdout=log,stderr=subprocess.STDOUT,timeout=1200,check=True)
    image = inspect(tag)
    result = subprocess.check_output(['docker','run','--rm','--network=none','--pull=never',
        '--read-only','--cap-drop=ALL','--security-opt=no-new-privileges','--user','65534:65534',
        image,'sh','-c','php -v && php -m && dpkg-query -W'], text=True)
    (folder/'packages.txt').write_text(result)
    save(receipt,dict(image=image,base=base,version=version,calibration_only=True,
                      dockerfile_sha256=hashlib.sha256(dockerfile.encode()).hexdigest()))
    return image
