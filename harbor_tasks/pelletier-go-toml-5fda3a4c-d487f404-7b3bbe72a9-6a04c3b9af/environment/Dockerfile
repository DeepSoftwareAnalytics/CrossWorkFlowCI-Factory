FROM hardci-env:d1bcc04a0f3fc1fd0db1
WORKDIR /app
COPY cgroup-nproc /usr/local/bin/nproc
COPY harbor-cgroup-cpus.cjs /opt/harbor-cgroup-cpus.cjs
RUN chmod 755 /usr/local/bin/nproc && chmod 644 /opt/harbor-cgroup-cpus.cjs
COPY ci_context /ci_context
