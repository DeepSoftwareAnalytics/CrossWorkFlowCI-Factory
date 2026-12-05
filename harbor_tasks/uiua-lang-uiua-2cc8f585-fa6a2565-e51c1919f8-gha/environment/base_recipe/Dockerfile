FROM docker.m.daocloud.io/library/rust@sha256:75d26c23c24cc6ea1cdabf0714a6bff8fd7bf3248716043fd7ae86dac7f41b94 AS rt0
FROM golang@sha256:ea47ee45f1284d60f9cc09cb2c3bb4f508c256b640bd8bb30342ff13d1adcb52 AS rt1
FROM node@sha256:7c400d78797d8cbe3f6bb21d2227b86af4cd24b0014cc9f62ff989cc16de988e AS helper_node
FROM rt0 AS toolchains
COPY --from=rt1 /usr/local/go/ /opt/runtime/go-1.26/
COPY --from=helper_node /usr/local/bin/node /usr/local/bin/node
COPY --from=helper_node /usr/local/lib/node_modules /usr/local/lib/node_modules
WORKDIR /app
RUN mkdir -p /go/pkg/mod /go/bin /opt/go-build-cache /opt/cargo-target /opt/npm-cache/yarn /opt/npm-cache/pnpm-store /opt/eco-cache/corepack /opt/eco-cache/uv /opt/eco-cache/uv-python /opt/wheels /root/.cargo /root/.m2 /root/.npm /opt/composer-cache
RUN sed -i 's|http://deb.debian.org/debian-security|http://mirrors.aliyun.com/debian-security|g; s|http://deb.debian.org/debian|http://mirrors.aliyun.com/debian|g; s|https://deb.debian.org/debian-security|http://mirrors.aliyun.com/debian-security|g; s|https://deb.debian.org/debian|http://mirrors.aliyun.com/debian|g' /etc/apt/sources.list /etc/apt/sources.list.d/*.sources /etc/apt/sources.list.d/*.list 2>/dev/null || true && env -u http_proxy -u https_proxy -u HTTP_PROXY -u HTTPS_PROXY -u all_proxy -u ALL_PROXY apt-get -o Acquire::Retries=5 update && env -u http_proxy -u https_proxy -u HTTP_PROXY -u HTTPS_PROXY -u all_proxy -u ALL_PROXY apt-get install -y --no-install-recommends bash build-essential ca-certificates clang curl git iproute2 jq libasound2-dev make pkg-config procps unzip zip && rm -rf /var/lib/apt/lists/*
RUN ln -sf /usr/local/lib/node_modules/npm/bin/npm-cli.js /usr/local/bin/npm && ln -sf /usr/local/lib/node_modules/npm/bin/npx-cli.js /usr/local/bin/npx || true
ENV PATH="/go/bin:/usr/local/cargo/bin:/root/.cargo/bin:/opt/runtime/go-1.26/bin:/usr/local/bin:/usr/bin:/bin:$PATH"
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
ENV npm_config_store_dir=/opt/npm-cache/pnpm-store
ENV npm_config_cache=/opt/npm-cache
ENV npm_config_manage_package_manager_versions=false
ENV PNPM_MANAGE_PACKAGE_MANAGER_VERSIONS=false
ENV npm_config_engine_strict=false
ENV COREPACK_ENABLE_STRICT=0
ENV PIP_CACHE_DIR=/opt/pip-cache
ENV UV_CACHE_DIR=/opt/eco-cache/uv
ENV UV_PYTHON_INSTALL_DIR=/opt/eco-cache/uv-python
ENV PIP_FIND_LINKS=/opt/wheels
ENV COMPOSER_CACHE_DIR=/opt/composer-cache
ENV RUSTUP_HOME=/usr/local/rustup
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
COPY --from=warm /opt/cargo-target/ /opt/cargo-target/
COPY cgroup-nproc /usr/local/bin/nproc
COPY harbor-sudo /opt/harbor-sudo
RUN chmod 755 /usr/local/bin/nproc /opt/harbor-sudo && ([ -x /usr/bin/sudo ] || ln -sf /opt/harbor-sudo /usr/local/bin/sudo)
ADD fault.tar /app/
RUN cd /app && rm -rf .git && git init -q --template= . && git symbolic-ref HEAD refs/heads/main && git -c core.hooksPath=/dev/null add -f -A && git -c core.hooksPath=/dev/null -c commit.gpgSign=false -c user.name=Baseline -c user.email=baseline@localhost commit -qm baseline --allow-empty
