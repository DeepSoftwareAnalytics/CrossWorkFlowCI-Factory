FROM node@sha256:7c400d78797d8cbe3f6bb21d2227b86af4cd24b0014cc9f62ff989cc16de988e AS rt_node
FROM golang@sha256:ea47ee45f1284d60f9cc09cb2c3bb4f508c256b640bd8bb30342ff13d1adcb52 AS rt_go
FROM docker.m.daocloud.io/library/rust@sha256:75d26c23c24cc6ea1cdabf0714a6bff8fd7bf3248716043fd7ae86dac7f41b94 AS rt_rust
FROM ghcr.io/astral-sh/uv@sha256:a3ea1357342c1a4bf9a0c53a3deb1b55379aefa037338d8113d5771efa01774f AS helper_uv
FROM docker.m.daocloud.io/library/ubuntu@sha256:168a88cc61bdd95c8f871e3903d4e0a525e340c2b28a70dadd6d1503ecc7c391 AS toolchains
ENV DEBIAN_FRONTEND=noninteractive
COPY --from=rt_node /usr/local/bin/node /usr/local/bin/node
COPY --from=rt_node /usr/local/lib/node_modules /usr/local/lib/node_modules
COPY --from=rt_go /usr/local/go/ /usr/local/go/
COPY --from=rt_rust /usr/local/cargo/ /usr/local/cargo/
COPY --from=rt_rust /usr/local/rustup/ /usr/local/rustup/
COPY --from=helper_uv /uv /uvx /usr/local/bin/
WORKDIR /app
RUN mkdir -p /go/pkg/mod /go/bin /opt/go-build-cache /opt/cargo-target /opt/npm-cache/yarn /opt/npm-cache/pnpm-store /opt/eco-cache/corepack /opt/eco-cache/uv /opt/eco-cache/uv-python /opt/wheels /opt/pip-cache /root/.cargo /root/.m2 /root/.gradle /root/.npm /opt/composer-cache
RUN sed -i 's|http://archive.ubuntu.com/ubuntu|http://mirrors.aliyun.com/ubuntu|g; s|http://security.ubuntu.com/ubuntu|http://mirrors.aliyun.com/ubuntu|g' /etc/apt/sources.list.d/ubuntu.sources /etc/apt/sources.list 2>/dev/null || true && env -u http_proxy -u https_proxy -u HTTP_PROXY -u HTTPS_PROXY -u all_proxy -u ALL_PROXY apt-get -o Acquire::Retries=5 update && env -u http_proxy -u https_proxy -u HTTP_PROXY -u HTTPS_PROXY -u all_proxy -u ALL_PROXY apt-get install -y --no-install-recommends bash build-essential ca-certificates clang curl git iproute2 jq make pkg-config procps python3 python3-dev python3-pip python3-venv unzip zip && rm -rf /var/lib/apt/lists/*
RUN ln -sf /usr/local/lib/node_modules/npm/bin/npm-cli.js /usr/local/bin/npm && ln -sf /usr/local/lib/node_modules/npm/bin/npx-cli.js /usr/local/bin/npx && ln -sf /usr/local/lib/node_modules/corepack/dist/corepack.js /usr/local/bin/corepack 2>/dev/null || true
RUN git config --system --add safe.directory '*'
ENV PATH="/opt/venv/bin:/opt/eco-cache/pnpm:/usr/local/bin:/usr/local/cargo/bin:/root/.cargo/bin:/go/bin:/usr/local/go/bin:/usr/bin:/bin:$PATH"
ENV GIT_DISCOVERY_ACROSS_FILESYSTEM=1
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
ENV npm_config_prefer_offline=true
ENV COREPACK_HOME=/opt/eco-cache/corepack
ENV YARN_CACHE_FOLDER=/opt/npm-cache/yarn
ENV YARN_GLOBAL_FOLDER=/opt/npm-cache/yarn
ENV YARN_ENABLE_GLOBAL_CACHE=true
ENV YARN_ENABLE_NETWORK=false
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
ENV GRADLE_USER_HOME=/root/.gradle
ENV RUSTUP_HOME=/usr/local/rustup
ENV VIRTUAL_ENV=/opt/venv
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
COPY --from=warm /root/.gradle/ /root/.gradle/
COPY --from=warm /opt/composer-cache/ /opt/composer-cache/
COPY --from=warm /opt/venv/ /opt/venv/
COPY --from=warm /opt/cargo-target/ /opt/cargo-target/
COPY cgroup-nproc /usr/local/bin/nproc
COPY harbor-sudo /opt/harbor-sudo
RUN chmod 755 /usr/local/bin/nproc /opt/harbor-sudo && ([ -x /usr/bin/sudo ] || ln -sf /opt/harbor-sudo /usr/local/bin/sudo)
ADD fault.tar /app/
RUN cd /app && rm -rf .git && git init -q --template= . && git symbolic-ref HEAD refs/heads/main && git -c core.hooksPath=/dev/null add -f -A && git -c core.hooksPath=/dev/null -c commit.gpgSign=false -c user.name=Baseline -c user.email=baseline@localhost commit -qm baseline --allow-empty
