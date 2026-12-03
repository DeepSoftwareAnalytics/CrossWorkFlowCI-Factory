FROM node@sha256:7c400d78797d8cbe3f6bb21d2227b86af4cd24b0014cc9f62ff989cc16de988e AS runtime0
FROM python@sha256:5f0cc9bc924d72614831d2b1575de5d7c4114609a0d42ca60dfc2f0abca10dd6 AS runtime1
FROM ghcr.io/astral-sh/uv@sha256:3362a526af7eca2fcd8604e6a07e873fb6e4286d8837cb753503558ce1213664 AS ecosystem0
FROM runtime0 AS toolchains
COPY --from=runtime0 /usr/local/ /opt/runtime/node-22/
COPY --from=runtime1 /usr/local/ /opt/runtime/python-3.12/
COPY --from=ecosystem0 /uv /uvx /opt/ecosystems/uv-0.6.14/bin/
WORKDIR /app
RUN mkdir -p /opt/frozen-go /opt/wheels /opt/go-mod /opt/npm-cache /opt/eco-cache /root/.m2 /root/.npm
RUN for f in /opt/runtime/python-3.12/bin/*; do [ -f "$f" ] && [ ! -L "$f" ] && head -c 2 "$f" | grep -q '^#!' && sed -i '1s|^#!/usr/local/bin/python.*|#!/opt/runtime/python-3.12/bin/python3|; 1s|^#!/opt/pypy/bin/pypy.*|#!/opt/runtime/python-3.12/bin/python3|' "$f" || true; done
RUN node_home=/opt/runtime/node-22 && node_version=$("$node_home/bin/node" -p process.versions.node) && cache="${XDG_CACHE_HOME:-$HOME/.cache}/node-gyp/$node_version" && test -f "$node_home/include/node/node.h" && mkdir -p "$cache" && ln -sfnT "$node_home/include" "$cache/include" && "$node_home/bin/node" -e 'const v=require(process.argv[1]).installVersion; if(!Number.isInteger(v))process.exit(1); console.log(v)' "$node_home/lib/node_modules/npm/node_modules/node-gyp/package.json" > "$cache/installVersion"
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
