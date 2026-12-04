FROM hardci-env:08bd2e4ee97838390c20
WORKDIR /app
COPY cgroup-nproc /usr/local/bin/nproc
COPY harbor-cgroup-cpus.cjs /opt/harbor-cgroup-cpus.cjs
RUN chmod 755 /usr/local/bin/nproc && chmod 644 /opt/harbor-cgroup-cpus.cjs
COPY ci_context /ci_context
RUN chmod -R a-w /ci_context
RUN find /app \( -name node_modules -o -name target -o -name .venv -o -name venv -o -name .nuxt -o -name .next -o -name vendor -o -name .git \) -prune -o -type f \( -name '*.db' -o -name '*.db-wal' -o -name '*.db-shm' -o -name '*.db-journal' -o -name '*.sqlite*' -o -name '*.wal' -o -name '*.shm' -o -name '*.pid' \) -print 2>/dev/null | sed 's|^/app/||' | sort > /opt/.cwci-initial-artifacts.txt || true
