FROM hardci-env:d3404bf8173ed91899b7
WORKDIR /app
COPY cgroup-nproc /usr/local/bin/nproc
COPY harbor-cgroup-cpus.cjs /opt/harbor-cgroup-cpus.cjs
RUN chmod 755 /usr/local/bin/nproc && chmod 644 /opt/harbor-cgroup-cpus.cjs
COPY ci_context /ci_context
