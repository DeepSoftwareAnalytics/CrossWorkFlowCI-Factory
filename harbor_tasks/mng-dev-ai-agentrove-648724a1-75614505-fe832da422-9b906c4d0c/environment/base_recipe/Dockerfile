FROM python@sha256:5f0cc9bc924d72614831d2b1575de5d7c4114609a0d42ca60dfc2f0abca10dd6 AS runtime0
FROM ghcr.io/astral-sh/uv@sha256:96f40d3904aad8d0bd010539001d36c8e2188b981e1334471a90c4a1d93bb490 AS ecosystem0
FROM runtime0 AS toolchains
COPY --from=runtime0 /usr/local/ /opt/runtime/python-3.12/
COPY --from=ecosystem0 /uv /uvx /opt/ecosystems/uv-0.13.7/bin/
WORKDIR /app
RUN mkdir -p /opt/frozen-go /opt/wheels /opt/go-mod /opt/npm-cache /opt/eco-cache /root/.m2 /root/.npm
FROM toolchains AS warm
ADD fault.tar /build-wrong/
COPY warm-wrong.sh /tmp/warm-wrong.sh
RUN cd /build-wrong && bash /tmp/warm-wrong.sh
FROM toolchains
COPY --from=warm /opt/frozen-go/ /opt/frozen-go/
COPY --from=warm /opt/wheels/ /opt/wheels/
COPY --from=warm /opt/go-mod/ /opt/go-mod/
COPY --from=warm /opt/npm-cache/ /opt/npm-cache/
COPY --from=warm /opt/eco-cache/ /opt/eco-cache/
COPY --from=warm /root/.m2/ /root/.m2/
COPY cgroup-nproc /usr/local/bin/nproc
COPY harbor-cgroup-cpus.cjs /opt/harbor-cgroup-cpus.cjs
RUN chmod 755 /usr/local/bin/nproc && chmod 644 /opt/harbor-cgroup-cpus.cjs
ADD fault.tar /app/
COPY dependency-preflight.sh /opt/dependency-preflight.sh
