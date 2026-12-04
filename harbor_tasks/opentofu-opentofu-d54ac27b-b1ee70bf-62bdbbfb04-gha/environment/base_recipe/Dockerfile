FROM golang@sha256:ce59b41415e2524ae99926fe1f37ce48ba8c194dcbd2a56a65436cdcefa2bd34 AS rt0
FROM node@sha256:7c400d78797d8cbe3f6bb21d2227b86af4cd24b0014cc9f62ff989cc16de988e AS rt1
FROM rt0 AS toolchains
COPY --from=rt1 /usr/local/ /opt/runtime/node-22/
WORKDIR /app
RUN mkdir -p /go/pkg/mod /go/bin /opt/go-build-cache /opt/cargo-target /opt/npm-cache/yarn /opt/npm-cache/pnpm-store /opt/eco-cache/corepack /opt/eco-cache/uv /opt/eco-cache/uv-python /opt/wheels /root/.cargo /root/.m2 /root/.npm /opt/composer-cache
RUN sed -i 's|http://deb.debian.org/debian-security|http://mirrors.aliyun.com/debian-security|g; s|http://deb.debian.org/debian|http://mirrors.aliyun.com/debian|g; s|https://deb.debian.org/debian-security|http://mirrors.aliyun.com/debian-security|g; s|https://deb.debian.org/debian|http://mirrors.aliyun.com/debian|g' /etc/apt/sources.list /etc/apt/sources.list.d/*.sources /etc/apt/sources.list.d/*.list 2>/dev/null || true && env -u http_proxy -u https_proxy -u HTTP_PROXY -u HTTPS_PROXY -u all_proxy -u ALL_PROXY apt-get -o Acquire::Retries=5 update && env -u http_proxy -u https_proxy -u HTTP_PROXY -u HTTPS_PROXY -u all_proxy -u ALL_PROXY apt-get install -y --no-install-recommends bash ca-certificates curl git jq make procps unzip zip && rm -rf /var/lib/apt/lists/*
ENV PATH="/go/bin:/usr/local/go/bin:/opt/runtime/node-22/bin:/usr/local/bin:/usr/bin:/bin:$PATH"
ENV GOPATH=/go
ENV GOMODCACHE=/go/pkg/mod
ENV GOCACHE=/opt/go-build-cache
ENV GOPROXY=file:///go/pkg/mod/cache/download
ENV GOSUMDB=off
ENV GOTOOLCHAIN=local
ENV CARGO_HOME=/root/.cargo
ENV CARGO_TARGET_DIR=/opt/cargo-target
ENV CARGO_NET_OFFLINE=true
ENV NPM_CONFIG_CACHE=/opt/npm-cache
ENV NPM_CONFIG_OFFLINE=true
ENV COREPACK_HOME=/opt/eco-cache/corepack
ENV YARN_CACHE_FOLDER=/opt/npm-cache/yarn
ENV YARN_GLOBAL_FOLDER=/opt/npm-cache/yarn
ENV YARN_ENABLE_GLOBAL_CACHE=true
ENV PNPM_STORE_DIR=/opt/npm-cache/pnpm-store
ENV UV_CACHE_DIR=/opt/eco-cache/uv
ENV UV_PYTHON_INSTALL_DIR=/opt/eco-cache/uv-python
ENV PIP_FIND_LINKS=/opt/wheels
ENV COMPOSER_CACHE_DIR=/opt/composer-cache
FROM toolchains AS warm
ENV CARGO_NET_OFFLINE=false NPM_CONFIG_OFFLINE=false UV_OFFLINE=0 PIP_NO_INDEX=0
ADD fault.tar /tmp/warm-wrong/
ADD repair.tar /tmp/warm-right/
COPY warm-gha.sh /tmp/warm-gha.sh
RUN cd /tmp/warm-wrong && bash /tmp/warm-gha.sh
RUN cd /tmp/warm-right && bash /tmp/warm-gha.sh
FROM toolchains
COPY --from=warm /go/pkg/mod/ /go/pkg/mod/
COPY --from=warm /opt/go-build-cache/ /opt/go-build-cache/
COPY --from=warm /opt/npm-cache/ /opt/npm-cache/
COPY --from=warm /opt/eco-cache/ /opt/eco-cache/
COPY --from=warm /opt/wheels/ /opt/wheels/
COPY --from=warm /root/.cargo/ /root/.cargo/
COPY --from=warm /root/.m2/ /root/.m2/
COPY --from=warm /opt/composer-cache/ /opt/composer-cache/
COPY cgroup-nproc /usr/local/bin/nproc
COPY harbor-sudo /opt/harbor-sudo
RUN chmod 755 /usr/local/bin/nproc /opt/harbor-sudo && ([ -x /usr/bin/sudo ] || ln -sf /opt/harbor-sudo /usr/local/bin/sudo)
ADD fault.tar /app/
RUN cd /app && rm -rf .git && git init -q --template= . && git symbolic-ref HEAD refs/heads/main && git -c core.hooksPath=/dev/null add -f -A && git -c core.hooksPath=/dev/null -c commit.gpgSign=false -c user.name=Baseline -c user.email=baseline@localhost commit -qm baseline --allow-empty
