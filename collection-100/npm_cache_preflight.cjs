// Run with the target Node distribution and its bundled npm. Reads the cache without installing packages.
const fs = require('node:fs');
const path = require('node:path');
const crypto = require('node:crypto');
const { createRequire } = require('node:module');
const npmRequire = createRequire(fs.realpathSync(path.join(path.dirname(process.execPath), 'npm')));
const cacache = npmRequire('cacache');
const ssri = npmRequire('ssri');

function permits(rule, value) {
  if (!rule) return true;
  const list = Array.isArray(rule) ? rule : [rule];
  return !list.includes('!' + value) &&
    (list.includes('any') || list.includes(value) || list.every(item => item.startsWith('!')));
}

async function inspect(cache, locks) {
  const checked = new Map();
  const results = [];
  const libc = process.platform === 'linux'
    ? (process.report.getReport().header.glibcVersionRuntime ? 'glibc' : 'musl') : undefined;
  for (const lock of locks) {
    const bytes = fs.readFileSync(lock);
    const { packages } = JSON.parse(bytes);
    if (!packages) throw new Error('Expected npm lockfile v2/v3 with packages: ' + lock);
    const missing = [];
    const pinnedGit = [];
    let verified = 0;
    let otherPlatform = 0;
    for (const [name, dep] of Object.entries(packages)) {
      if (!name) continue;
      if (dep.optional && (!permits(dep.os, process.platform) || !permits(dep.cpu, process.arch) ||
          !permits(dep.libc, libc))) {
        otherPlatform++;
        continue;
      }
      let integrity = dep.integrity;
      if (!integrity) {
        const git = /^git\+ssh:\/\/git@github\.com\/([\w.-]+\/[\w.-]+)\.git#([a-f0-9]{40})$/.exec(dep.resolved || '');
        if (git) {
          const entry = await cacache.get.info(cache, 'pacote:tarball:github:' + git[1] + '#' + git[2]);
          if (entry) {
            integrity = entry.integrity;
            pinnedGit.push({ name, commit: git[2], cachedIntegrity: integrity });
          }
        }
      }
      if (!integrity) {
        missing.push({ name, reason: 'No verifiable cached input', resolved: dep.resolved });
        continue;
      }
      if (!checked.has(integrity)) {
        try {
          const stream = cacache.get.stream.byDigest(cache, integrity);
          await ssri.checkStream(stream, integrity);
          checked.set(integrity, null);
        } catch (error) {
          checked.set(integrity, error.code || error.message);
        }
      }
      if (checked.get(integrity)) missing.push({ name, reason: checked.get(integrity), integrity });
      else verified++;
    }
    results.push({ lock, sha256: crypto.createHash('sha256').update(bytes).digest('hex'),
      verified, otherPlatform, pinnedGit, missing });
  }
  return { platform: process.platform, arch: process.arch, libc, node: process.version, results };
}

const [cache, ...locks] = process.argv.slice(2);
if (!cache || !locks.length) throw new Error('Usage: node npm_cache_preflight.cjs NPM_CACHE LOCKFILE ...');
inspect(path.join(cache, '_cacache'), locks).then(report => {
  console.log(JSON.stringify(report, null, 2));
  process.exitCode = report.results.some(lock => lock.missing.length) ? 2 : 0;
}).catch(error => { console.error(error.message); process.exitCode = 1; });
