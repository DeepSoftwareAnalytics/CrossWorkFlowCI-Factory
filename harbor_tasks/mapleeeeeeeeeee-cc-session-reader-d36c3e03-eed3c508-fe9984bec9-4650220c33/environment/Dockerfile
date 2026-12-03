FROM hardci-env:02c3d74df9b00fb385d5
WORKDIR /app
COPY cgroup-nproc /usr/local/bin/nproc
COPY harbor-cgroup-cpus.cjs /opt/harbor-cgroup-cpus.cjs
RUN chmod 755 /usr/local/bin/nproc && chmod 644 /opt/harbor-cgroup-cpus.cjs
COPY ci_context /ci_context
