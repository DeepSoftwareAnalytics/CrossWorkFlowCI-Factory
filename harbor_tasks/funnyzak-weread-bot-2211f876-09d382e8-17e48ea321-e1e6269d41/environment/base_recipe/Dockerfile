FROM python@sha256:f72a86806f92fe13a49f49aeca1db0b19ea5cf4a0470b842a01b0e14314945b8 AS runtime0
FROM python@sha256:9884c17ef6d305098e3111a7d285941b247fadbd5e0292563b32f8c04bb8ebe0 AS runtime1
FROM python@sha256:5f0cc9bc924d72614831d2b1575de5d7c4114609a0d42ca60dfc2f0abca10dd6 AS runtime2
FROM runtime0 AS toolchains
COPY --from=runtime0 /usr/local/ /opt/runtime/python-3.10/
COPY --from=runtime1 /usr/local/ /opt/runtime/python-3.11/
COPY --from=runtime2 /usr/local/ /opt/runtime/python-3.12/
WORKDIR /app
RUN mkdir -p /opt/frozen-go /opt/wheels /opt/go-mod /opt/npm-cache /opt/eco-cache /root/.m2 /root/.npm
RUN for f in /opt/runtime/python-3.10/bin/*; do [ -f "$f" ] && [ ! -L "$f" ] && head -c 2 "$f" | grep -q '^#!' && sed -i '1s|^#!/usr/local/bin/python.*|#!/opt/runtime/python-3.10/bin/python3|; 1s|^#!/opt/pypy/bin/pypy.*|#!/opt/runtime/python-3.10/bin/python3|' "$f" || true; done
RUN for f in /opt/runtime/python-3.11/bin/*; do [ -f "$f" ] && [ ! -L "$f" ] && head -c 2 "$f" | grep -q '^#!' && sed -i '1s|^#!/usr/local/bin/python.*|#!/opt/runtime/python-3.11/bin/python3|; 1s|^#!/opt/pypy/bin/pypy.*|#!/opt/runtime/python-3.11/bin/python3|' "$f" || true; done
RUN for f in /opt/runtime/python-3.12/bin/*; do [ -f "$f" ] && [ ! -L "$f" ] && head -c 2 "$f" | grep -q '^#!' && sed -i '1s|^#!/usr/local/bin/python.*|#!/opt/runtime/python-3.12/bin/python3|; 1s|^#!/opt/pypy/bin/pypy.*|#!/opt/runtime/python-3.12/bin/python3|' "$f" || true; done
RUN sed -i 's|http://deb.debian.org/debian-security|http://mirrors.aliyun.com/debian-security|g; s|http://deb.debian.org/debian|http://mirrors.aliyun.com/debian|g; s|https://deb.debian.org/debian-security|http://mirrors.aliyun.com/debian-security|g; s|https://deb.debian.org/debian|http://mirrors.aliyun.com/debian|g' /etc/apt/sources.list /etc/apt/sources.list.d/*.sources /etc/apt/sources.list.d/*.list 2>/dev/null || true && env -u http_proxy -u https_proxy -u HTTP_PROXY -u HTTPS_PROXY -u all_proxy -u ALL_PROXY apt-get -o Acquire::Retries=5 update && env -u http_proxy -u https_proxy -u HTTP_PROXY -u HTTPS_PROXY -u all_proxy -u ALL_PROXY apt-get install -y --no-install-recommends bc file jq procps unzip zip && rm -rf /var/lib/apt/lists/*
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
COPY harbor-sudo /opt/harbor-sudo
RUN chmod 755 /usr/local/bin/nproc /opt/harbor-sudo && chmod 644 /opt/harbor-cgroup-cpus.cjs && ([ -x /usr/bin/sudo ] || ln -sf /opt/harbor-sudo /usr/local/bin/sudo)
ADD fault.tar /app/
COPY dependency-preflight.sh /opt/dependency-preflight.sh
