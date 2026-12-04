FROM crossworkflowci/jnosql-807:20261126-f1
WORKDIR /app
ADD --chown=0:0 source.tar /app/
COPY ci_context /ci_context
RUN find /app \( -name node_modules -o -name target -o -name .venv -o -name venv -o -name .nuxt -o -name .next -o -name vendor -o -name .git \) -prune -o -type f \( -name '*.db' -o -name '*.db-wal' -o -name '*.db-shm' -o -name '*.db-journal' -o -name '*.sqlite*' -o -name '*.wal' -o -name '*.shm' -o -name '*.pid' \) -print 2>/dev/null | sed 's|^/app/||' | sort > /opt/.cwci-initial-artifacts.txt || true
