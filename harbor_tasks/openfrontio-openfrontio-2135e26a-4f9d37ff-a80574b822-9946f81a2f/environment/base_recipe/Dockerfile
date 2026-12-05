FROM node@sha256:cc20f01f0ea153efb1ec65804424f45637920784bba93874171d228c386fcb5f AS runtime0
FROM runtime0 AS toolchains
COPY --from=runtime0 /usr/local/ /opt/runtime/node-24/
WORKDIR /app
RUN mkdir -p /opt/frozen-go /opt/wheels /opt/go-mod /opt/go-build-cache /opt/cargo-target /opt/npm-cache /opt/eco-cache /root/.m2 /root/.npm
RUN node_home=/opt/runtime/node-24 && node_version=$("$node_home/bin/node" -p process.versions.node) && cache="${XDG_CACHE_HOME:-$HOME/.cache}/node-gyp/$node_version" && test -f "$node_home/include/node/node.h" && mkdir -p "$cache" && ln -sfnT "$node_home/include" "$cache/include" && "$node_home/bin/node" -e 'const v=require(process.argv[1]).installVersion; if(!Number.isInteger(v))process.exit(1); console.log(v)' "$node_home/lib/node_modules/npm/node_modules/node-gyp/package.json" > "$cache/installVersion"
RUN sed -i 's|http://deb.debian.org/debian-security|http://mirrors.aliyun.com/debian-security|g; s|http://deb.debian.org/debian|http://mirrors.aliyun.com/debian|g; s|https://deb.debian.org/debian-security|http://mirrors.aliyun.com/debian-security|g; s|https://deb.debian.org/debian|http://mirrors.aliyun.com/debian|g' /etc/apt/sources.list /etc/apt/sources.list.d/*.sources /etc/apt/sources.list.d/*.list 2>/dev/null || true && env -u http_proxy -u https_proxy -u HTTP_PROXY -u HTTPS_PROXY -u all_proxy -u ALL_PROXY apt-get -o Acquire::Retries=5 update && env -u http_proxy -u https_proxy -u HTTP_PROXY -u HTTPS_PROXY -u all_proxy -u ALL_PROXY apt-get install -y --no-install-recommends bc ca-certificates curl file git jq procps unzip zip && rm -rf /var/lib/apt/lists/*
RUN sed -i 's|http://deb.debian.org/debian-security|http://mirrors.aliyun.com/debian-security|g; s|http://deb.debian.org/debian|http://mirrors.aliyun.com/debian|g; s|https://deb.debian.org/debian-security|http://mirrors.aliyun.com/debian-security|g; s|https://deb.debian.org/debian|http://mirrors.aliyun.com/debian|g' /etc/apt/sources.list /etc/apt/sources.list.d/*.sources /etc/apt/sources.list.d/*.list 2>/dev/null || true && env -u http_proxy -u https_proxy -u HTTP_PROXY -u HTTPS_PROXY -u all_proxy -u ALL_PROXY apt-get -o Acquire::Retries=5 update && env -u http_proxy -u https_proxy -u HTTP_PROXY -u HTTPS_PROXY -u all_proxy -u ALL_PROXY apt-get install -y --no-install-recommends pkg-config libcairo2-dev libpango1.0-dev libjpeg-dev libgif-dev librsvg2-dev && rm -rf /var/lib/apt/lists/*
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
