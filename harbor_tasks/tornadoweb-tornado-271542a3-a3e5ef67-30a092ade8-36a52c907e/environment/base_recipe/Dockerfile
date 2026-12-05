FROM python@sha256:ee1a30c36c5cf43df939eb664489fb167e1bbe07cd884ea694054f6aff4dd9d9 AS runtime0
FROM node@sha256:2cf067cfed83d5ea958367df9f966191a942351a2df77d6f0193e162b5febfc0 AS agent_node
FROM runtime0 AS toolchains
COPY --from=runtime0 /usr/local/ /opt/runtime/python-3.13/
COPY --from=agent_node /usr/local/bin/node /opt/agent-node/bin/node
COPY --from=agent_node /usr/local/lib/node_modules /opt/agent-node/lib/node_modules
WORKDIR /app
RUN mkdir -p /opt/frozen-go /opt/wheels /opt/go-mod /opt/go-build-cache /opt/cargo-target /opt/npm-cache /opt/eco-cache /root/.m2 /root/.npm
RUN ln -sf /opt/agent-node/lib/node_modules/npm/bin/npm-cli.js /opt/agent-node/bin/npm && ln -sf /opt/agent-node/lib/node_modules/npm/bin/npx-cli.js /opt/agent-node/bin/npx && chmod 755 /opt/agent-node/bin/node /opt/agent-node/bin/npm /opt/agent-node/bin/npx && ([ -x /usr/local/bin/node ] || ln -sf /opt/agent-node/bin/node /usr/local/bin/node) && ([ -x /usr/local/bin/npm ] || ln -sf /opt/agent-node/bin/npm /usr/local/bin/npm) && ([ -x /usr/local/bin/npx ] || ln -sf /opt/agent-node/bin/npx /usr/local/bin/npx)
RUN for f in /opt/runtime/python-3.13/bin/*; do [ -f "$f" ] && [ ! -L "$f" ] && head -c 2 "$f" | grep -q '^#!' && sed -i '1s|^#!/usr/local/bin/python.*|#!/opt/runtime/python-3.13/bin/python3|; 1s|^#!/opt/pypy/bin/pypy.*|#!/opt/runtime/python-3.13/bin/python3|' "$f" || true; done
RUN sed -i 's|http://deb.debian.org/debian-security|http://mirrors.aliyun.com/debian-security|g; s|http://deb.debian.org/debian|http://mirrors.aliyun.com/debian|g; s|https://deb.debian.org/debian-security|http://mirrors.aliyun.com/debian-security|g; s|https://deb.debian.org/debian|http://mirrors.aliyun.com/debian|g' /etc/apt/sources.list /etc/apt/sources.list.d/*.sources /etc/apt/sources.list.d/*.list 2>/dev/null || true && env -u http_proxy -u https_proxy -u HTTP_PROXY -u HTTPS_PROXY -u all_proxy -u ALL_PROXY apt-get -o Acquire::Retries=5 update && env -u http_proxy -u https_proxy -u HTTP_PROXY -u HTTPS_PROXY -u all_proxy -u ALL_PROXY apt-get install -y --no-install-recommends bc ca-certificates curl file git jq procps unzip zip && rm -rf /var/lib/apt/lists/*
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
RUN cd /app && rm -rf .git && git init -q --template= . && git -c core.hooksPath=/dev/null add -A && git -c core.hooksPath=/dev/null -c commit.gpgSign=false -c user.name=Baseline -c user.email=baseline@localhost commit -qm baseline --allow-empty
COPY dependency-preflight.sh /opt/dependency-preflight.sh
